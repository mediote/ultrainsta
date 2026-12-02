"""Conectar contas pelo login do Instagram (OAuth) e renovar os tokens."""

import asyncio
import time
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from conftest import ACCOUNT_ID, signup

NEW_IG = "17841400000000077"


class FakeResponse:
    def __init__(self, data, status=200):
        self._data, self.status_code, self.is_success = data, status, status < 400

    def json(self):
        return self._data


@pytest.fixture
def oauth_env(env):
    """Ambiente com o app do Instagram configurado."""
    from insta_core import config

    env_file = env / ".env"
    env_file.write_text(env_file.read_text() + "INSTAGRAM_APP_ID=1164389239619922\nINSTAGRAM_PUBLIC_BASE=https://publico.example\nINSTA_PANEL_URL=http://127.0.0.1:3000\n")
    config._cache = None
    return env


@pytest.fixture
def meta(monkeypatch):
    """A Meta simulada: registra cada chamada e devolve as respostas configuradas."""
    from insta_core import graph, oauth

    state = {
        "calls": [],
        "short": {"data": [{"access_token": "curto-123", "user_id": "9999-app-scoped", "permissions": "instagram_business_basic"}]},
        "long": {"access_token": "longo-456", "token_type": "bearer", "expires_in": 5_184_000},
        "me": {"data": [{"user_id": NEW_IG, "username": "nova_conta"}]},
        "refresh": {"access_token": "renovado-789", "token_type": "bearer", "expires_in": 5_184_000},
    }

    def post(url, **kwargs):
        state["calls"].append(("POST", url, kwargs))
        return FakeResponse(state["short"])

    def get(url, **kwargs):
        state["calls"].append(("GET", url, kwargs))
        if url.endswith("/refresh_access_token"):
            return FakeResponse(state["refresh"])
        if url.endswith("/access_token"):
            return FakeResponse(state["long"])
        return FakeResponse(state["me"])

    monkeypatch.setattr(oauth.httpx, "post", post)
    monkeypatch.setattr(oauth.httpx, "get", get)
    monkeypatch.setattr(graph, "subscribe", lambda fields: {"success": True})
    return state


def start(client) -> dict:
    """Pede a URL de autorização e devolve os parâmetros dela."""
    response = client.get("/api/settings/accounts/connect-url")
    assert response.status_code == 200, response.text
    url = urlparse(response.json()["url"])
    return {"base": f"{url.scheme}://{url.netloc}{url.path}", **{k: v[0] for k, v in parse_qs(url.query).items()}}


def test_connect_url_follows_the_documented_authorize_request(oauth_env, client):
    params = start(client)
    assert params["base"] == "https://www.instagram.com/oauth/authorize"
    assert params["client_id"] == "1164389239619922" and params["response_type"] == "code"
    assert params["redirect_uri"] == "https://publico.example/oauth/instagram/callback"
    assert set(params["scope"].split(",")) == {
        "instagram_business_basic", "instagram_business_manage_comments", "instagram_business_manage_messages",
        "instagram_business_content_publish", "instagram_business_manage_insights",
    }
    assert len(params["state"]) > 40


def test_connect_url_needs_the_app_configured_and_admin_role(env, client):
    assert client.get("/api/settings/accounts/connect-url").status_code == 409  # sem INSTAGRAM_APP_ID


