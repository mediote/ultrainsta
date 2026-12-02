import json

import pytest
from fastapi.testclient import TestClient

ACCOUNT_ID = "17841448417907249"


@pytest.fixture
def env(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "INSTAGRAM_ACCESS_TOKEN=token-de-teste\nINSTAGRAM_APP_SECRET=s\nINSTAGRAM_VERIFY_TOKEN=v\n"
        f"INSTAGRAM_BUSINESS_ACCOUNT_ID={ACCOUNT_ID}\nINSTAGRAM_DATA_DIR={tmp_path / 'data'}\n"
    )
    monkeypatch.setenv("INSTAGRAM_ENV_FILE", str(env_file))
    from insta_agent import config

    post = tmp_path / "posts" / "meu-post"
    (post / "slides").mkdir(parents=True)
    for i in (1, 2):
        (post / "slides" / f"slide-0{i}.jpg").write_bytes(b"\xff\xd8\xff")
        (post / "slides" / f"slide-0{i}.html").write_text(f"<style>x{{}}</style><main><h2>Título {i}</h2><p>Corpo {i}</p></main>")
    (post / "caption.txt").write_text("legenda original")
    monkeypatch.setattr(config, "POSTS_DIR", tmp_path / "posts")
    return tmp_path


@pytest.fixture
def client(env):
    from insta_agent.admin import admin_app

    return TestClient(admin_app)


@pytest.fixture
def graph(monkeypatch):
    """Nenhum teste fala com a Meta: toda chamada passa por aqui e fica registrada."""
    from insta_agent import graph as real

    calls = []

    def fake_call(method, path, **kwargs):
        calls.append((method, path, kwargs))
        if path.endswith("/replies"):
            return {"id": "reply-1"}
        if path.endswith("/messages"):
            return {"message_id": "mid-out-1"}
        if kwargs.get("fields") == "username":
            return {"username": "fulano"}
        return {}

    monkeypatch.setattr(real, "call", fake_call)
    return calls


def add_event(kind="comment", key="c1", username="alguem", sender="555", text="oi"):
    from insta_agent import store
    from insta_agent.config import get_settings
    from insta_agent.events import Event

    event = Event(f"{kind}:{key}", kind, sender, username, text, "m1" if kind == "comment" else "", "", 1, False, "{}")
    store.insert_event(get_settings().db_path, event)
    return store.list_events(get_settings().db_path, None, 10)[0]["id"]


def test_rejects_foreign_host_header(client):
    assert client.get("/api/posts", headers={"Host": "evil.example.com"}).status_code == 400
    assert client.get("/api/posts", headers={"Host": "capriciously-lawless-shae.ngrok-free.dev"}).status_code == 400
    assert client.get("/api/posts", headers={"Host": "127.0.0.1:3791"}).status_code == 200


def test_public_receiver_has_no_admin_routes(env):
    from insta_agent.main import app

    public = TestClient(app)
    for path in ("/api/status", "/api/events", "/api/posts", "/api/ai/options"):
        assert public.get(path).status_code == 404, path
    assert public.post("/api/posts/meu-post/publish", json={"confirm": "meu-post"}).status_code == 404


def test_events_list_and_dm_username_lookup_is_cached(client, graph):
    add_event()
    add_event(kind="message", key="m1", username="", sender="777", text="olá")
    rows = client.get("/api/events").json()
    assert {r["kind"]: r["username"] for r in rows} == {"comment": "alguem", "message": "fulano"}
    client.get("/api/events")
    assert sum(1 for c in graph if c[2].get("fields") == "username") == 1


def test_reply_to_comment_sends_records_and_marks_done(client, graph):
    event_id = add_event()
    r = client.post(f"/api/events/{event_id}/reply", json={"text": "  obrigado!  "})
    assert r.status_code == 200 and r.json()["reply_id"] == "reply-1"
    assert ("POST", "c1/replies", {"message": "obrigado!"}) in graph
    event = client.get(f"/api/events/{event_id}").json()
    assert (event["status"], event["reply_text"]) == ("done", "obrigado!")
    assert client.post(f"/api/events/{event_id}/reply", json={"text": "de novo"}).status_code == 409
    assert sum(1 for c in graph if c[1].endswith("/replies")) == 1


def test_reply_to_dm_uses_sender_id_and_enforces_limit(client, graph):
    event_id = add_event(kind="message", key="m1", username="", sender="777")
    assert client.post(f"/api/events/{event_id}/reply", json={"text": "x" * 1001}).status_code == 422
    assert not [c for c in graph if c[1].endswith("/messages")]
    assert client.post(f"/api/events/{event_id}/reply", json={"text": "oi"}).status_code == 200
    (call,) = [c for c in graph if c[1].endswith("/messages")]
    assert call[2]["json_body"] == {"recipient": {"id": "777"}, "message": {"text": "oi"}}


def test_empty_reply_and_missing_event(client, graph):
    event_id = add_event()
    assert client.post(f"/api/events/{event_id}/reply", json={"text": "   "}).status_code == 422
    assert client.post(f"/api/events/{event_id}/reply", json={"text": ""}).status_code == 422
    assert client.post("/api/events/999/reply", json={"text": "oi"}).status_code == 404
    assert graph == []


