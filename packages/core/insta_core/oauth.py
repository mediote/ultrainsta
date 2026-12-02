"""Login do Instagram (Business Login) para conectar contas, e renovação dos tokens.

Fluxo conferido na documentação da Meta em 2026-12-02:

1. o navegador vai para www.instagram.com/oauth/authorize com o `state` assinado por nós;
2. a Meta redireciona para <URL pública>/oauth/instagram/callback?code=...&state=...;
3. o receptor público só repassa `code` e `state` ao painel, onde a pessoa está logada;
4. a API confere que o `state` é de quem está logado, troca o código por um token curto
   (api.instagram.com/oauth/access_token), o curto por um de 60 dias
   (graph.instagram.com/access_token) e pergunta a /me qual é a conta;
5. o worker renova tokens perto de vencer (graph.instagram.com/refresh_access_token).

O `user_id` devolvido na troca do código é um id do app, não o da conta: a identidade da
conta (a que aparece nos webhooks) é o `user_id` de /me.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from urllib.parse import urlencode

import httpx

from .config import get_settings

AUTHORIZE_URL = "https://www.instagram.com/oauth/authorize"
CODE_EXCHANGE_URL = "https://api.instagram.com/oauth/access_token"
GRAPH_HOST = "https://graph.instagram.com"
SCOPES = (
    "instagram_business_basic",
    "instagram_business_manage_comments",
    "instagram_business_manage_messages",
    "instagram_business_content_publish",
    "instagram_business_manage_insights",
)
STATE_SECONDS = 10 * 60


class OAuthError(Exception):
    """Falha no login do Instagram, com mensagem apresentável e status HTTP."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def configured() -> tuple[bool, str]:
    s = get_settings()
    missing = [
        name
        for name, value in (
            ("INSTAGRAM_APP_ID", s.instagram_app_id),
            ("INSTAGRAM_APP_SECRET", s.app_secret),
            ("INSTA_SECRET_KEY", s.secret_key),
        )
        if not value
    ]
    if missing:
        return False, f"falta configurar {', '.join(missing)} no .env"
    return True, ""


def redirect_uri() -> str:
    """Tem de ser idêntica à cadastrada no painel da Meta e igual nas duas chamadas (autorizar e trocar o código)."""
    return f"{get_settings().public_base}/oauth/instagram/callback"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _signature(payload: str) -> bytes:
    key = get_settings().secret_key.encode()
    if not key:
        raise OAuthError("INSTA_SECRET_KEY não está definido", 409)
    return _b64(hmac.new(key, f"oauth-state:{payload}".encode(), hashlib.sha256).digest()).encode()


def sign_state(org_id: int, user_id: int) -> tuple[str, str]:
    """(`state`, nonce). O state só nós sabemos gerar, fica preso a quem iniciou e vale 10 minutos.

    O nonce é guardado na sessão de quem pediu e consumido ao concluir: o mesmo state não vale duas vezes.
    """
    nonce = secrets.token_urlsafe(12)
    payload = _b64(json.dumps({"o": org_id, "u": user_id, "e": int(time.time()) + STATE_SECONDS, "n": nonce}).encode())
    return f"{payload}.{_signature(payload).decode()}", nonce


def verify_state(state: str, org_id: int, user_id: int) -> str:
    """Confere assinatura, dono e validade. Devolve o nonce, que o chamador ainda precisa consumir na sessão."""
    refusal = OAuthError("este pedido de conexão não é válido para a sua sessão; comece de novo em Administração", 403)
    payload, _, signature = state.partition(".")
    if not payload or not signature:
        raise refusal
    if not hmac.compare_digest(signature.encode("utf-8", "replace"), _signature(payload)):
        raise refusal
    try:
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (ValueError, TypeError):
        raise refusal from None
    if data.get("o") != org_id or data.get("u") != user_id or int(data.get("e", 0)) < time.time() or not data.get("n"):
        raise refusal
    return str(data["n"])