def test_completing_oauth_stores_long_lived_token_under_the_account_id_from_me(oauth_env, client, meta):
    from insta_core import store, tenancy

    state = start(client)["state"]
    done = client.post("/api/settings/accounts/oauth", json={"code": "codigo-da-meta#_", "state": state})
    assert done.status_code == 200, done.text
    account = done.json()
    assert (account["ig_user_id"], account["username"], account["webhooks"]) == (NEW_IG, "nova_conta", True)
    assert abs(account["token_expires_at"] - (time.time() + 5_184_000)) < 60

    exchange = next(c for c in meta["calls"] if c[0] == "POST")
    assert exchange[1] == "https://api.instagram.com/oauth/access_token"
    fields = {k: v[1] for k, v in exchange[2]["files"].items()}
    assert fields == {
        "client_id": "1164389239619922", "client_secret": "segredo-de-teste", "grant_type": "authorization_code",
        "redirect_uri": "https://publico.example/oauth/instagram/callback", "code": "codigo-da-meta",
    }
    long_call = next(c for c in meta["calls"] if c[1].endswith("/access_token") and c[0] == "GET")
    assert long_call[2]["params"] == {"grant_type": "ig_exchange_token", "client_secret": "segredo-de-teste", "access_token": "curto-123"}
    tenancy.set_account(account["id"])
    assert store.active_account(oauth_env / "data" / "events.db")["token"] == "longo-456"
    assert "longo-456" not in done.text and "curto-123" not in done.text


def test_flat_response_shapes_are_accepted_too(oauth_env, client, meta):
    meta["short"] = {"access_token": "curto-123", "user_id": 1}
    meta["me"] = {"user_id": NEW_IG, "username": "nova_conta"}
    done = client.post("/api/settings/accounts/oauth", json={"code": "c", "state": start(client)["state"]})
    assert done.status_code == 200 and done.json()["ig_user_id"] == NEW_IG


def test_state_is_bound_to_the_user_who_started_and_cannot_be_forged_or_reused_late(oauth_env, client, meta, monkeypatch):
    from insta_api.main import admin_app
    from insta_core import oauth

    state = start(client)["state"]
    other = TestClient(admin_app)
    signup(other, email="b@cliente.example", organization="Cliente B")
    assert other.post("/api/settings/accounts/oauth", json={"code": "c", "state": state}).status_code == 403
    tampered = state[:-3] + ("AAA" if not state.endswith("AAA") else "BBB")
    assert client.post("/api/settings/accounts/oauth", json={"code": "c", "state": tampered}).status_code == 403
    assert client.post("/api/settings/accounts/oauth", json={"code": "c", "state": "lixo"}).status_code == 403
    real_now = time.time()
    monkeypatch.setattr(oauth.time, "time", lambda: real_now + 3600)  # uma hora depois: o state já venceu
    assert client.post("/api/settings/accounts/oauth", json={"code": "c", "state": state}).status_code == 403
    assert not [c for c in meta["calls"] if c[0] == "POST"]  # nenhuma troca de código aconteceu


def test_reconnecting_updates_the_token_and_another_organization_cannot_take_the_account(oauth_env, client, meta):
    from insta_api.main import admin_app

    first = client.post("/api/settings/accounts/oauth", json={"code": "c1", "state": start(client)["state"]}).json()
    meta["long"] = {"access_token": "longo-novo", "expires_in": 100}
    again = client.post("/api/settings/accounts/oauth", json={"code": "c2", "state": start(client)["state"]})
    assert again.status_code == 200 and again.json()["id"] == first["id"]
    assert len(client.get("/api/settings/accounts").json()) == 2  # a do .env e a nova, sem duplicar

    other = TestClient(admin_app)
    signup(other, email="b@cliente.example", organization="Cliente B")
    stolen = other.post("/api/settings/accounts/oauth", json={"code": "c3", "state": start(other)["state"]})
    assert stolen.status_code == 409 and other.get("/api/settings/accounts").json() == []


def test_meta_refusal_is_reported_without_storing_anything(oauth_env, client, meta):
    meta["short"] = {"error_type": "OAuthException", "code": 400, "error_message": "This authorization code has been used"}
    failed = client.post("/api/settings/accounts/oauth", json={"code": "usado", "state": start(client)["state"]})
    assert failed.status_code == 502 and "authorization code has been used" in failed.json()["detail"]
    assert len(client.get("/api/settings/accounts").json()) == 1


