import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

ACCOUNT_ID = "17841448417907249"
SECRET = "segredo-de-teste"
VERIFY = "verify-de-teste"


@pytest.fixture
def client(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text(
        f"INSTAGRAM_APP_SECRET={SECRET}\n"
        f"INSTAGRAM_VERIFY_TOKEN={VERIFY}\n"
        f"INSTAGRAM_BUSINESS_ACCOUNT_ID={ACCOUNT_ID}\n"
        f"INSTAGRAM_DATA_DIR={tmp_path / 'data'}\n"
    )
    monkeypatch.setenv("INSTAGRAM_ENV_FILE", str(env))
    for name in ("INSTAGRAM_APP_SECRET", "META_APP_SECRET", "INSTAGRAM_VERIFY_TOKEN", "INSTAGRAM_DATA_DIR"):
        monkeypatch.delenv(name, raising=False)
    from insta_agent.main import app

    return TestClient(app)


def events():
    from insta_agent import store
    from insta_agent.config import get_settings

    return store.list_events(get_settings().db_path, None, 100)


def post(client, payload, secret=SECRET):
    body = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post("/webhook", content=body, headers={"X-Hub-Signature-256": signature})


def comment(comment_id="c1", sender_id="555", username="alguem", flat=False, **extra):
    value = {
        "from": {"id": sender_id, "username": username},
        "media": {"id": "m1", "media_product_type": "FEED"},
        "id": comment_id,
        "text": "olá",
        **extra,
    }
    entry = {"id": ACCOUNT_ID, "time": 1796212800}
    if flat:
        entry |= {"field": "comments", "value": value}
    else:
        entry["changes"] = [{"field": "comments", "value": value}]
    return {"object": "instagram", "entry": [entry]}


def message(mid="mid.1", sender_id="555", **extra):
    item = {
        "sender": {"id": sender_id},
        "recipient": {"id": ACCOUNT_ID},
        "timestamp": 1796212800000,
        "message": {"mid": mid, "text": "oi", **extra},
    }
    return {"object": "instagram", "entry": [{"id": ACCOUNT_ID, "time": 1796212800, "messaging": [item]}]}


def test_verification_returns_challenge_as_plain_text(client):
    r = client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "1158201444"})
    assert r.status_code == 200
    assert r.text == "1158201444"
    assert r.headers["content-type"].startswith("text/plain")


@pytest.mark.parametrize(
    "params",
    [
        {"hub.mode": "subscribe", "hub.verify_token": "errado", "hub.challenge": "1"},
        {"hub.mode": "unsubscribe", "hub.verify_token": VERIFY, "hub.challenge": "1"},
        {"hub.mode": "subscribe", "hub.challenge": "1"},
    ],
)
def test_verification_rejected(client, params):
    assert client.get("/webhook", params=params).status_code == 403


def test_post_without_or_with_wrong_signature_is_401(client):
    body = json.dumps(comment()).encode()
    assert client.post("/webhook", content=body).status_code == 401
    assert client.post("/webhook", content=body, headers={"X-Hub-Signature-256": "sha256=deadbeef"}).status_code == 401
    assert post(client, comment(), secret="outra-chave").status_code == 401
    assert events() == []


def test_signed_comment_is_stored(client):
    assert post(client, comment(parent_id="c0")).status_code == 200
    (row,) = events()
    assert (row["kind"], row["event_key"], row["username"], row["text"]) == ("comment", "comment:c1", "alguem", "olá")
    assert (row["media_id"], row["parent_id"], row["status"]) == ("m1", "c0", "pending")


def test_flat_instagram_login_shape_and_comment_id_alias(client):
    assert post(client, comment(comment_id="c2", flat=True)).status_code == 200
    payload = comment(comment_id="ignored")
    value = payload["entry"][0]["changes"][0]["value"]
    value["comment_id"] = value.pop("id")
    value["comment_id"] = "c3"
    assert post(client, payload).status_code == 200
    assert sorted(row["event_key"] for row in events()) == ["comment:c2", "comment:c3"]


