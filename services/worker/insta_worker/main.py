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

from insta_core import agents, ai, metrics, oauth, store, tenancy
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


async def _tick_account(db, org_id: int, account_id: int) -> int:
    if not any(agent["enabled"] for agent in store.list_agents(db)):
        return 0  # sem agente ativo nesta conta, os eventos ficam intocados para quando houver um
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
            logger.info("org %s conta %s evento %s -> %s (%s) em %d ms", org_id, account_id, row["id"], record["outcome"], record["agent_name"], record["duration_ms"])
        else:
            logger.info("org %s conta %s evento %s sem agente para o canal %s", org_id, account_id, row["id"], row["kind"])
    return handled


async def tick() -> int:
    """Uma passada por todas as contas de todas as organizações, cada uma no seu próprio escopo de dados."""
    db = get_settings().db_path
    store.set_setting(db, HEARTBEAT_KEY, str(int(time.time())))
    handled = 0
    for org_id in store.list_org_ids(db):
        with tenancy.org_scope(org_id):
            try:
                if not _ai_available(db, org_id):
                    continue  # sem IA os eventos ficam intocados, em vez de virarem erro
                if store.get_org_setting(db, agents.PAUSED_KEY) == "1":
                    continue
                account_ids = [account["id"] for account in store.list_accounts(db)]
            except Exception:
                logger.exception("falha ao preparar a organização %s; seguindo para as próximas", org_id)
                continue
        for account_id in account_ids:
            with tenancy.account_scope(org_id, account_id):
                try:
                    handled += await _tick_account(db, org_id, account_id)
                except Exception:
                    logger.exception("falha ao processar a conta %s da organização %s; seguindo", account_id, org_id)
    return handled


REFRESH_EVERY_SECONDS = 3600
REFRESH_WHEN_LESS_THAN = 15 * 86400  # tokens de 60 dias: renova quando faltam menos de 15

RETRY_AFTER_FAILURE = 86400  # token novo demais, vencido ou revogado: tentar de hora em hora só enche o log

_refreshed_at: dict[int, float] = {}  # organização -> última conferência
_retry_after: dict[int, float] = {}  # conta -> quando tentar de novo depois de uma recusa


async def refresh_tokens() -> int:
    """Renova os tokens do Instagram perto de vencer, no máximo uma conferência por hora por organização."""
    db = get_settings().db_path
    renewed = 0
    for org_id in store.list_org_ids(db):
        if time.time() - _refreshed_at.get(org_id, 0.0) < REFRESH_EVERY_SECONDS:
            continue
        _refreshed_at[org_id] = time.time()
        with tenancy.org_scope(org_id):
            try:
                expiring = store.accounts_expiring(db, int(time.time()) + REFRESH_WHEN_LESS_THAN)
            except Exception:
                logger.exception("falha ao listar tokens da organização %s", org_id)
                continue
            for account in expiring:
                if time.time() < _retry_after.get(account["id"], 0.0):
                    continue
                with tenancy.account_scope(org_id, account["id"]):
                    try:
                        current = store.active_account(db)
                        token, expires_at = await asyncio.to_thread(oauth.refresh, current["token"])
                        store.update_account_token(db, account["id"], token, expires_at)
                        renewed += 1
                        logger.info("token da conta %s (org %s) renovado", account["id"], org_id)
                    except Exception as exc:  # token novo demais, vencido ou revogado
                        _retry_after[account["id"]] = time.time() + RETRY_AFTER_FAILURE
                        logger.warning(
                            "não renovei o token da conta %s (org %s): %s; tento de novo em 24 h", account["id"], org_id, exc
                        )
    return renewed


COLLECT_EVERY_SECONDS = 6 * 3600
RETRY_FAILED_COLLECT_SECONDS = 20 * 60  # a Meta recusou ou caiu: tenta de novo em minutos, não em 6 horas
METRICS_POLL_SECONDS = 60

_collected_at: dict[int, float] = {}  # conta -> última coleta de métricas


async def collect_metrics() -> int:
    """Coleta as métricas de cada conta algumas vezes por dia (o dia corrente vai sendo atualizado)."""
    db = get_settings().db_path
    collected = 0
    for org_id in store.list_org_ids(db):
        with tenancy.org_scope(org_id):
            try:
                account_ids = [account["id"] for account in store.list_accounts(db)]
            except Exception:
                logger.exception("falha ao listar contas da organização %s", org_id)
                continue
        for account_id in account_ids:
            if time.time() - _collected_at.get(account_id, 0.0) < COLLECT_EVERY_SECONDS:
                continue
            _collected_at[account_id] = time.time()
            with tenancy.account_scope(org_id, account_id):
                try:
                    succeeded = await asyncio.to_thread(metrics.collect) is not False
                except Exception:
                    logger.exception("falha ao coletar métricas da conta %s (org %s)", account_id, org_id)
                    succeeded = False
            if succeeded:
                collected += 1
            else:
                _collected_at[account_id] = time.time() - COLLECT_EVERY_SECONDS + RETRY_FAILED_COLLECT_SECONDS
    return collected


async def cycle() -> None:
    """O que precisa ser rápido: tratar eventos e manter os tokens válidos."""
    await tick()
    await refresh_tokens()


async def metrics_loop(stop: asyncio.Event) -> None:
    """Coleta de métricas em tarefa própria: fala com a Meta conta a conta e não pode atrasar os agentes."""
    while not stop.is_set():
        try:
            await collect_metrics()
        except Exception:
            logger.exception("falha na coleta de métricas")
        try:
            await asyncio.wait_for(stop.wait(), timeout=METRICS_POLL_SECONDS)
        except asyncio.TimeoutError:
            pass


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    logger.info("worker dos agentes no ar")
    metrics_task = asyncio.create_task(metrics_loop(stop))
    while not stop.is_set():
        try:
            await cycle()
        except Exception:
            logger.exception("falha no ciclo do worker")
        try:
            await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)
        except asyncio.TimeoutError:
            pass
    metrics_task.cancel()  # uma coleta em andamento não segura o encerramento
    logger.info("worker encerrado")


if __name__ == "__main__":
    asyncio.run(main())