def test_meta_error_becomes_502_and_event_stays_pending(client, monkeypatch):
    from insta_agent import graph as real

    def boom(*a, **k):
        raise real.GraphError("Meta recusou (HTTP 400): fora da janela de 24 horas", 400)

    monkeypatch.setattr(real, "call", boom)
    event_id = add_event(kind="message", key="m1", sender="777")
    r = client.post(f"/api/events/{event_id}/reply", json={"text": "oi"})
    assert r.status_code == 502 and "24 horas" in r.json()["detail"]
    assert client.get(f"/api/events/{event_id}").json()["status"] == "pending"


def test_done_and_reopen(client, graph):
    event_id = add_event()
    assert client.post(f"/api/events/{event_id}/done").json()["status"] == "done"
    assert client.get("/api/events").json() == []
    assert client.post(f"/api/events/{event_id}/reopen").json()["status"] == "pending"


def test_posts_caption_and_slide_file_safety(client):
    (post,) = client.get("/api/posts").json()
    assert (post["name"], post["slides"], post["caption"], post["published"]) == (
        "meu-post", ["slide-01.jpg", "slide-02.jpg"], "legenda original", None)
    assert client.get("/api/posts/meu-post/slides/slide-01.jpg").headers["content-type"] == "image/jpeg"
    for bad in ("/api/posts/meu-post/slides/slide-01.html", "/api/posts/meu-post/slides/..%2fcaption.jpg",
                "/api/posts/..%2f..%2fdata/slides/x.jpg", "/api/posts/nao-existe"):
        assert client.get(bad).status_code == 404, bad
    assert client.put("/api/posts/meu-post/caption", json={"text": "nova legenda"}).json()["caption"] == "nova legenda"
    assert client.put("/api/posts/meu-post/caption", json={"text": "x" * 2201}).status_code == 422


def test_publish_needs_confirmation_and_never_republishes(client, env, monkeypatch):
    from insta_agent import graph as real

    published = []

    def fake_publish(post_dir, on_progress=None):
        published.append(post_dir.name)
        return {"media_id": "123", "permalink": "https://instagram.com/p/x/"}

    monkeypatch.setattr(real, "publish_carousel", fake_publish)
    assert client.post("/api/posts/meu-post/publish", json={"confirm": "outro"}).status_code == 422
    assert client.post("/api/posts/meu-post/publish", json={}).status_code == 422
    assert published == []
    r = client.post("/api/posts/meu-post/publish", json={"confirm": "meu-post"})
    assert r.status_code == 200 and r.json()["published"]["media_id"] == "123"
    assert json.loads((env / "posts" / "meu-post" / "published.json").read_text())["permalink"].endswith("/p/x/")
    assert client.post("/api/posts/meu-post/publish", json={"confirm": "meu-post"}).status_code == 409
    assert client.put("/api/posts/meu-post/caption", json={"text": "tarde demais"}).status_code == 409
    assert published == ["meu-post"]


def sse_events(response):
    events = []
    for block in response.text.replace("\r\n", "\n").strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line)
        if "event" in fields:
            events.append((fields["event"], json.loads(fields.get("data", "{}"))))
    return events


def test_ai_draft_streams_and_builds_context_without_sending_anything(client, graph, monkeypatch):
    from insta_agent import ai

    seen = {}

    async def fake_draft(kind, context, model, skills, instruction):
        seen.update(kind=kind, context=context, model=model, skills=skills, instruction=instruction)
        for piece in ("Olá", ", tudo bem?"):
            yield piece

    monkeypatch.setattr(ai, "draft", fake_draft)
    event_id = add_event(text="quanto custa?")
    r = client.post("/api/ai/draft", json={"kind": "reply_comment", "event_id": event_id, "model": "claude-haiku-5-5",
                                           "skills": ["social"], "instruction": "mais curto"})
    assert [e for e in sse_events(r)] == [("delta", {"text": "Olá"}), ("delta", {"text": ", tudo bem?"}), ("done", {})]
    assert seen["context"]["texto"] == "quanto custa?" and seen["skills"] == ["social"] and seen["instruction"] == "mais curto"
    assert not [c for c in graph if c[0] == "POST"]
    assert client.get(f"/api/events/{event_id}").json()["status"] == "pending"

    r = client.post("/api/ai/draft", json={"kind": "caption", "post": "meu-post"})
    assert sse_events(r)[-1][0] == "done"
    assert "Slide 1: Título 1 Corpo 1" in seen["context"]["slides"] and seen["context"]["legenda_atual"]


def test_ai_draft_reports_errors_and_validates_input(client, graph, monkeypatch):
    from insta_agent import ai

    async def failing(*a, **k):
        raise ai.AIError("O Claude Code não está logado nesta máquina.")
        yield ""

    monkeypatch.setattr(ai, "draft", failing)
    event_id = add_event()
    r = client.post("/api/ai/draft", json={"kind": "reply_comment", "event_id": event_id})
    assert sse_events(r) == [("error", {"message": "O Claude Code não está logado nesta máquina."})]
    assert client.post("/api/ai/draft", json={"kind": "reply_dm", "event_id": event_id}).status_code == 422
    assert client.post("/api/ai/draft", json={"kind": "caption"}).status_code == 422
    assert client.post("/api/ai/draft", json={"kind": "outro", "event_id": event_id}).status_code == 422


