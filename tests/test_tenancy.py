"""Login local, organizações, papéis, isolamento entre organizações e segredos."""

import pytest
from fastapi.testclient import TestClient

from conftest import ACCOUNT_ID, OWNER, post_webhook, signup

OTHER = {"email": "outro@cliente.example", "password": "outra-senha-longa-2", "name": "Outro", "organization": "Cliente B"}
AGENT = {"name": "Atendimento", "instructions": "Responda com educação.", "channels": ["message"], "model": "claude-haiku-5-5"}


def new_client() -> TestClient:
    from insta_api.main import admin_app

    return TestClient(admin_app)


def comment(comment_id="c1", account_id=ACCOUNT_ID, sender="555"):
    value = {"from": {"id": sender, "username": "alguem"}, "media": {"id": "m1"}, "id": comment_id, "text": "olá"}
    return {"object": "instagram", "entry": [{"id": account_id, "time": 1, "changes": [{"field": "comments", "value": value}]}]}


# ── login ───────────────────────────────────────────────────────────────────


def test_everything_under_api_requires_a_session_except_auth(env):
    anonymous = new_client()
    for path in ("/api/status", "/api/events", "/api/posts", "/api/agents", "/api/runs", "/api/ai/options", "/api/settings"):
        assert anonymous.get(path).status_code == 401, path
    assert anonymous.post("/api/posts/x/publish", json={"confirm": "x"}).status_code == 401
    assert anonymous.get("/api/auth/me").status_code == 401


def test_signup_logs_in_and_first_user_inherits_the_initial_organization(env):
    client = new_client()
    me = signup(client)
    assert me["user"]["email"] == OWNER["email"] and me["role"] == "owner" and me["organization"]["id"] == 1
    assert "password" not in str(me) and client.get("/api/auth/me").json()["user"]["name"] == "Dona"
    cookie = client.cookies.get("insta_session")
    assert cookie and len(cookie) >= 40
    # a organização inicial já tem a conta do .env
    accounts = client.get("/api/settings/accounts").json()
    assert [a["ig_user_id"] for a in accounts] == [ACCOUNT_ID] and "token" not in str(accounts).lower()


def test_login_logout_and_wrong_password(env):
    signup(new_client())
    client = new_client()
    assert client.post("/api/auth/login", json={"email": OWNER["email"], "password": "errada"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "ninguem@x.example", "password": "qualquer-coisa"}).status_code == 401
    ok = client.post("/api/auth/login", json={"email": OWNER["email"].upper(), "password": OWNER["password"]})
    assert ok.status_code == 200 and client.get("/api/events").status_code == 200
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/events").status_code == 401


def test_login_is_throttled_after_repeated_failures(env):
    signup(new_client())
    client = new_client()
    for _ in range(5):
        assert client.post("/api/auth/login", json={"email": OWNER["email"], "password": "errada"}).status_code == 401
    blocked = client.post("/api/auth/login", json={"email": OWNER["email"], "password": OWNER["password"]})
    assert blocked.status_code == 429


def test_signup_validation_and_duplicate_email(env):
    client = new_client()
    assert client.post("/api/auth/signup", json={**OWNER, "password": "curta"}).status_code == 422
    assert client.post("/api/auth/signup", json={**OWNER, "email": "sem-arroba"}).status_code == 422
    signup(client)
    assert new_client().post("/api/auth/signup", json=OWNER).status_code == 409


def test_passwords_are_hashed_and_sessions_stored_as_hashes(client, env):
    import sqlite3

    raw = sqlite3.connect(env / "data" / "events.db")
    dump = " ".join(str(row) for table in ("users", "sessions") for row in raw.execute(f"SELECT * FROM {table}"))
    assert OWNER["password"] not in dump and client.cookies.get("insta_session") not in dump


# ── isolamento entre organizações ───────────────────────────────────────────


