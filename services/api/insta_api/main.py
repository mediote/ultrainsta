"""API do painel local. Roda em 127.0.0.1:3791, FORA do túnel público.

Estas rotas publicam posts e enviam mensagens pela conta, então nunca podem
ficar no app do receptor (insta_agent.main), que o ngrok expõe na internet.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from collections.abc import AsyncIterable
from html import unescape
from typing import Annotated, Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from insta_core import agents, ai, auth, crypto, graph, metrics, oauth, posts, slides, store, tenancy, tracing
from insta_core.config import get_settings

admin_app = FastAPI(title="ui-insta-agent admin", docs_url=None, redoc_url=None, openapi_url=None)
# Bloqueia DNS rebinding: só atende quando o navegador pediu localhost.
# No Docker Compose o Next chama este serviço pelo nome ("admin"), definido em INSTA_ADMIN_HOSTS.
admin_app.add_middleware(TrustedHostMiddleware, allowed_hosts=[*get_settings().admin_hosts, "testserver"])

SESSION_COOKIE = "insta_session"
PUBLIC_PATHS = {"/api/auth/login", "/api/auth/signup", "/api/auth/logout"}
# Ações de sessão que qualquer membro pode fazer, mesmo com papel de leitura.
SELF_SERVICE_PATHS = {"/api/accounts/select"}


@admin_app.middleware("http")
async def require_session(request: Request, call_next):
    """Toda rota exige sessão válida, roda no escopo da organização da sessão e respeita o papel.

    - leitor: só consulta; editor: também age (responder, publicar, agentes);
    - administração (/api/settings) é de administradores e donos.
    """
    path = request.url.path
    if path in PUBLIC_PATHS or not path.startswith("/api/"):
        return await call_next(request)
    session = await run_in_threadpool(auth.resolve_session, request.cookies.get(SESSION_COOKIE))
    if session is None:
        return JSONResponse({"detail": "faça login para continuar"}, status_code=401)
    role = session["role"]
    if path.startswith("/api/settings") and not auth.role_at_least(role, "admin"):
        return JSONResponse({"detail": "só administradores acessam a administração"}, status_code=403)
    self_service = path.startswith("/api/auth/") or path in SELF_SERVICE_PATHS
    if request.method not in ("GET", "HEAD", "OPTIONS") and not self_service and not auth.role_at_least(role, "editor"):
        return JSONResponse({"detail": "seu papel só permite consulta"}, status_code=403)
    tenancy.set_org(session["organization"]["id"])
    tenancy.set_account(session["account"]["id"] if session["account"] else None)
    tenancy.set_user({**session["user"], "role": role})
    request.state.session = session
    return await call_next(request)


def _audit(action: str, detail: str = "") -> None:
    user = tenancy.current_user()
    store.audit(get_settings().db_path, action, detail, user.get("id"), user.get("email", ""))


def _handle(request: Request) -> str:
    account = request.state.session["account"]
    return f"@{account['username']}" if account and account["username"] else ""


MAX_COMMENT_REPLY = 2200
MAX_DM = 1000


# ── modelos ────────────────────────────────────────────────────────────────


class Check(BaseModel):
    ok: bool
    detail: str = ""


class Status(BaseModel):
    receiver: Check
    tunnel: Check
    token: Check
    webhook: Check
    ai: Check
    account: str = ""
    followers: int | None = None
    public_base: str
    pending: int
    quota_used: int | None = None
    quota_total: int | None = None
    credentials: dict[str, bool]


class EventOut(BaseModel):
    id: int
    kind: str
    status: str
    username: str
    sender_id: str
    text: str
    media_id: str
    parent_id: str
    received_at: int
    reply_text: str | None = None
    replied_at: int | None = None
    agent_state: str | None = None  # replied | draft | escalated | skipped | error | none | stale
    draft_text: str | None = None
    needs_human: bool = False
    agent_reason: str | None = None


class EventDetail(EventOut):
    raw: dict


class ReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_COMMENT_REPLY)


class ReplyOut(BaseModel):
    event: EventOut
    reply_id: str


class Published(BaseModel):
    media_id: str = ""
    permalink: str = ""
    published_at: str = ""


class PostOut(BaseModel):
    name: str
    slides: list[str]
    caption: str
    published: Published | None = None
    content: slides.PostContent | None = None
    fact_check: list[str] = []


class GenerateIn(BaseModel):
    topic: str = Field(min_length=8, max_length=1500)
    points: int = Field(default=5, ge=2, le=8)
    model: str = ai.DEFAULT_MODEL
    skills: list[str] = []
    instruction: str = Field(default="", max_length=500)


class DeleteIn(BaseModel):
    confirm: str


class CaptionIn(BaseModel):
    text: str = Field(max_length=posts.MAX_CAPTION)


class PublishIn(BaseModel):
    confirm: str


class MediaOut(BaseModel):
    id: str
    caption: str = ""
    media_type: str = ""
    permalink: str = ""
    timestamp: str = ""
    image_url: str = ""
    likes: int = 0
    comments: int = 0
    insights: dict[str, int] = {}


class SkillOut(BaseModel):
    id: str
    name: str
    description: str


class ModelOut(BaseModel):
    id: str
    label: str
    hint: str


class AIOptions(BaseModel):
    models: list[ModelOut]
    skills: list[SkillOut]
    default_model: str
    default_skills: list[str]
    auth: Check


class DraftIn(BaseModel):
    kind: Literal["reply_comment", "reply_dm", "caption"]
    event_id: int | None = None
    post: str | None = None
    model: str = ai.DEFAULT_MODEL
    skills: list[str] = []
    instruction: str = Field(default="", max_length=500)


Channel = Literal["message", "comment"]


class AgentIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    enabled: bool = False
    mode: Literal["auto", "draft"] = "draft"
    channels: list[Channel] = Field(default=["message"], min_length=1)
    model: str = ai.DEFAULT_MODEL
    instructions: str = Field(default="", max_length=6000)
    skills: list[str] = Field(default=[], max_length=ai.MAX_SKILLS)
    disclosure: str = Field(default="", max_length=200)
    max_per_user_hour: int = Field(default=5, ge=1, le=60)
    max_per_day: int = Field(default=100, ge=1, le=2000)


class AgentOut(AgentIn):
    id: int
    created_at: int
    updated_at: int


class AgentTestIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    kind: Channel = "message"
    username: str = Field(default="pessoa_de_teste", max_length=60)


class RunStep(BaseModel):
    node: str
    detail: str
    ms: int = 0


class RunOut(BaseModel):
    id: int
    agent_id: int | None = None
    agent_name: str
    event_id: int | None = None
    username: str = ""
    sender_id: str = ""
    kind: str = ""
    message: str = ""
    dry_run: bool = False
    outcome: str
    reason: str = ""
    intent: str = ""
    reply_text: str = ""
    steps: list[RunStep] = []
    trace_url: str = ""
    model: str = ""
    cost_usd: float = 0
    duration_ms: int = 0
    created_at: int


class AgentsState(BaseModel):
    paused: bool
    worker: Check
    langfuse: Check
    ai: Check
    langfuse_url: str = ""


class PauseIn(BaseModel):
    paused: bool


# ── utilidades ─────────────────────────────────────────────────────────────


def _event_out(row, username: str | None = None) -> EventOut:
    return EventOut(
        id=row["id"],
        kind=row["kind"],
        status=row["status"],
        username=username if username is not None else (row["username"] or ""),
        sender_id=row["sender_id"] or "",
        text=row["text"] or "",
        media_id=row["media_id"] or "",
        parent_id=row["parent_id"] or "",
        received_at=row["received_at"],
        reply_text=row["reply_text"],
        replied_at=row["replied_at"],
        agent_state=row["agent_state"],
        draft_text=row["draft_text"],
        needs_human=bool(row["needs_human"]),
        agent_reason=row["agent_reason"],
    )


def _username(row) -> str:
    """Nome de quem escreveu. DMs só trazem o id, então consultamos a Meta uma vez e guardamos."""
    if row["username"]:
        return row["username"]
    sender = row["sender_id"]
    if not sender or not sender.isdigit():
        return ""
    db = get_settings().db_path
    cached = store.cached_username(db, sender)
    if cached is not None:
        return cached
    name = graph.username_for(sender)
    if name:
        store.cache_username(db, sender, name)
    return name


def _get_event(event_id: int):
    row = store.get_event(get_settings().db_path, event_id)
    if row is None:
        raise HTTPException(status_code=404, detail="evento não existe")
    return row


def _post_out(post: posts.Post) -> PostOut:
    return PostOut(
        name=post.name,
        slides=post.slides,
        caption=post.caption,
        published=Published(**post.published) if post.published else None,
        content=_valid_content(post.content),
        fact_check=list(post.fact_check),
    )


def _valid_content(raw: dict | None) -> slides.PostContent | None:
    if raw is None:
        return None
    try:
        return slides.PostContent.model_validate(raw)
    except ValueError:
        return None  # post.json editado à mão e fora do formato: o painel só não mostra o editor


def _get_post(name: str) -> posts.Post:
    try:
        return posts.get_post(name)
    except posts.PostError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


def _graph_error(exc: graph.GraphError) -> HTTPException:
    return HTTPException(status_code=502, detail=str(exc))


def _probe(url: str, timeout: float) -> Check:
    try:
        response = httpx.get(url, timeout=timeout)
    except httpx.HTTPError as exc:
        return Check(ok=False, detail=f"sem resposta ({type(exc).__name__})")
    return Check(ok=response.status_code == 200, detail=f"HTTP {response.status_code}")


# ── status ─────────────────────────────────────────────────────────────────


@admin_app.get("/api/status")
def status() -> Status:
    s = get_settings()
    result = Status(
        receiver=_probe(f"{s.receiver_url}/health", 3),
        tunnel=_probe(f"{s.public_base}/health", 8),
        token=Check(ok=False),
        webhook=Check(ok=False),
        ai=Check(ok=False),
        public_base=s.public_base,
        pending=store.count_events(s.db_path, "pending"),
        credentials={
            "INSTAGRAM_ACCESS_TOKEN": bool(store.list_accounts(s.db_path)),
            "INSTAGRAM_APP_SECRET": bool(s.app_secret),
            "INSTAGRAM_VERIFY_TOKEN": bool(s.verify_token),
        },
    )
    try:
        account = graph.account()
        result.token = Check(ok=True, detail="válido")
        result.account = account.get("username", "")
        active = store.active_account(s.db_path)
        if active and result.account and active["username"] != result.account:
            store.set_account_username(s.db_path, active["id"], result.account)  # contas vindas do .env chegam sem nome
        result.followers = account.get("followers_count")
    except graph.GraphError as exc:
        result.token = Check(ok=False, detail=str(exc))
    try:
        fields = sorted({f for sub in graph.subscriptions() for f in sub.get("subscribed_fields", [])})
        result.webhook = Check(ok=bool(fields), detail=", ".join(fields) or "nenhum campo assinado")
    except graph.GraphError as exc:
        result.webhook = Check(ok=False, detail=str(exc))
    try:
        limit = graph.publishing_limit()
        result.quota_used, result.quota_total = limit["used"], limit["total"]
    except graph.GraphError:
        pass
    auth = ai.auth_status()
    result.ai = Check(ok=bool(auth["logged_in"]), detail=str(auth["detail"]))
    return result


# ── caixa de entrada ───────────────────────────────────────────────────────


@admin_app.get("/api/events")
def list_events(
    status: Annotated[Literal["pending", "done", "all"], Query()] = "pending",
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[EventOut]:
    rows = store.list_events(get_settings().db_path, None if status == "all" else status, limit)
    if status == "pending":
        rows = list(reversed(rows))  # mais recentes primeiro
    return [_event_out(row, _username(row)) for row in rows]


@admin_app.get("/api/events/{event_id}")
def get_event(event_id: int) -> EventDetail:
    row = _get_event(event_id)
    base = _event_out(row, _username(row))
    return EventDetail(**base.model_dump(), raw=json.loads(row["raw"]))


@admin_app.post("/api/events/{event_id}/reply")
def reply_event(event_id: int, body: ReplyIn) -> ReplyOut:
    """Envia a resposta DE VERDADE. O painel só chama depois da confirmação do usuário."""
    row = _get_event(event_id)
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="resposta vazia")
    if row["reply_id"]:
        raise HTTPException(status_code=409, detail="este evento já foi respondido pelo painel")
    try:
        if row["kind"] == "comment":
            reply_id = graph.reply_to_comment(row["event_key"].removeprefix("comment:"), text)
        elif row["kind"] == "message":
            if len(text) > MAX_DM:
                raise HTTPException(status_code=422, detail=f"mensagem com {len(text)} caracteres; o limite é {MAX_DM}")
            reply_id = graph.send_dm(row["sender_id"], text)
        else:
            raise HTTPException(status_code=422, detail=f"não sei responder eventos do tipo {row['kind']}")
    except graph.GraphError as exc:
        raise _graph_error(exc) from None
    db = get_settings().db_path
    store.record_reply(db, event_id, text, reply_id)
    _audit("event.reply", f"evento {event_id} ({row['kind']})")
    return ReplyOut(event=_event_out(_get_event(event_id)), reply_id=reply_id)


@admin_app.post("/api/events/{event_id}/done")
def mark_done(event_id: int) -> EventOut:
    _get_event(event_id)
    store.set_status(get_settings().db_path, event_id, "done")
    return _event_out(_get_event(event_id))


@admin_app.post("/api/events/{event_id}/reopen")
def reopen(event_id: int) -> EventOut:
    _get_event(event_id)
    store.set_status(get_settings().db_path, event_id, "pending")
    return _event_out(_get_event(event_id))


# ── posts locais ───────────────────────────────────────────────────────────


@admin_app.get("/api/posts")
def list_posts() -> list[PostOut]:
    return [_post_out(post) for post in posts.list_posts()]


@admin_app.post("/api/posts/generate")
async def generate_post(body: GenerateIn, request: Request) -> PostOut:
    """Cria um RASCUNHO com texto da IA e gera as imagens. Não publica nada."""
    if tenancy.current_account() is None:
        raise HTTPException(status_code=409, detail="conecte uma conta do Instagram antes de criar posts")
    handle = _handle(request)
    try:
        generated = await ai.generate_post(body.topic, body.points, body.model, body.skills, body.instruction)
    except ai.AIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    today = datetime.now(ZoneInfo(get_settings().timezone)).strftime("%Y-%m-%d")

    def build() -> str:
        name = posts.new_name(generated.content.tag, today)
        path = posts.write_content(name, generated.content.model_dump(), generated.fact_check, create=True)
        (path / "caption.txt").write_text(generated.caption.strip() + "\n", encoding="utf-8")
        try:
            slides.render(path, generated.content, handle)
        except slides.SlideError:
            pass  # o texto fica salvo; o painel oferece "gerar imagens de novo"
        return name

    name = await run_in_threadpool(build)
    return _post_out(posts.get_post(name))


@admin_app.put("/api/posts/{name}/content")
def save_content(name: str, body: slides.PostContent, request: Request) -> PostOut:
    """Salva o texto dos slides de um rascunho e gera as imagens de novo."""
    _get_post(name)
    try:
        path = posts.write_content(name, body.model_dump())
        slides.render(path, body, _handle(request))
    except posts.PostError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except slides.SlideError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    return _post_out(posts.get_post(name))


@admin_app.post("/api/posts/{name}/delete")
def delete_post(name: str, body: DeleteIn) -> dict[str, bool]:
    """Apaga um rascunho. Exige o nome no corpo; posts publicados não são apagados."""
    _get_post(name)
    if body.confirm != name:
        raise HTTPException(status_code=422, detail="confirmação não confere com o nome do post")
    try:
        posts.delete_draft(name)
    except posts.PostError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return {"deleted": True}


@admin_app.get("/api/posts/{name}")
def get_post(name: str) -> PostOut:
    return _post_out(_get_post(name))


@admin_app.get("/api/posts/{name}/slides/{filename}")
def get_slide(name: str, filename: str) -> FileResponse:
    try:
        return FileResponse(posts.slide_path(name, filename), media_type="image/jpeg")
    except posts.PostError:
        raise HTTPException(status_code=404, detail="imagem não existe") from None


@admin_app.put("/api/posts/{name}/caption")
def save_caption(name: str, body: CaptionIn) -> PostOut:
    _get_post(name)
    try:
        return _post_out(posts.save_caption(name, body.text))
    except posts.PostError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@admin_app.post("/api/posts/{name}/publish")
def publish_post(name: str, body: PublishIn) -> PostOut:
    """Publica DE VERDADE. Exige o nome do post no corpo como confirmação."""
    post = _get_post(name)
    if body.confirm != name:
        raise HTTPException(status_code=422, detail="confirmação não confere com o nome do post")
    if post.published:
        raise HTTPException(status_code=409, detail="este post já foi publicado")
    try:
        result = graph.publish_carousel(post.path)
    except graph.GraphError as exc:
        raise _graph_error(exc) from None
    _audit("post.publish", f"{name} -> {result['permalink']}")
    return _post_out(posts.mark_published(name, result["media_id"], result["permalink"]))


# ── publicados e métricas ──────────────────────────────────────────────────


@admin_app.get("/api/media")
def list_media(limit: Annotated[int, Query(ge=1, le=30)] = 12) -> list[MediaOut]:
    try:
        items = graph.list_media(limit)
    except graph.GraphError as exc:
        raise _graph_error(exc) from None
    return [
        MediaOut(
            id=item["id"],
            caption=item.get("caption", ""),
            media_type=item.get("media_type", ""),
            permalink=item.get("permalink", ""),
            timestamp=item.get("timestamp", ""),
            image_url=item.get("thumbnail_url") or item.get("media_url") or "",
            likes=item.get("like_count", 0),
            comments=item.get("comments_count", 0),
            insights=graph.media_insights(item["id"]),
        )
        for item in items
    ]


# ── painel de métricas ──────────────────────────────────────────────────────


@admin_app.get("/api/dashboard")
def dashboard(days: Annotated[int, Query(ge=1, le=90)] = 30) -> dict:
    """Métricas da conta em uso no período, com o período anterior para comparação."""
    return metrics.dashboard(days)


# ── IA ─────────────────────────────────────────────────────────────────────


@admin_app.get("/api/ai/options")
def ai_options() -> AIOptions:
    skills = ai.list_skills()
    installed = {skill.id for skill in skills}
    auth = ai.auth_status()
    return AIOptions(
        models=[ModelOut(**model) for model in ai.MODELS],
        skills=[SkillOut(id=s.id, name=s.name, description=s.description) for s in skills],
        default_model=get_settings().ai_model,
        default_skills=[s for s in ai.DEFAULT_SKILLS if s in installed],
        auth=Check(ok=bool(auth["logged_in"]), detail=str(auth["detail"])),
    )


def _slide_texts(post: posts.Post) -> str:
    """Texto dos slides, lido dos HTML que o build.py deixa ao lado das imagens."""
    texts = []
    for index, slide in enumerate(post.slides, start=1):
        html_path = post.path / "slides" / slide.replace(".jpg", ".html")
        if not html_path.is_file():
            continue
        html = re.sub(r"<style.*?</style>", " ", html_path.read_text(encoding="utf-8"), flags=re.S)
        main = re.search(r"<main>(.*?)</main>", html, flags=re.S)
        text = unescape(re.sub(r"<[^>]+>", " ", main.group(1) if main else html))
        texts.append(f"Slide {index}: {' '.join(text.split())}")
    return "\n".join(texts)


def _draft_context(body: DraftIn) -> dict[str, str]:
    if body.kind == "caption":
        if not body.post:
            raise HTTPException(status_code=422, detail="informe o post")
        post = _get_post(body.post)
        return {"slides": _slide_texts(post), "legenda_atual": post.caption}
    if body.event_id is None:
        raise HTTPException(status_code=422, detail="informe o evento")
    row = _get_event(body.event_id)
    expected = "comment" if body.kind == "reply_comment" else "message"
    if row["kind"] != expected:
        raise HTTPException(status_code=422, detail="tipo de rascunho não combina com o evento")
    context = {"autor": row["username"] or "", "texto": row["text"] or ""}
    if row["kind"] == "comment" and row["media_id"]:
        try:
            context["legenda_do_post"] = graph.call("GET", row["media_id"], fields="caption", timeout=20).get("caption", "")
        except graph.GraphError:
            pass
    return context


def _draft_request(body: DraftIn) -> tuple[DraftIn, dict[str, str]]:
    """Valida e monta o contexto ANTES de o streaming começar, para os erros saírem como HTTP."""
    return body, _draft_context(body)


@admin_app.post("/api/ai/draft", response_class=EventSourceResponse)
async def ai_draft(
    request: Annotated[tuple[DraftIn, dict[str, str]], Depends(_draft_request)],
) -> AsyncIterable[ServerSentEvent]:
    """Rascunho em streaming. Só devolve texto: quem envia é o usuário, em outra rota."""
    body, context = request
    try:
        async for chunk in ai.draft(body.kind, context, body.model, body.skills, body.instruction):
            yield ServerSentEvent(data={"text": chunk}, event="delta")
        yield ServerSentEvent(data={}, event="done")
    except ai.AIError as exc:
        yield ServerSentEvent(data={"message": str(exc)}, event="error")


# ── agentes ─────────────────────────────────────────────────────────────────


def _check_agent(body: AgentIn) -> dict:
    if body.model not in {m["id"] for m in ai.MODELS}:
        raise HTTPException(status_code=422, detail=f"modelo desconhecido: {body.model}")
    installed = {skill.id for skill in ai.list_skills()}
    missing = [skill for skill in body.skills if skill not in installed]
    if missing:
        raise HTTPException(status_code=422, detail=f"skill não instalada: {', '.join(missing)}")
    if body.enabled and not body.instructions.strip():
        raise HTTPException(status_code=422, detail="escreva as instruções do agente antes de ativá-lo")
    return body.model_dump()


def _get_agent(agent_id: int) -> dict:
    agent = store.get_agent(get_settings().db_path, agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="agente não existe")
    return agent


@admin_app.get("/api/agents/state")
def agents_state() -> AgentsState:
    s = get_settings()
    beat = int(store.get_setting(s.db_path, "worker_heartbeat", "0") or 0)
    age = int(time.time()) - beat
    worker = Check(ok=beat > 0 and age < 30, detail=f"último sinal há {age} s" if beat else "nunca rodou: suba o serviço worker")
    langfuse_ok, langfuse_detail = tracing.check()
    # A credencial que importa é a do worker (é ele quem roda os agentes); sem worker, vale a deste processo.
    seen = store.get_org_setting(s.db_path, "worker_ai")
    if worker.ok and "|" in seen:
        flag, detail = seen.split("|", 1)
        ai_check = Check(ok=flag == "1", detail=detail)
    else:
        auth = ai.auth_status()
        ai_check = Check(ok=bool(auth["logged_in"]), detail=str(auth["detail"]))
    return AgentsState(
        paused=store.get_org_setting(s.db_path, agents.PAUSED_KEY) == "1",
        worker=worker,
        langfuse=Check(ok=langfuse_ok, detail=langfuse_detail),
        ai=ai_check,
        langfuse_url=s.langfuse_public_url if langfuse_ok else "",
    )


@admin_app.post("/api/agents/pause")
def pause_agents(body: PauseIn) -> AgentsState:
    """Interruptor geral: com pausa, nenhum agente responde nem rascunha."""
    store.set_org_setting(get_settings().db_path, agents.PAUSED_KEY, "1" if body.paused else "0")
    _audit("agents.pause" if body.paused else "agents.resume")
    return agents_state()


@admin_app.get("/api/agents")
def list_agents() -> list[AgentOut]:
    return [AgentOut(**agent) for agent in store.list_agents(get_settings().db_path)]


@admin_app.post("/api/agents")
def create_agent(body: AgentIn) -> AgentOut:
    try:
        created = store.create_agent(get_settings().db_path, _check_agent(body))
    except store.NoAccountError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    _audit("agent.create", f"{created['name']} (ativo: {created['enabled']}, modo: {created['mode']})")
    return AgentOut(**created)


@admin_app.put("/api/agents/{agent_id}")
def update_agent(agent_id: int, body: AgentIn) -> AgentOut:
    _get_agent(agent_id)
    updated = store.update_agent(get_settings().db_path, agent_id, _check_agent(body))
    _audit("agent.update", f"{updated['name']} (ativo: {updated['enabled']}, modo: {updated['mode']})")
    return AgentOut(**updated)


@admin_app.post("/api/agents/{agent_id}/delete")
def delete_agent(agent_id: int) -> dict[str, bool]:
    agent = _get_agent(agent_id)
    _audit("agent.delete", agent["name"])
    return {"deleted": store.delete_agent(get_settings().db_path, agent_id)}


@admin_app.post("/api/agents/{agent_id}/test")
async def test_agent(agent_id: int, body: AgentTestIn) -> RunOut:
    """Roda o agente numa mensagem de exemplo. Nunca envia nada ao Instagram."""
    agent = _get_agent(agent_id)
    event = {
        "id": None,
        "kind": body.kind,
        "text": body.text,
        "username": body.username,
        "sender_id": f"teste-{body.username}",
        "received_at": int(time.time()),
        "event_key": "",
    }
    return RunOut(**await agents.run(agent, event, dry_run=True))


@admin_app.get("/api/runs")
def list_runs(
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    agent_id: Annotated[int | None, Query()] = None,
) -> list[RunOut]:
    return [RunOut(**run) for run in store.list_runs(get_settings().db_path, limit, agent_id)]


# ── login ───────────────────────────────────────────────────────────────────


class SignupIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    password: str = Field(min_length=12, max_length=200)
    name: str = Field(min_length=1, max_length=80)
    organization: str = Field(default="", max_length=80)


class LoginIn(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


class SessionOut(BaseModel):
    user: dict
    organization: dict
    role: str
    accounts: list[dict] = []
    account: dict | None = None


class SelectAccountIn(BaseModel):
    account_id: int


def _start_session(response: Response, token: str) -> SessionOut:
    response.set_cookie(
        SESSION_COOKIE, token, max_age=auth.SESSION_SECONDS, httponly=True, samesite="lax",
        secure=get_settings().cookie_secure, path="/",
    )
    return SessionOut(**auth.resolve_session(token))


@admin_app.post("/api/auth/signup")
def signup(body: SignupIn, response: Response) -> SessionOut:
    try:
        token = auth.signup(body.email, body.name, body.password, body.organization)
    except auth.AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    return _start_session(response, token)


@admin_app.post("/api/auth/login")
def login(body: LoginIn, response: Response) -> SessionOut:
    try:
        token = auth.login(body.email, body.password)
    except auth.AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    if not token:
        raise HTTPException(status_code=401, detail="e-mail ou senha incorretos")
    return _start_session(response, token)


@admin_app.post("/api/auth/logout")
def logout(request: Request, response: Response) -> dict[str, bool]:
    auth.logout(request.cookies.get(SESSION_COOKIE))
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


class PasswordIn(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(min_length=12, max_length=200)


@admin_app.post("/api/auth/password")
def change_password(body: PasswordIn) -> dict[str, bool]:
    try:
        auth.change_password(tenancy.current_user()["id"], body.current, body.new)
    except auth.AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    _audit("user.password", "trocou a própria senha")
    return {"ok": True}


@admin_app.get("/api/auth/me")
def me(request: Request) -> SessionOut:
    return SessionOut(**request.state.session)


@admin_app.post("/api/accounts/select")
def select_account(body: SelectAccountIn, request: Request) -> SessionOut:
    """Troca a conta do Instagram em que o painel está trabalhando (vale para esta sessão)."""
    token = request.cookies.get(SESSION_COOKIE)
    try:
        auth.select_account(token, tenancy.current_org(), body.account_id)
    except auth.AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    return SessionOut(**auth.resolve_session(token))


# ── administração da organização (administradores e donos) ──────────────────

SECRET_LABELS = {
    "anthropic_api_key": "Chave de API da Anthropic",
    "claude_oauth_token": "Token de assinatura Claude (claude setup-token)",
    "anthropic_workspace_id": "ID do workspace da Anthropic (só para chave de API sem workspace)",
}


class SecretStatus(BaseModel):
    key: str
    label: str
    set: bool
    hint: str = ""
    updated_at: int | None = None


class SettingsOut(BaseModel):
    organization: dict
    secrets: list[SecretStatus]
    ai: Check
    encryption: Check


class SecretIn(BaseModel):
    value: str = Field(min_length=8, max_length=4000)


class MemberIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    name: str = Field(min_length=1, max_length=80)
    role: Literal["viewer", "editor", "admin", "owner"]
    password: str = Field(min_length=12, max_length=200)


class MemberOut(BaseModel):
    id: int
    email: str
    name: str
    role: str


class AccountIn(BaseModel):
    token: str = Field(min_length=20, max_length=1000)


class AccountOut(BaseModel):
    id: int
    ig_user_id: str
    username: str = ""
    created_at: int | None = None
    token_expires_at: int | None = None
    webhooks: bool | None = None  # só ao conectar: se a assinatura dos webhooks deu certo


class AuditOut(BaseModel):
    id: int
    user_email: str
    action: str
    detail: str
    created_at: int


class OrganizationIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)


def _secret_key(key: str) -> str:
    if key not in SECRET_LABELS:
        raise HTTPException(status_code=422, detail=f"segredo desconhecido; aceitos: {', '.join(SECRET_LABELS)}")
    return key


@admin_app.get("/api/settings")
def get_org_settings(request: Request) -> SettingsOut:
    s = get_settings()
    try:
        hints = store.secret_hints(s.db_path)
        crypto.encrypt("teste")
        encryption = Check(ok=True, detail="segredos cifrados com a INSTA_SECRET_KEY")
    except crypto.CryptoError as exc:
        hints, encryption = {}, Check(ok=False, detail=str(exc))
    auth_state = ai.auth_status() if encryption.ok else {"logged_in": False, "detail": "sem chave de cifra"}
    return SettingsOut(
        organization=request.state.session["organization"],
        secrets=[
            SecretStatus(key=key, label=label, set=key in hints, **hints.get(key, {}))
            for key, label in SECRET_LABELS.items()
        ],
        ai=Check(ok=bool(auth_state["logged_in"]), detail=str(auth_state["detail"])),
        encryption=encryption,
    )


@admin_app.put("/api/settings/organization")
def rename_organization(body: OrganizationIn) -> dict:
    org_id = tenancy.current_org()
    with store.connect(get_settings().db_path) as db:
        db.execute("UPDATE organizations SET name = ? WHERE id = ?", (body.name.strip(), org_id))
    _audit("organization.rename", body.name.strip())
    return {"id": org_id, "name": body.name.strip()}


@admin_app.put("/api/settings/secrets/{key}")
def set_secret(key: str, body: SecretIn) -> SecretStatus:
    """Grava um segredo. O valor nunca volta por nenhuma rota: só dá para trocar ou apagar."""
    key = _secret_key(key)
    if key == "anthropic_workspace_id" and not re.fullmatch(r"[A-Za-z0-9_-]{4,128}", body.value.strip()):
        # Vai num cabeçalho HTTP: só o formato de um id, nada que abra outro cabeçalho.
        raise HTTPException(status_code=422, detail="o ID do workspace tem só letras, números, _ e - (ex.: wrkspc_01...)")
    try:
        store.set_secret(get_settings().db_path, key, body.value.strip())
    except crypto.CryptoError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from None
    _audit("secret.set", key)
    return SecretStatus(key=key, label=SECRET_LABELS[key], set=True, hint=crypto.hint(body.value.strip()))


@admin_app.post("/api/settings/secrets/{key}/clear")
def clear_secret(key: str) -> SecretStatus:
    key = _secret_key(key)
    store.clear_secret(get_settings().db_path, key)
    _audit("secret.clear", key)
    return SecretStatus(key=key, label=SECRET_LABELS[key], set=False)


@admin_app.get("/api/settings/members")
def list_members() -> list[MemberOut]:
    return [MemberOut(**member) for member in auth.list_members(tenancy.current_org())]


@admin_app.post("/api/settings/members")
def add_member(body: MemberIn) -> MemberOut:
    try:
        member = auth.add_member(
            tenancy.current_org(), body.email, body.name, body.role, body.password, tenancy.current_user()["role"]
        )
    except auth.AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    _audit("member.add", f"{member['email']} como {member['role']}")
    return MemberOut(**member)


@admin_app.post("/api/settings/members/{user_id}/remove")
def remove_member(user_id: int) -> dict[str, bool]:
    try:
        auth.remove_member(tenancy.current_org(), user_id, tenancy.current_user()["role"])
    except auth.AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    _audit("member.remove", f"usuário {user_id}")
    return {"removed": True}


@admin_app.get("/api/settings/accounts")
def list_accounts() -> list[AccountOut]:
    return [AccountOut(**account) for account in store.list_accounts(get_settings().db_path)]


@admin_app.post("/api/settings/accounts")
def add_account(body: AccountIn) -> AccountOut:
    """Conecta uma conta do Instagram colando um token. Confere o token na Meta antes de guardar (cifrado)."""
    try:
        ig_user_id, username = oauth.identify(body.token.strip())
    except oauth.OAuthError as exc:
        status = 422 if "recusou" in str(exc) else exc.status
        raise HTTPException(status_code=status, detail=str(exc)) from None
    return _save_connection(ig_user_id, username, body.token.strip(), None)


class OAuthIn(BaseModel):
    code: str = Field(min_length=1, max_length=2000)
    state: str = Field(min_length=1, max_length=2000)


class ConnectUrlOut(BaseModel):
    url: str
    redirect_uri: str


@admin_app.get("/api/settings/accounts/connect-url")
def connect_url(request: Request) -> ConnectUrlOut:
    """URL do login do Instagram para conectar uma conta. O `state` fica preso a quem pediu e vale uma vez."""
    ok, problem = oauth.configured()
    if not ok:
        raise HTTPException(status_code=409, detail=f"login do Instagram indisponível: {problem}")
    url, nonce = oauth.authorize_url(tenancy.current_org(), tenancy.current_user()["id"])
    auth.set_oauth_nonce(request.cookies.get(SESSION_COOKIE), nonce)
    return ConnectUrlOut(url=url, redirect_uri=oauth.redirect_uri())


@admin_app.post("/api/settings/accounts/oauth")
def complete_oauth(body: OAuthIn, request: Request) -> AccountOut:
    """Conclui o login do Instagram: confere o `state`, troca o código e guarda o token de 60 dias."""
    ok, problem = oauth.configured()
    if not ok:
        raise HTTPException(status_code=409, detail=f"login do Instagram indisponível: {problem}")
    try:
        nonce = oauth.verify_state(body.state, tenancy.current_org(), tenancy.current_user()["id"])
        if not auth.consume_oauth_nonce(request.cookies.get(SESSION_COOKIE), nonce):
            raise oauth.OAuthError("este pedido de conexão já foi usado; comece de novo em Administração", 403)
        token, expires_at = oauth.long_lived(oauth.exchange_code(body.code))
        ig_user_id, username = oauth.identify(token)
    except oauth.OAuthError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    return _save_connection(ig_user_id, username, token, expires_at)


def _save_connection(ig_user_id: str, username: str, token: str, expires_at: int | None) -> AccountOut:
    """Conta nova entra; conta desta organização (mesmo desconectada) volta com o mesmo id; de outra, é recusada."""
    s = get_settings()
    existing = store.find_account(s.db_path, ig_user_id)
    if existing is not None and existing["org_id"] != tenancy.current_org():
        if existing["disconnected_at"] is None:
            raise HTTPException(status_code=409, detail="esta conta do Instagram já está conectada a outra organização")
        store.release_ig_id(s.db_path, existing["id"])  # a outra organização desconectou: começa do zero aqui
        existing = None
    if existing is None:
        return _connect_account(ig_user_id, username, token, expires_at)
    try:
        store.update_account_token(s.db_path, existing["id"], token, expires_at)
    except crypto.CryptoError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from None
    store.set_account_username(s.db_path, existing["id"], username)
    webhooks = _subscribe(existing["id"])
    _audit("account.reconnect", f"@{username} ({ig_user_id})" + ("" if webhooks else " — webhooks não assinados"))
    return AccountOut(id=existing["id"], ig_user_id=ig_user_id, username=username, token_expires_at=expires_at, webhooks=webhooks)


def _subscribe(account_id: int) -> bool:
    """Assina os webhooks da conta. Sem isso a Meta não entrega nada; a conta fica conectada e o painel avisa."""
    with tenancy.account_scope(tenancy.current_org(), account_id):
        try:
            graph.subscribe("comments,messages")
            return True
        except graph.GraphError:
            return False


def _connect_account(ig_user_id: str, username: str, token: str, expires_at: int | None) -> AccountOut:
    """Guarda a conta (token cifrado) e assina os webhooks dela. Sem assinatura a Meta não entrega nada."""
    s = get_settings()
    try:
        account = store.add_account(s.db_path, ig_user_id, username, token, expires_at)
    except crypto.CryptoError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from None
    webhooks = _subscribe(account["id"])
    _audit("account.add", f"@{username} ({ig_user_id})" + ("" if webhooks else " — webhooks não assinados"))
    return AccountOut(**account, webhooks=webhooks)


@admin_app.post("/api/settings/accounts/{account_id}/remove")
def remove_account(account_id: int) -> dict[str, bool]:
    if not store.remove_account(get_settings().db_path, account_id):
        raise HTTPException(status_code=404, detail="conta não encontrada")
    _audit("account.remove", f"conta {account_id}")
    return {"removed": True}


@admin_app.get("/api/settings/audit")
def list_audit(limit: Annotated[int, Query(ge=1, le=500)] = 100) -> list[AuditOut]:
    return [AuditOut(**entry) for entry in store.list_audit(get_settings().db_path, limit)]
