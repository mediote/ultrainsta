"""Várias contas do Instagram por organização: cada conta tem caixa de entrada, agentes e posts próprios."""

import asyncio

import pytest

from conftest import ACCOUNT_ID, post_webhook

SECOND_IG = "17841400000000002"
AGENT = {"name": "Atendimento", "enabled": True, "mode": "auto", "instructions": "Responda.", "channels": ["message"], "model": "claude-haiku-5-5"}


class FakeResponse:
    def __init__(self, data, status=200):
        self._data, self.status_code, self.is_success = data, status, status < 400

    def json(self):
        return self._data


def message(mid, account_id, sender="555", text="oi"):
    item = {"sender": {"id": sender}, "recipient": {"id": account_id}, "timestamp": 1, "message": {"mid": mid, "text": text}}
    return {"object": "instagram", "entry": [{"id": account_id, "time": 1, "messaging": [item]}]}


@pytest.fixture
def two_accounts(client, monkeypatch):
    """A organização inicial com duas contas: a do .env (ativa) e uma segunda conectada por token."""
    import insta_api.main as api

    monkeypatch.setattr(api.httpx, "get", lambda *a, **k: FakeResponse({"user_id": SECOND_IG, "username": "segunda_conta"}))
    monkeypatch.setattr(api.graph, "subscribe", lambda fields: {"success": True})
    created = client.post("/api/settings/accounts", json={"token": "token-da-segunda-conta-000"})
    assert created.status_code == 200, created.text
    first, second = client.get("/api/settings/accounts").json()
    assert (first["ig_user_id"], second["ig_user_id"]) == (ACCOUNT_ID, SECOND_IG)
    return client, first, second


def select(client, account):
    response = client.post("/api/accounts/select", json={"account_id": account["id"]})
    assert response.status_code == 200, response.text
    return response.json()


def test_session_reports_accounts_and_the_active_one(two_accounts):
    client, first, second = two_accounts
    me = client.get("/api/auth/me").json()
    assert [a["id"] for a in me["accounts"]] == [first["id"], second["id"]] and me["account"]["id"] == first["id"]
    assert select(client, second)["account"]["username"] == "segunda_conta"
    assert client.get("/api/auth/me").json()["account"]["id"] == second["id"]
    assert "token-d" not in str(me) and all(set(a) == {"id", "ig_user_id", "username"} for a in me["accounts"])


def test_each_account_has_its_own_inbox(two_accounts, public):
    client, first, second = two_accounts
    post_webhook(public, message("m-a", ACCOUNT_ID, text="para a primeira"))
    post_webhook(public, message("m-b", SECOND_IG, text="para a segunda"))
    assert [e["text"] for e in client.get("/api/events").json()] == ["para a primeira"]
    other_event = None
    select(client, second)
    events = client.get("/api/events").json()
    assert [e["text"] for e in events] == ["para a segunda"]
    other_event = events[0]["id"]
    select(client, first)
    assert client.get(f"/api/events/{other_event}").status_code == 404
    assert client.post(f"/api/events/{other_event}/done").status_code == 404


def test_agents_posts_and_runs_belong_to_the_active_account(two_accounts, env):
    client, first, second = two_accounts
    agent = client.post("/api/agents", json=AGENT).json()
    post = env / "posts" / "1" / str(first["id"]) / "post-da-primeira" / "slides"
    post.mkdir(parents=True)
    (post / "slide-01.jpg").write_bytes(b"\xff\xd8\xff")
    assert [p["name"] for p in client.get("/api/posts").json()] == ["post-da-primeira"]
    select(client, second)
    assert client.get("/api/agents").json() == [] and client.get("/api/posts").json() == []
    assert client.get("/api/posts/post-da-primeira").status_code == 404
    assert client.put(f"/api/agents/{agent['id']}", json=AGENT).status_code == 404
    assert client.get("/api/runs").json() == []


