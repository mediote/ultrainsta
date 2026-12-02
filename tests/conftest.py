"""Base comum dos testes: ambiente isolado, usuário logado e organização ativa."""

import hashlib
import hmac
import json

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

ACCOUNT_ID = "17841448417907249"
APP_SECRET = "segredo-de-teste"
VERIFY_TOKEN = "verify-de-teste"
OWNER = {"email": "dona@ultra.example", "password": "senha-bem-longa-1", "name": "Dona", "organization": "Ultra"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Um .env temporário com a conta inicial; cada teste ganha banco e pasta de posts próprios."""
    env_file = tmp_path / ".env"
    env_file.write_text(
        "INSTAGRAM_ACCESS_TOKEN=token-de-teste\n"
        f"INSTAGRAM_APP_SECRET={APP_SECRET}\n"
        f"INSTAGRAM_VERIFY_TOKEN={VERIFY_TOKEN}\n"
        f"INSTAGRAM_BUSINESS_ACCOUNT_ID={ACCOUNT_ID}\n"
        f"INSTAGRAM_DATA_DIR={tmp_path / 'data'}\n"
        f"INSTA_SECRET_KEY={Fernet.generate_key().decode()}\n"
    )
    monkeypatch.setenv("INSTAGRAM_ENV_FILE", str(env_file))
    for name in (
        "INSTAGRAM_APP_SECRET", "META_APP_SECRET", "INSTAGRAM_VERIFY_TOKEN", "INSTAGRAM_DATA_DIR", "INSTA_SECRET_KEY",
        "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL", "LANGFUSE_HOST", "DATABASE_URL",
        "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)
    from insta_core import config, store, tenancy

    monkeypatch.setattr(config, "POSTS_DIR", tmp_path / "posts")
    store.reset_for_tests()
    tenancy.clear()
    yield tmp_path
    tenancy.clear()


def signup(client: TestClient, **overrides) -> dict:
    response = client.post("/api/auth/signup", json={**OWNER, **overrides})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def client(env):
    """Cliente logado como dona da organização inicial (a que herda a conta do .env)."""
    from insta_api.main import admin_app
    from insta_core import tenancy

    test_client = TestClient(admin_app)
    me = signup(test_client)
    tenancy.set_org(me["organization"]["id"])  # para os testes que mexem no store direto
    tenancy.set_account(me["account"]["id"])
    return test_client


@pytest.fixture
def public(env):
    """Cliente do receptor público (webhooks)."""
    from insta_webhooks.main import app

    return TestClient(app)


def sign(body: bytes, secret: str = APP_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def post_webhook(public_client: TestClient, payload: dict, secret: str = APP_SECRET):
    body = json.dumps(payload).encode()
    return public_client.post("/webhook", content=body, headers={"X-Hub-Signature-256": sign(body, secret)})
