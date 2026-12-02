"""Worker dos agentes: observa a fila e roda o agente ativo em cada evento novo.

    python -m insta_worker.main

Fica separado do receptor público de propósito: o receptor só grava o evento e
responde à Meta; quem chama a IA e envia respostas é este processo.
"""

from __future__ import annotations

import asyncio
import logging
import signal
import time

from insta_core import agents, ai, store, tenancy
from insta_core.config import get_settings

POLL_SECONDS = 3
MAX_AGE_SECONDS = 15 * 60  # eventos mais velhos que isso nunca são respondidos sozinhos
HEARTBEAT_KEY = "worker_heartbeat"
AI_KEY = "worker_ai"  # credencial de IA vista pelo worker, para o painel mostrar
AI_CHECK_SECONDS = 60

_ai_seen: dict[int, tuple[float, bool]] = {}  # organização -> (quando conferi, tem credencial)

logger = logging.getLogger("insta_worker")


def _ai_available(db, org_id: int) -> bool:
    checked_at, ok = _ai_seen.get(org_id, (0.0, False))
    if time.time() - checked_at > AI_CHECK_SECONDS:
        auth = ai.auth_status()
        ok = bool(auth["logged_in"])
        _ai_seen[org_id] = (time.time(), ok)
        store.set_org_setting(db, AI_KEY, f"{'1' if ok else '0'}|{auth['detail']}")
        if not ok:
            logger.warning("organização %s sem credencial de IA: os agentes dela não vão rodar", org_id)
    return ok


async def _tick_org(db, org_id: int) -> int:
    if not _ai_available(db, org_id):
        return 0  # sem IA os eventos ficam intocados, em vez de virarem erro
    if store.get_org_setting(db, agents.PAUSED_KEY) == "1":
        return 0
    if not any(agent["enabled"] for agent in store.list_agents(db)):
        return 0  # sem agente ativo, os eventos ficam intocados para quando houver um
    handled = 0
    for row in store.claim_events(db, MAX_AGE_SECONDS):
        try:
            record = await agents.handle_event(row)
        except Exception:
            logger.exception("falha ao tratar o evento %s", row["id"])
            store.finish_event(db, row["id"], "error", needs_human=True, reason="falha interna do worker")
            continue
        handled += 1
        if record:
            logger.info("org %s evento %s -> %s (%s) em %d ms", org_id, row["id"], record["outcome"], record["agent_name"], record["duration_ms"])
        else:
            logger.info("org %s evento %s sem agente para o canal %s", org_id, row["id"], row["kind"])
    return handled


async def tick() -> int:
    """Uma passada por todas as organizações, cada uma no seu próprio escopo de dados."""
    db = get_settings().db_path
    store.set_setting(db, HEARTBEAT_KEY, str(int(time.time())))
    handled = 0
    for org_id in store.list_org_ids(db):
        with tenancy.org_scope(org_id):
            try:
                handled += await _tick_org(db, org_id)
            except Exception:
                logger.exception("falha ao processar a organização %s; seguindo para as próximas", org_id)
    return handled


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    logger.info("worker dos agentes no ar")
    while not stop.is_set():
        try:
            await tick()
        except Exception:
            logger.exception("falha no ciclo do worker")
        try:
            await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)
        except asyncio.TimeoutError:
            pass
    logger.info("worker encerrado")


if __name__ == "__main__":
    asyncio.run(main())
