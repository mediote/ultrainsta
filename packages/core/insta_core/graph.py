"""Cliente da API do Instagram (login do Instagram, graph.instagram.com).

O token vai só no cabeçalho Authorization: nunca em URL, log ou mensagem de erro.
Tudo aqui levanta GraphError; quem chama decide como mostrar.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx

from . import crypto, store
from .config import get_settings


class GraphError(Exception):
    """Falha ao falar com a API da Meta, já com mensagem apresentável."""

    def __init__(self, message: str, status: int | None = None, code: int | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


def _account() -> dict:
    """Conta do Instagram da organização ativa. Sem conta conectada, nenhuma chamada sai."""
    try:
        account = store.active_account(get_settings().db_path)
    except crypto.CryptoError as exc:
        raise GraphError(f"token da conta ilegível ({exc}); reconecte a conta em Administração") from None
    if account is None:
        raise GraphError("nenhuma conta do Instagram conectada a esta organização")
    return account


def _account_id() -> str:
    return _account()["ig_user_id"]


def call(method: str, path: str, *, json_body: dict | None = None, timeout: float = 120, **fields: Any) -> dict:
    s = get_settings()
    account = _account()
    kwargs: dict[str, Any] = {}
    if json_body is not None:
        kwargs["json"] = json_body
    elif method == "GET":
        kwargs["params"] = fields
    else:
        kwargs["data"] = fields
    try:
        response = httpx.request(
            method,
            f"{s.api_base}/{path.lstrip('/')}",
            headers={"Authorization": f"Bearer {account['token']}"},
            timeout=timeout,
            **kwargs,
        )
    except httpx.HTTPError as exc:
        # Não repassar a exceção original: ela pode carregar a URL da requisição.
        raise GraphError(f"falha de rede ({type(exc).__name__})") from None
    try:
        body = response.json()
    except ValueError:
        raise GraphError(f"HTTP {response.status_code}: resposta não é JSON", response.status_code) from None
    if not response.is_success or (isinstance(body, dict) and "error" in body):
        error = body.get("error", {}) if isinstance(body, dict) else {}
        message = error.get("error_user_msg") or error.get("message") or json.dumps(body, ensure_ascii=False)[:300]
        raise GraphError(f"Meta recusou (HTTP {response.status_code}): {message}", response.status_code, error.get("code"))
    return body


def account() -> dict:
    return call("GET", "me", fields="user_id,username,name,followers_count,media_count", timeout=30)


def subscriptions() -> list[dict]:
    return call("GET", f"{_account_id()}/subscribed_apps", timeout=30).get("data", [])


def subscribe(fields: str) -> dict:
    return call("POST", f"{_account_id()}/subscribed_apps", subscribed_fields=fields, timeout=30)


def publishing_limit() -> dict:
    data = call(
        "GET", f"{_account_id()}/content_publishing_limit", fields="quota_usage,config", timeout=30
    ).get("data", [])
    first = data[0] if data else {}
    return {"used": first.get("quota_usage", 0), "total": first.get("config", {}).get("quota_total")}


def username_for(user_id: str) -> str:
    try:
        return str(call("GET", user_id, fields="username", timeout=30).get("username") or "")
    except GraphError:
        return ""


def reply_to_comment(comment_id: str, text: str) -> str:
    return str(call("POST", f"{comment_id}/replies", message=text)["id"])


def send_dm(recipient_id: str, text: str) -> str:
    body = {"recipient": {"id": recipient_id}, "message": {"text": text}}
    return str(call("POST", f"{_account_id()}/messages", json_body=body).get("message_id", ""))


MEDIA_FIELDS = "id,caption,media_type,media_product_type,permalink,timestamp,like_count,comments_count,thumbnail_url,media_url"
INSIGHT_METRICS = "reach,saved,shares,views,total_interactions"


def list_media(limit: int = 12) -> list[dict]:
    return call("GET", f"{_account_id()}/media", fields=MEDIA_FIELDS, limit=limit, timeout=60).get("data", [])


def media_insights(media_id: str) -> dict[str, int]:
    """Métricas de um post. Devolve {} se a Meta não tiver dados (post novo, tipo sem suporte)."""
    try:
        data = call("GET", f"{media_id}/insights", metric=INSIGHT_METRICS, timeout=30).get("data", [])
    except GraphError:
        return {}
    result: dict[str, int] = {}
    for item in data:
        values = item.get("values") or [{}]
        value = values[0].get("value")
        if isinstance(value, int):
            result[item.get("name", "")] = value
    return result


def _wait_finished(container_id: str, label: str) -> None:
    for _ in range(40):
        status = call("GET", container_id, fields="status_code", timeout=30).get("status_code")
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise GraphError(f"{label}: contêiner {container_id} ficou em {status}")
        time.sleep(3)
    raise GraphError(f"{label}: contêiner {container_id} não ficou pronto a tempo")


def carousel_urls(post_dir: Path) -> tuple[list[str], str]:
    """Valida a pasta do post e devolve (URLs públicas das imagens, legenda)."""
    s = get_settings()
    images = sorted((post_dir / "slides").glob("*.jpg"))
    caption_path = post_dir / "caption.txt"
    if not caption_path.is_file():
        raise GraphError(f"falta {caption_path.name} em {post_dir.name}")
    caption = caption_path.read_text(encoding="utf-8").strip()
    if not 2 <= len(images) <= 10:
        raise GraphError(f"um carrossel precisa de 2 a 10 imagens; achei {len(images)}")
    if len(caption) > 2200:
        raise GraphError(f"legenda com {len(caption)} caracteres; o limite é 2200")
    org_dir, account_dir = post_dir.parent.parent.name, post_dir.parent.name
    urls = [f"{s.public_base}/media/{org_dir}/{account_dir}/{post_dir.name}/{image.name}" for image in images]
    for url in urls:  # a Meta precisa conseguir baixar cada imagem
        try:
            r = httpx.get(url, headers={"User-Agent": "facebookexternalhit/1.1"}, timeout=30)
        except httpx.HTTPError as exc:
            raise GraphError(f"imagem inacessível: {url} ({type(exc).__name__}). O receptor e o túnel estão no ar?") from None
        if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/jpeg"):
            raise GraphError(f"imagem inacessível: {url} (HTTP {r.status_code}). O receptor e o túnel estão no ar?")
    return urls, caption


def publish_carousel(post_dir: Path, on_progress=None) -> dict[str, str]:
    """Publica de verdade. Só chamar com texto e imagens aprovados pelo usuário."""
    s = get_settings()
    urls, caption = carousel_urls(post_dir)
    children = []
    for index, url in enumerate(urls, start=1):
        container = call("POST", f"{_account_id()}/media", image_url=url, is_carousel_item="true")["id"]
        _wait_finished(container, f"imagem {index}")
        children.append(container)
        if on_progress:
            on_progress(index, len(urls))
    carousel = call("POST", f"{_account_id()}/media", media_type="CAROUSEL", children=",".join(children), caption=caption)["id"]
    _wait_finished(carousel, "carrossel")
    media_id = str(call("POST", f"{_account_id()}/media_publish", creation_id=carousel)["id"])
    permalink = str(call("GET", media_id, fields="permalink", timeout=30).get("permalink", ""))
    return {"media_id": media_id, "permalink": permalink}