@pytest.fixture
def two_orgs(client, public):
    """Organização A (dona, com a conta do .env) com dados; organização B recém-criada."""
    post_webhook(public, comment("a1"))
    agent = client.post("/api/agents", json=AGENT).json()
    client.put("/api/settings/secrets/anthropic_api_key", json={"value": "sk-ant-segredo-da-org-A-1234"})
    other = new_client()
    me = signup(other, **OTHER)
    assert me["organization"]["id"] != 1 and me["role"] == "owner"
    event_id = client.get("/api/events").json()[0]["id"]
    return client, other, {"event": event_id, "agent": agent["id"]}


def test_second_organization_starts_empty(two_orgs):
    _, other, _ = two_orgs
    assert other.get("/api/events?status=all").json() == []
    assert other.get("/api/agents").json() == [] and other.get("/api/runs").json() == []
    assert other.get("/api/posts").json() == [] and other.get("/api/settings/accounts").json() == []
    secrets = {s["key"]: s for s in other.get("/api/settings").json()["secrets"]}
    assert secrets["anthropic_api_key"]["set"] is False


def test_other_organization_cannot_read_or_change_my_resources(two_orgs):
    client, other, ids = two_orgs
    assert other.get(f"/api/events/{ids['event']}").status_code == 404
    assert other.post(f"/api/events/{ids['event']}/done").status_code == 404
    assert other.post(f"/api/events/{ids['event']}/reply", json={"text": "invasão"}).status_code == 404
    assert other.put(f"/api/agents/{ids['agent']}", json={**AGENT, "name": "Roubado"}).status_code == 404
    assert other.post(f"/api/agents/{ids['agent']}/delete").status_code == 404
    assert other.post(f"/api/agents/{ids['agent']}/test", json={"text": "oi"}).status_code == 404
    # nada mudou para a dona
    assert client.get(f"/api/events/{ids['event']}").json()["status"] == "pending"
    assert client.get("/api/agents").json()[0]["name"] == "Atendimento"


def test_organization_without_account_cannot_call_instagram(two_orgs, monkeypatch):
    _, other, _ = two_orgs
    import httpx

    def no_network(*args, **kwargs):
        raise AssertionError("não deveria chamar a Meta sem conta conectada")

    monkeypatch.setattr(httpx, "request", no_network)
    response = other.get("/api/media")
    assert response.status_code == 502 and "conta do Instagram" in response.json()["detail"]


def test_posts_are_separate_folders_per_organization(two_orgs, env):
    client, other, _ = two_orgs
    post = env / "posts" / "1" / "meu-post" / "slides"
    post.mkdir(parents=True)
    (post / "slide-01.jpg").write_bytes(b"\xff\xd8\xff")
    assert [p["name"] for p in client.get("/api/posts").json()] == ["meu-post"]
    assert other.get("/api/posts").json() == [] and other.get("/api/posts/meu-post").status_code == 404
    assert other.get("/api/posts/meu-post/slides/slide-01.jpg").status_code == 404


def test_pause_switch_is_per_organization(two_orgs):
    client, other, _ = two_orgs
    other.post("/api/agents/pause", json={"paused": True})
    assert other.get("/api/agents/state").json()["paused"] is True
    assert client.get("/api/agents/state").json()["paused"] is False


def test_webhook_goes_to_the_organization_that_owns_the_account(two_orgs, public):
    client, other, _ = two_orgs
    assert post_webhook(public, comment("a2")).status_code == 200
    assert post_webhook(public, comment("x1", account_id="999999")).status_code == 200  # conta desconhecida: descartado
    assert sorted(e["text"] for e in client.get("/api/events").json()) == ["olá", "olá"]
    assert other.get("/api/events?status=all").json() == []


# ── papéis ──────────────────────────────────────────────────────────────────


