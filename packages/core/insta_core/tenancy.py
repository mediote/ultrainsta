"""Organização ativa da requisição, do job ou do teste.

Todo acesso a dados de domínio passa por current_org(). Sem organização definida a
chamada falha: é melhor um erro do que uma consulta que enxerga os dados de todos.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

_org: ContextVar[int | None] = ContextVar("insta_org", default=None)


_user: ContextVar[dict | None] = ContextVar("insta_user", default=None)


def set_user(user: dict | None) -> None:
    _user.set(user)


def current_user() -> dict:
    """Quem está agindo: {id, email, name, role}. Vazio em jobs e no worker."""
    return _user.get() or {}


class TenancyError(RuntimeError):
    """Código de domínio rodou sem organização ativa."""


def set_org(org_id: int | None) -> None:
    _org.set(org_id)


def clear() -> None:
    _org.set(None)


def current_org() -> int:
    org_id = _org.get()
    if org_id is None:
        raise TenancyError("nenhuma organização ativa")
    return org_id


def maybe_org() -> int | None:
    return _org.get()


@contextmanager
def org_scope(org_id: int):
    """Roda um bloco como uma organização (worker, webhooks, CLI) e restaura a anterior ao sair."""
    token = _org.set(org_id)
    try:
        yield
    finally:
        _org.reset(token)
