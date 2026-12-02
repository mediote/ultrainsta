"""Receptor de webhooks do Instagram.

GET  /webhook  -> verificação da Meta (devolve hub.challenge em texto puro)
POST /webhook  -> valida X-Hub-Signature-256, responde 200 e processa depois
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from urllib.parse import urlencode
from typing import Annotated

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse

from insta_core import pages, posts, store, tenancy
from insta_core.config import Settings, get_settings
from insta_core.events import parse_payload

logger = logging.getLogger("insta_agent")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

app = FastAPI(title="ui-insta-agent", docs_url=None, redoc_url=None, openapi_url=None)


def matching_secret(raw_body: bytes, signature_header: str | None, settings: Settings) -> str | None:
    """Devolve o NOME da chave que assinou o corpo, ou None se nenhuma bate."""
    if not signature_header or not signature_header.startswith("sha256="):
        return None
    received = signature_header.removeprefix("sha256=").strip().lower()
    matched: str | None = None
    for name, secret in settings.signing_secrets.items():
        expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
        if hmac.compare_digest(expected, received):  # tempo constante
            matched = matched or name
    return matched


def process_delivery(raw_body: bytes) -> None:
    """Roda depois da resposta 200 (threadpool do Starlette)."""
    settings = get_settings()
    try:
        payload = json.loads(raw_body)
    except ValueError:
        logger.warning("entrega com JSON inválido (%d bytes) descartada", len(raw_body))
        return
    entries = payload.get("entry") if isinstance(payload, dict) else None
    for entry in entries or []:
        ig_id = str(entry.get("id") or "") if isinstance(entry, dict) else ""
        account = store.account_by_ig_id(settings.db_path, ig_id) if ig_id else None
        if account is None:
            # Conta que ninguém conectou: não há organização para receber o evento.
            logger.warning("entrega para conta desconhecida (%s) descartada", ig_id or "sem id")
            continue
        with tenancy.account_scope(account["org_id"], account["id"]):
            events = parse_payload({"entry": [entry]}, ig_id)
            if not events:
                logger.info("entrega sem comentário ou mensagem aproveitável (conta %s)", ig_id)
            for event in events:
                if event.is_self:
                    logger.info("ignorado (própria conta): %s", event.key)
                    continue
                if store.insert_event(settings.db_path, event, account["id"]):
                    who = f"@{event.username}" if event.username else event.sender_id
                    logger.info("novo %s de %s: %s", event.kind, who, event.key)
                else:
                    logger.info("duplicado: %s", event.key)


@app.get("/health", response_class=PlainTextResponse)
def health() -> str:
    return "ok"


@app.get("/media/{org_id}/{account_id}/{post}/{filename}")
def post_image(org_id: int, account_id: int, post: str, filename: str) -> FileResponse:
    """Serve só os JPEGs de posts/<organização>/<conta>/<post>/slides, para a Meta buscar ao publicar."""
    try:
        with tenancy.account_scope(org_id, account_id):
            path = posts.slide_path(post, filename)
    except posts.PostError:
        raise HTTPException(status_code=404, detail="not found") from None
    return FileResponse(path, media_type="image/jpeg")


_OAUTH_VALUE = re.compile(r"^[A-Za-z0-9._~\-]{1,2000}$")


@app.get("/oauth/instagram/callback")
def instagram_oauth_callback(
    code: Annotated[str | None, Query(max_length=2100)] = None,
    state: Annotated[str | None, Query(max_length=2100)] = None,
    error: Annotated[str | None, Query(max_length=100)] = None,
) -> RedirectResponse:
    """Retorno do login do Instagram. Não troca o código aqui: quem está logado é o painel, não este serviço.

    Só repassa `code` e `state` (ou o erro) para o painel, que confere a quem o `state` pertence.
    """
    target = f"{get_settings().panel_url}/settings/connect"
    if error:
        safe = error if _OAUTH_VALUE.match(error) else "erro"
        return RedirectResponse(f"{target}?{urlencode({'error': safe})}", status_code=302)
    code = (code or "").removesuffix("#_")
    if not code or not state or not _OAUTH_VALUE.match(code) or not _OAUTH_VALUE.match(state):
        raise HTTPException(status_code=400, detail="invalid callback")
    return RedirectResponse(f"{target}?{urlencode({'code': code, 'state': state})}", status_code=302)


def _legal_identity() -> tuple[str, str]:
    """As páginas legais só vão ao ar com empresa e e-mail de contato preenchidos."""
    settings = get_settings()
    if not settings.company_name or not settings.contact_email:
        raise HTTPException(status_code=404, detail="not configured")
    return settings.company_name, settings.contact_email


@app.get("/privacidade", response_class=HTMLResponse)
def privacy_policy() -> str:
    return pages.privacy_page(*_legal_identity())


@app.get("/exclusao-de-dados", response_class=HTMLResponse)
def data_deletion() -> str:
    return pages.deletion_page(*_legal_identity())


@app.get("/webhook", response_class=PlainTextResponse)
def verify_webhook(
    mode: Annotated[str | None, Query(alias="hub.mode")] = None,
    verify_token: Annotated[str | None, Query(alias="hub.verify_token")] = None,
    challenge: Annotated[str | None, Query(alias="hub.challenge")] = None,
) -> str:
    expected = get_settings().verify_token
    if (
        mode == "subscribe"
        and expected
        and verify_token is not None
        and challenge is not None
        and hmac.compare_digest(verify_token.encode(), expected.encode())
    ):
        logger.info("verificação do webhook aceita")
        return challenge
    logger.warning("verificação do webhook recusada")
    raise HTTPException(status_code=403, detail="forbidden")


@app.post("/webhook", response_class=PlainTextResponse)
async def receive_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_hub_signature_256: Annotated[str | None, Header()] = None,
) -> str:
    raw_body = await request.body()
    secret_name = matching_secret(raw_body, x_hub_signature_256, get_settings())
    if secret_name is None:
        logger.warning("assinatura inválida ou ausente (%d bytes)", len(raw_body))
        raise HTTPException(status_code=401, detail="invalid signature")
    logger.info("entrega aceita (%d bytes, assinada com %s)", len(raw_body), secret_name)
    background_tasks.add_task(process_delivery, raw_body)
    return "ok"
