"""Rastreamento no Langfuse. Sem chaves configuradas, tudo aqui vira no-op e os agentes rodam igual."""

from __future__ import annotations

from contextlib import contextmanager, nullcontext
from functools import lru_cache
from typing import Any

from .config import get_settings


def enabled() -> bool:
    s = get_settings()
    return bool(s.langfuse_public_key and s.langfuse_secret_key and s.langfuse_base_url)


@lru_cache(maxsize=1)
def client():
    """Cliente único do processo. O SDK envia em segundo plano; chame flush() ao fim de cada execução."""
    from langfuse import Langfuse

    s = get_settings()
    return Langfuse(public_key=s.langfuse_public_key, secret_key=s.langfuse_secret_key, base_url=s.langfuse_base_url)


def check() -> tuple[bool, str]:
    if not enabled():
        return False, "LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY e LANGFUSE_BASE_URL não estão no .env"
    try:
        ok = client().auth_check()
    except Exception as exc:  # servidor fora do ar, URL errada
        return False, f"sem resposta de {get_settings().langfuse_base_url} ({type(exc).__name__})"
    return (True, get_settings().langfuse_public_url) if ok else (False, "chaves recusadas pelo Langfuse")


def callbacks() -> list:
    """Handlers do LangChain para o grafo. Herdam o trace aberto por run_trace()."""
    if not enabled():
        return []
    from langfuse.langchain import CallbackHandler

    return [CallbackHandler()]


def trace_url(trace_id: str) -> str:
    """URL do trace para abrir no navegador (troca o endereço interno do contêiner pelo público)."""
    if not trace_id or not enabled():
        return ""
    s = get_settings()
    try:
        url = client().get_trace_url(trace_id=trace_id) or ""
    except Exception:
        return ""
    return url.replace(s.langfuse_base_url, s.langfuse_public_url, 1) if s.langfuse_public_url else url


@contextmanager
def run_trace(name: str, *, session_id: str, user_id: str, tags: list[str], metadata: dict[str, str], input: Any):
    """Abre o trace de uma execução de agente. Entrega um dict onde o trace_id aparece."""
    info = {"trace_id": "", "span": None}
    if not enabled():
        yield info
        return
    from langfuse import propagate_attributes

    langfuse = client()
    with langfuse.start_as_current_observation(as_type="agent", name=name, input=input) as span:
        with propagate_attributes(
            trace_name=name, session_id=session_id[:200], user_id=user_id[:200], tags=tags, metadata=metadata
        ):
            info["trace_id"] = langfuse.get_current_trace_id() or ""
            info["span"] = span
            yield info


def generation(name: str, *, model: str, input: Any):
    """Contexto de uma chamada ao modelo feita fora do LangChain (Claude Agent SDK)."""
    if not enabled():
        return nullcontext(None)
    return client().start_as_current_observation(as_type="generation", name=name, model=model, input=input)


def flush() -> None:
    if enabled():
        try:
            client().flush()
        except Exception:
            pass  # rastreamento nunca derruba o agente