def test_public_callback_only_forwards_to_the_panel(oauth_env, public):
    ok = public.get("/oauth/instagram/callback", params={"code": "abc-DEF_123", "state": "st.ate-1"}, follow_redirects=False)
    assert ok.status_code == 302
    target = urlparse(ok.headers["location"])
    assert f"{target.scheme}://{target.netloc}{target.path}" == "http://127.0.0.1:3000/settings/connect"
    assert parse_qs(target.query) == {"code": ["abc-DEF_123"], "state": ["st.ate-1"]}
    denied = public.get("/oauth/instagram/callback", params={"error": "access_denied", "error_reason": "user_denied"}, follow_redirects=False)
    assert parse_qs(urlparse(denied.headers["location"]).query) == {"error": ["access_denied"]}
    junk = public.get("/oauth/instagram/callback", params={"code": "x" * 5000, "state": "<script>"}, follow_redirects=False)
    assert junk.status_code in (400, 422) and "location" not in junk.headers  # recusado, sem redirecionar
    odd = public.get("/oauth/instagram/callback", params={"code": "abc", "state": "<script>"}, follow_redirects=False)
    assert odd.status_code == 400


def test_worker_refreshes_tokens_close_to_expiry_and_skips_fresh_ones(oauth_env, client, meta):
    from insta_core import store, tenancy
    from insta_worker import main as worker

    db = oauth_env / "data" / "events.db"
    store.update_account_token(db, 1, "token-de-teste", int(time.time()) + 40 * 86400)  # a do .env: longe de vencer
    account = client.post("/api/settings/accounts/oauth", json={"code": "c", "state": start(client)["state"]}).json()
    store.update_account_token(db, account["id"], "longo-456", int(time.time()) + 5 * 86400)  # vence em 5 dias
    meta["calls"].clear()
    worker._refreshed_at.clear()
    worker._retry_after.clear()
    asyncio.run(worker.refresh_tokens())
    refresh = [c for c in meta["calls"] if c[1].endswith("/refresh_access_token")]
    assert len(refresh) == 1 and refresh[0][2]["params"] == {"grant_type": "ig_refresh_token", "access_token": "longo-456"}
    tenancy.set_account(account["id"])
    assert store.active_account(db)["token"] == "renovado-789"
    tenancy.set_account(1)
    assert store.active_account(db)["token"] == "token-de-teste"  # ainda tem 40 dias: fica como está
    asyncio.run(worker.refresh_tokens())
    assert len([c for c in meta["calls"] if c[1].endswith("/refresh_access_token")]) == 1  # não repete na mesma hora


# ── achados da revisão da Fase 2 ────────────────────────────────────────────


def test_http_client_does_not_log_request_urls():
    """O httpx registra a URL inteira em INFO, e as chamadas de token levam segredo na query."""
    import logging

    import insta_core  # noqa: F401

    root = logging.getLogger()
    before = root.level
    root.setLevel(logging.INFO)  # o que o worker faz com basicConfig(level=INFO)
    try:
        assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
        assert logging.getLogger("httpcore").getEffectiveLevel() >= logging.WARNING
    finally:
        root.setLevel(before)


def test_state_is_single_use(oauth_env, client, meta):
    state = start(client)["state"]
    assert client.post("/api/settings/accounts/oauth", json={"code": "c1", "state": state}).status_code == 200
    replay = client.post("/api/settings/accounts/oauth", json={"code": "c2", "state": state})
    assert replay.status_code == 403
    assert len([c for c in meta["calls"] if c[0] == "POST"]) == 1


def test_oauth_refuses_when_not_configured_and_handles_odd_state(env, client, oauth_env, meta):
    assert client.post("/api/settings/accounts/oauth", json={"code": "c", "state": "çã.ñ"}).status_code == 403
    from insta_core import config

    env_file = oauth_env / ".env"
    env_file.write_text("\n".join(line for line in env_file.read_text().splitlines() if not line.startswith("INSTAGRAM_APP_ID")) + "\n")
    config._cache = None
    assert client.post("/api/settings/accounts/oauth", json={"code": "c", "state": "a.b"}).status_code == 409
    assert meta["calls"] == []