CONTENT = {
    "tag": "Agentes de IA",
    "cover": {"title": "Seu agente passaria numa auditoria?", "subtitle": "3 controles", "teaser": "O último salva"},
    "points": [{"title": f"Ponto {i}", "text": f"Explicação {i}"} for i in (1, 2, 3)],
    "closing": {"title": "Resumo", "items": ["um", "dois", "três"], "cta": "Salve"},
}


@pytest.fixture
def fake_render(monkeypatch):
    """Sem navegador nos testes: registra o que seria renderizado e cria os arquivos."""
    from insta_agent import slides

    rendered = []

    def render(post_dir, content):
        rendered.append((post_dir.name, content))
        (post_dir / "slides").mkdir(exist_ok=True)
        names = [f"slide-{i:02d}.jpg" for i in range(1, len(content.points) + 3)]
        for name in names:
            (post_dir / "slides" / name).write_bytes(b"\xff\xd8\xff")
        return names

    monkeypatch.setattr(slides, "render", render)
    return rendered


def test_generate_creates_a_draft_and_never_publishes(client, graph, fake_render, monkeypatch):
    from insta_agent import ai

    async def fake_generate(topic, points, model, skills, instruction):
        assert (topic, points) == ("observabilidade de agentes", 3)
        return ai.GeneratedPost(content=CONTENT, caption="Legenda gerada pela IA #teste", fact_check=["conferir o nome do serviço"])

    monkeypatch.setattr(ai, "generate_post", fake_generate)
    r = client.post("/api/posts/generate", json={"topic": "observabilidade de agentes", "points": 3})
    assert r.status_code == 200, r.text
    post = r.json()
    assert post["name"].endswith("-agentes-de-ia") and post["published"] is None
    assert len(post["slides"]) == 5 and post["caption"] == "Legenda gerada pela IA #teste"
    assert post["fact_check"] == ["conferir o nome do serviço"] and post["content"]["cover"]["title"].startswith("Seu agente")
    assert graph == []  # nenhuma chamada à Meta
    second = client.post("/api/posts/generate", json={"topic": "observabilidade de agentes", "points": 3}).json()
    assert second["name"] == post["name"] + "-2"


def test_generate_validates_input_and_reports_ai_failure(client, fake_render, monkeypatch):
    from insta_agent import ai

    assert client.post("/api/posts/generate", json={"topic": "curto"}).status_code == 422
    assert client.post("/api/posts/generate", json={"topic": "um tema razoável", "points": 9}).status_code == 422

    async def failing(*a, **k):
        raise ai.AIError("A IA não devolveu um post no formato esperado.")

    monkeypatch.setattr(ai, "generate_post", failing)
    r = client.post("/api/posts/generate", json={"topic": "um tema razoável"})
    assert r.status_code == 502 and "formato esperado" in r.json()["detail"]
    assert [p["name"] for p in client.get("/api/posts").json()] == ["meu-post"]


def test_edit_slide_text_rerenders_and_is_locked_after_publish(client, env, fake_render, monkeypatch):
    from insta_agent import graph as real

    r = client.put("/api/posts/meu-post/content", json=CONTENT)
    assert r.status_code == 200 and len(r.json()["slides"]) == 5 and fake_render[-1][0] == "meu-post"
    too_long = {**CONTENT, "points": [{"title": "x" * 61, "text": "ok"}, {"title": "ok", "text": "ok"}]}
    assert client.put("/api/posts/meu-post/content", json=too_long).status_code == 422
    assert client.put("/api/posts/nao-existe/content", json=CONTENT).status_code == 404

    monkeypatch.setattr(real, "publish_carousel", lambda post_dir, on_progress=None: {"media_id": "1", "permalink": "p"})
    assert client.post("/api/posts/meu-post/publish", json={"confirm": "meu-post"}).status_code == 200
    assert client.put("/api/posts/meu-post/content", json=CONTENT).status_code == 409


def test_delete_only_removes_confirmed_drafts(client, env, monkeypatch):
    from insta_agent import graph as real

    assert client.post("/api/posts/meu-post/delete", json={"confirm": "outro"}).status_code == 422
    assert (env / "posts" / "meu-post").is_dir()
    (env / "posts" / "publicado").mkdir()
    (env / "posts" / "publicado" / "published.json").write_text("{}")
    assert client.post("/api/posts/publicado/delete", json={"confirm": "publicado"}).status_code == 409
    assert client.post("/api/posts/..%2f..%2fdata/delete", json={"confirm": "../../data"}).status_code == 404
    assert client.post("/api/posts/meu-post/delete", json={"confirm": "meu-post"}).json() == {"deleted": True}
    assert not (env / "posts" / "meu-post").exists() and (env / "posts" / "publicado").is_dir()
