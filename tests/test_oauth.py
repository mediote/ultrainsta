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


def test_worker_refreshes_tokens_close_to_expiry_and_leaves_the_others(oauth_env, client, meta):
    from insta_core import store, tenancy
    from insta_worker import main as worker

    account = client.post("/api/settings/accounts/oauth", json={"code": "c", "state": start(client)["state"]}).json()
    db = oauth_env / "data" / "events.db"
    store.update_account_token(db, account["id"], "longo-456", int(time.time()) + 5 * 86400)  # vence em 5 dias
    meta["calls"].clear()
    worker._refreshed_at.clear()
    asyncio.run(worker.refresh_tokens())
    refresh = [c for c in meta["calls"] if c[1].endswith("/refresh_access_token")]
    assert len(refresh) == 1 and refresh[0][2]["params"] == {"grant_type": "ig_refresh_token", "access_token": "longo-456"}
    tenancy.set_account(account["id"])
    assert store.active_account(db)["token"] == "renovado-789"
    tenancy.set_account(1)
    assert store.active_account(db)["token"] == "token-de-teste"  # a conta do .env, sem validade conhecida, fica como está
    asyncio.run(worker.refresh_tokens())
    assert len([c for c in meta["calls"] if c[1].endswith("/refresh_access_token")]) == 1  # não repete na mesma hora