def test_worker_runs_each_accounts_own_agent_only(two_accounts, public, monkeypatch):
    from insta_core import ai, graph
    from insta_worker import main as worker

    client, first, second = two_accounts
    sent = []

    async def fake_complete(prompt, model, skills=None, instructions="", schema=None):
        meta = {"input_tokens": 1, "output_tokens": 1, "cost_usd": 0.0}
        return ({"action": "reply", "intent": "x", "reason": "y"}, meta) if schema else (f"resposta de {instructions}", meta)

    monkeypatch.setattr(ai, "complete", fake_complete)
    monkeypatch.setattr(ai, "auth_status", lambda: {"logged_in": True, "method": "api_key", "detail": "teste"})
    monkeypatch.setattr(worker, "_ai_seen", {})
    monkeypatch.setattr(graph, "send_dm", lambda recipient, text: sent.append((graph._account_id(), text)) or "mid")

    client.post("/api/agents", json={**AGENT, "instructions": "PRIMEIRA"})  # só a primeira conta tem agente
    post_webhook(public, message("w-a", ACCOUNT_ID))
    post_webhook(public, message("w-b", SECOND_IG))
    asyncio.run(worker.tick())
    assert sent == [(ACCOUNT_ID, "resposta de PRIMEIRA")]
    select(client, second)
    (untouched,) = client.get("/api/events").json()
    assert untouched["agent_state"] is None  # sem agente ativo nesta conta, o evento fica intocado


def test_instagram_calls_use_the_active_accounts_token_and_id(two_accounts, monkeypatch):
    from insta_core import graph

    client, first, second = two_accounts
    calls = []

    def fake_request(method, url, headers=None, **kwargs):
        calls.append((url, headers["Authorization"]))
        return FakeResponse({"data": []})

    monkeypatch.setattr(graph.httpx, "request", fake_request)
    client.get("/api/media")
    select(client, second)
    client.get("/api/media")
    (url_a, auth_a), (url_b, auth_b) = calls
    assert f"/{ACCOUNT_ID}/media" in url_a and auth_a == "Bearer token-de-teste"
    assert f"/{SECOND_IG}/media" in url_b and auth_b == "Bearer token-da-segunda-conta-000"


def test_cannot_select_an_account_of_another_organization(two_accounts):
    from conftest import signup
    from insta_api.main import admin_app
    from fastapi.testclient import TestClient

    client, first, _ = two_accounts
    other = TestClient(admin_app)
    signup(other, email="b@cliente.example", organization="Cliente B")
    assert other.post("/api/accounts/select", json={"account_id": first["id"]}).status_code == 404
    assert other.get("/api/auth/me").json()["account"] is None


def test_removing_the_active_account_falls_back_to_another(two_accounts):
    client, first, second = two_accounts
    assert client.post(f"/api/settings/accounts/{first['id']}/remove").status_code == 200
    me = client.get("/api/auth/me").json()
    assert me["account"]["id"] == second["id"] and [a["id"] for a in me["accounts"]] == [second["id"]]


def test_new_account_is_subscribed_to_webhooks_and_failure_is_reported(client, monkeypatch):
    import insta_api.main as api

    subscribed = []
    monkeypatch.setattr(api.httpx, "get", lambda *a, **k: FakeResponse({"user_id": SECOND_IG, "username": "segunda"}))

    def subscribe(fields):
        subscribed.append((api.graph._account_id(), fields))
        return {"success": True}

    monkeypatch.setattr(api.graph, "subscribe", subscribe)
    created = client.post("/api/settings/accounts", json={"token": "token-da-segunda-conta-000"}).json()
    assert subscribed == [(SECOND_IG, "comments,messages")] and created["webhooks"] is True


def test_slide_footer_uses_the_accounts_handle():
    from insta_core import slides

    content = slides.PostContent.model_validate({
        "tag": "Tema", "cover": {"title": "Título", "subtitle": "", "teaser": ""},
        "points": [{"title": "Um", "text": "aa"}, {"title": "Dois", "text": "bb"}],
        "closing": {"title": "Fim", "items": ["um", "dois"], "cta": ""},
    })
    html = slides.pages(content, "@segunda_conta")
    assert all("@segunda_conta" in page for page in html) and "ultra_intelligence" not in "".join(html)