def test_disconnect_and_reconnect_keeps_the_accounts_data(oauth_env, client, meta, public):
    from conftest import post_webhook

    account = client.post("/api/settings/accounts/oauth", json={"code": "c1", "state": start(client)["state"]}).json()
    client.post("/api/accounts/select", json={"account_id": account["id"]})
    agent = client.post("/api/agents", json={"name": "Da conta nova", "model": "claude-haiku-5-5"}).json()
    item = {"sender": {"id": "5"}, "recipient": {"id": NEW_IG}, "timestamp": 1, "message": {"mid": "m1", "text": "oi"}}
    post_webhook(public, {"object": "instagram", "entry": [{"id": NEW_IG, "time": 1, "messaging": [item]}]})
    assert len(client.get("/api/events").json()) == 1

    assert client.post(f"/api/settings/accounts/{account['id']}/remove").status_code == 200
    assert [a["ig_user_id"] for a in client.get("/api/settings/accounts").json()] == [ACCOUNT_ID]
    item["message"]["mid"] = "m2"  # desconectada: webhooks dela não entram
    post_webhook(public, {"object": "instagram", "entry": [{"id": NEW_IG, "time": 1, "messaging": [item]}]})

    again = client.post("/api/settings/accounts/oauth", json={"code": "c2", "state": start(client)["state"]}).json()
    assert again["id"] == account["id"]
    client.post("/api/accounts/select", json={"account_id": again["id"]})
    assert [a["id"] for a in client.get("/api/agents").json()] == [agent["id"]]
    assert [e["text"] for e in client.get("/api/events").json()] == ["oi"]


def test_account_disconnected_by_one_organization_can_be_connected_by_another(oauth_env, client, meta):
    from insta_api.main import admin_app

    account = client.post("/api/settings/accounts/oauth", json={"code": "c1", "state": start(client)["state"]}).json()
    client.post(f"/api/settings/accounts/{account['id']}/remove")
    other = TestClient(admin_app)
    signup(other, email="b@cliente.example", organization="Cliente B")
    taken = other.post("/api/settings/accounts/oauth", json={"code": "c2", "state": start(other)["state"]})
    assert taken.status_code == 200 and taken.json()["id"] != account["id"]
    assert other.get("/api/events?status=all").json() == []  # não herda nada da organização anterior


def test_reconnecting_resubscribes_webhooks(oauth_env, client, meta, monkeypatch):
    from insta_core import graph

    calls = []
    monkeypatch.setattr(graph, "subscribe", lambda fields: calls.append(graph._account_id()) or {"success": True})
    client.post("/api/settings/accounts/oauth", json={"code": "c1", "state": start(client)["state"]})
    client.post("/api/settings/accounts/oauth", json={"code": "c2", "state": start(client)["state"]})
    assert calls == [NEW_IG, NEW_IG]


def test_worker_learns_expiry_of_tokens_without_one_and_backs_off_after_failure(oauth_env, client, meta, monkeypatch):
    from insta_core import oauth, store, tenancy
    from insta_worker import main as worker

    db = oauth_env / "data" / "events.db"
    worker._refreshed_at.clear()
    worker._retry_after.clear()
    asyncio.run(worker.refresh_tokens())  # a conta do .env não tem validade: o worker renova para descobrir
    tenancy.set_account(1)
    assert store.active_account(db)["token"] == "renovado-789"
    (env_account,) = [a for a in store.list_accounts(db) if a["id"] == 1]
    assert env_account["token_expires_at"] > time.time() + 50 * 86400

    account = client.post("/api/settings/accounts/oauth", json={"code": "c", "state": start(client)["state"]}).json()
    store.update_account_token(db, account["id"], "longo-456", int(time.time()) + 86400)
    attempts = []

    def failing(token):
        attempts.append(token)
        raise oauth.OAuthError("a Meta recusou ao renovar o token: token com menos de 24 horas")

    monkeypatch.setattr(oauth, "refresh", failing)
    for _ in range(3):
        worker._refreshed_at.clear()  # como se passasse uma hora
        asyncio.run(worker.refresh_tokens())
    assert attempts == ["longo-456"]  # falhou uma vez e só tenta de novo no dia seguinte