@pytest.fixture
def team(client):
    def member(role):
        email = f"{role}@ultra.example"
        created = client.post("/api/settings/members", json={"email": email, "name": role, "role": role, "password": "senha-temporaria-9"})
        assert created.status_code == 200, created.text
        member_client = new_client()
        assert member_client.post("/api/auth/login", json={"email": email, "password": "senha-temporaria-9"}).status_code == 200
        return member_client

    return client, member


def test_viewer_reads_but_cannot_act(team):
    client, member = team
    viewer = member("viewer")
    assert viewer.get("/api/events").status_code == 200 and viewer.get("/api/agents").status_code == 200
    assert viewer.post("/api/agents", json=AGENT).status_code == 403
    assert viewer.post("/api/agents/pause", json={"paused": True}).status_code == 403
    assert viewer.get("/api/settings").status_code == 403


def test_editor_works_with_content_but_not_settings(team):
    client, member = team
    editor = member("editor")
    assert editor.post("/api/agents", json=AGENT).status_code == 200
    assert editor.get("/api/settings").status_code == 403
    assert editor.put("/api/settings/secrets/anthropic_api_key", json={"value": "x" * 20}).status_code == 403
    assert editor.post("/api/settings/members", json={"email": "a@b.example", "name": "A", "role": "owner", "password": "senha-temporaria-9"}).status_code == 403


def test_admin_manages_settings_but_only_owner_grants_owner(team):
    client, member = team
    admin = member("admin")
    assert admin.get("/api/settings").status_code == 200
    promote = admin.post("/api/settings/members", json={"email": "x@ultra.example", "name": "X", "role": "owner", "password": "senha-temporaria-9"})
    assert promote.status_code == 403
    members = {m["email"]: m["role"] for m in client.get("/api/settings/members").json()}
    assert members == {"dona@ultra.example": "owner", "admin@ultra.example": "admin"}


def test_last_owner_cannot_be_removed(team):
    client, _ = team
    me = client.get("/api/auth/me").json()["user"]["id"]
    assert client.post(f"/api/settings/members/{me}/remove").status_code == 409


# ── segredos ────────────────────────────────────────────────────────────────


def test_secret_is_write_only_encrypted_at_rest_and_audited(client, env):
    import sqlite3

    secret = "sk-ant-api03-muito-secreto-9876"
    assert client.put("/api/settings/secrets/anthropic_api_key", json={"value": secret}).status_code == 200
    settings = client.get("/api/settings").json()
    entry = {s["key"]: s for s in settings["secrets"]}["anthropic_api_key"]
    assert entry["set"] is True and entry["hint"] == "…9876" and secret not in str(settings)
    raw = sqlite3.connect(env / "data" / "events.db")
    dump = " ".join(str(row) for row in raw.execute("SELECT * FROM org_secrets"))
    assert secret not in dump and "anthropic_api_key" in dump
    assert any(a["action"] == "secret.set" and "anthropic_api_key" in a["detail"] and secret not in a["detail"]
               for a in client.get("/api/settings/audit").json())
    assert client.put("/api/settings/secrets/chave_inventada", json={"value": "x" * 20}).status_code == 422
    assert client.post("/api/settings/secrets/anthropic_api_key/clear").status_code == 200
    assert {s["key"]: s for s in client.get("/api/settings").json()["secrets"]}["anthropic_api_key"]["set"] is False


def test_organization_ai_key_reaches_the_model_call_and_never_another_organization(two_orgs, monkeypatch):
    client, other, _ = two_orgs
    from insta_core import ai, tenancy

    # Como num contêiner: sem o login do Claude Code da máquina para servir de reserva.
    monkeypatch.setattr(ai.shutil, "which", lambda name: None)
    tenancy.set_org(1)
    assert ai.credential_env() == {"ANTHROPIC_API_KEY": "sk-ant-segredo-da-org-A-1234"}
    assert ai.auth_status()["logged_in"] is True
    tenancy.set_org(other.get("/api/auth/me").json()["organization"]["id"])
    assert ai.credential_env() == {} and ai.auth_status()["logged_in"] is False