def test_duplicate_delivery_is_stored_once(client):
    for _ in range(3):
        assert post(client, comment()).status_code == 200
    assert len(events()) == 1


def test_own_account_events_are_ignored(client):
    assert post(client, comment(comment_id="self", sender_id=ACCOUNT_ID, username="ultra_intelligence")).status_code == 200
    assert post(client, message(mid="echo", is_echo=True)).status_code == 200
    assert post(client, message(mid="mine", sender_id=ACCOUNT_ID)).status_code == 200
    assert events() == []


def test_message_is_stored(client):
    assert post(client, message()).status_code == 200
    (row,) = events()
    assert (row["kind"], row["event_key"], row["sender_id"], row["text"]) == ("message", "message:mid.1", "555", "oi")
    assert row["event_time"] == 1796212800


def test_meta_app_secret_is_also_accepted(client, monkeypatch):
    monkeypatch.setenv("META_APP_SECRET", "chave-do-app-meta")
    from insta_agent import config

    config._cache = None
    assert post(client, comment(), secret="chave-do-app-meta").status_code == 200
    assert len(events()) == 1


def test_no_secret_configured_rejects_everything(client, tmp_path):
    (tmp_path / ".env").write_text(f"INSTAGRAM_VERIFY_TOKEN={VERIFY}\nINSTAGRAM_DATA_DIR={tmp_path / 'data'}\n")
    from insta_agent import config

    config._cache = None
    assert post(client, comment(), secret="").status_code == 401


def test_garbage_json_still_answers_200(client):
    body = b"nao e json"
    signature = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert client.post("/webhook", content=body, headers={"X-Hub-Signature-256": signature}).status_code == 200
    assert events() == []


def test_legal_pages_are_hidden_until_configured(client):
    assert client.get("/privacidade").status_code == 404
    assert client.get("/exclusao-de-dados").status_code == 404


def test_legal_pages_render_company_and_contact(client, tmp_path):
    env = tmp_path / ".env"
    env.write_text(env.read_text() + "COMPANY_NAME=Empresa <Teste> Ltda\nPRIVACY_CONTACT_EMAIL=dados@example.com\n")
    from insta_agent import config

    config._cache = None
    for path in ("/privacidade", "/exclusao-de-dados"):
        r = client.get(path)
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/html")
        assert "Empresa &lt;Teste&gt; Ltda" in r.text
        assert "mailto:dados@example.com" in r.text
        assert "{" not in r.text.split("</style>")[1]


def test_forget_user_removes_only_that_user(client):
    post(client, comment(comment_id="a1", username="Fulana"))
    post(client, comment(comment_id="a2", sender_id="777", username="outro"))
    post(client, message(mid="m9", sender_id="555"))
    from insta_agent import store
    from insta_agent.config import get_settings

    assert store.forget_user(get_settings().db_path, "@fulana") == 1
    assert store.forget_user(get_settings().db_path, "555") == 1
    assert [row["event_key"] for row in events()] == ["comment:a2"]


def test_media_route_serves_only_slide_jpegs(client, tmp_path, monkeypatch):
    from insta_agent import config

    slides = tmp_path / "posts" / "meu-post" / "slides"
    slides.mkdir(parents=True)
    (slides / "slide-01.jpg").write_bytes(b"\xff\xd8\xff")
    (slides / "slide-01.html").write_text("x")
    (tmp_path / "posts" / "meu-post" / "caption.txt").write_text("segredo")
    monkeypatch.setattr(config, "POSTS_DIR", tmp_path / "posts")

    r = client.get("/media/meu-post/slide-01.jpg")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    for path in ("/media/meu-post/slide-01.html", "/media/meu-post/caption.txt", "/media/meu-post/nao-existe.jpg",
                 "/media/..%2f..%2f.env/x.jpg", "/media/meu-post/..%2fcaption.jpg"):
        assert client.get(path).status_code == 404, path