def authorize_url(org_id: int, user_id: int) -> tuple[str, str]:
    """(URL de autorização, nonce a guardar na sessão)."""
    state, nonce = sign_state(org_id, user_id)
    query = {
        "client_id": get_settings().instagram_app_id,
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "scope": ",".join(SCOPES),
        "state": state,
    }
    return f"{AUTHORIZE_URL}?{urlencode(query)}", nonce


def _expiry(data: dict) -> int | None:
    """Quando o token vence, ou None se a Meta não disse (o worker descobre na próxima renovação)."""
    try:
        seconds = int(data.get("expires_in") or 0)
    except (TypeError, ValueError):
        return None
    return int(time.time()) + seconds if seconds > 0 else None


def _unwrap(body) -> dict:
    """A documentação mostra respostas embrulhadas em {"data": [...]}; a API também responde sem o embrulho."""
    if isinstance(body, dict) and isinstance(body.get("data"), list) and body["data"]:
        return body["data"][0] if isinstance(body["data"][0], dict) else {}
    return body if isinstance(body, dict) else {}


def _call(method: str, url: str, what: str, **kwargs) -> dict:
    try:
        response = (httpx.post if method == "POST" else httpx.get)(url, timeout=30, **kwargs)
        body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        # Não repassar a exceção: a URL dela pode carregar o segredo do app ou um token.
        raise OAuthError(f"não consegui falar com a Meta para {what} ({type(exc).__name__})") from None
    data = _unwrap(body)
    if not response.is_success or "error" in data or "error_message" in data:
        error = data.get("error") if isinstance(data.get("error"), dict) else {}
        detail = data.get("error_message") or error.get("message") or f"HTTP {response.status_code}"
        raise OAuthError(f"a Meta recusou ao {what}: {detail}")
    return data


def exchange_code(code: str) -> str:
    """Código de uso único (vale 1 hora) → token curto (1 hora)."""
    s = get_settings()
    fields = {
        "client_id": s.instagram_app_id,
        "client_secret": s.app_secret,
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri(),
        "code": code.removesuffix("#_"),  # a Meta acrescenta "#_" ao redirecionar; não faz parte do código
    }
    # Campos de formulário multipart, como no exemplo da documentação.
    data = _call("POST", CODE_EXCHANGE_URL, "trocar o código", files={key: (None, value) for key, value in fields.items()})
    if not data.get("access_token"):
        raise OAuthError("a Meta não devolveu um token ao trocar o código")
    return str(data["access_token"])


def long_lived(short_token: str) -> tuple[str, int | None]:
    """Token curto → token de 60 dias. Devolve (token, quando vence)."""
    params = {"grant_type": "ig_exchange_token", "client_secret": get_settings().app_secret, "access_token": short_token}
    data = _call("GET", f"{GRAPH_HOST}/access_token", "gerar o token de longa duração", params=params)
    if not data.get("access_token"):
        raise OAuthError("a Meta não devolveu o token de longa duração")
    return str(data["access_token"]), _expiry(data)


def identify(token: str) -> tuple[str, str]:
    """(id da conta profissional, nome de usuário). É este id que chega nos webhooks."""
    data = _call(
        "GET", f"{get_settings().api_base}/me", "identificar a conta",
        params={"fields": "user_id,username"}, headers={"Authorization": f"Bearer {token}"},
    )
    if not data.get("user_id"):
        raise OAuthError("a Meta não informou qual é a conta deste token", 422)
    return str(data["user_id"]), str(data.get("username") or "")


def refresh(token: str) -> tuple[str, int | None]:
    """Renova um token de longa duração (precisa ter mais de 24 horas e não estar vencido)."""
    params = {"grant_type": "ig_refresh_token", "access_token": token}
    data = _call("GET", f"{GRAPH_HOST}/refresh_access_token", "renovar o token", params=params)
    if not data.get("access_token"):
        raise OAuthError("a Meta não devolveu o token renovado")
    return str(data["access_token"]), _expiry(data)
