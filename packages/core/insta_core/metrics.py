"""Métricas do painel: coleta diária da conta na Meta e agregados da caixa de entrada e dos agentes.

A Meta não guarda a série de seguidores para contas pequenas, então a plataforma registra um
valor por dia. O alcance vem como série diária; visualizações e interações vêm como total do dia.
Um dia sem coleta fica como desconhecido (None), nunca como zero.
"""

from __future__ import annotations

import statistics
import time
from datetime import datetime, timedelta, timezone as utc_zone
from zoneinfo import ZoneInfo

from . import graph, store
from .config import get_settings

REACH_HISTORY_DAYS = 20  # quanto a Meta devolve de alcance diário (conferido na API em 2026-12-02)
TOTAL_METRICS = {"views": "views", "total_interactions": "interactions", "accounts_engaged": "engaged"}


def _zone(timezone: str | None) -> ZoneInfo:
    return ZoneInfo(timezone or get_settings().timezone)


def _day(timestamp: int, zone: ZoneInfo) -> str:
    return datetime.fromtimestamp(timestamp, zone).strftime("%Y-%m-%d")


def _days(count: int, now: int, zone: ZoneInfo, skip: int = 0) -> list[str]:
    """`count` dias terminando `skip` dias antes de hoje, do mais antigo para o mais novo."""
    today = datetime.fromtimestamp(now, zone).date()
    return [(today - timedelta(days=offset)).isoformat() for offset in range(skip + count - 1, skip - 1, -1)]


# ── coleta ──────────────────────────────────────────────────────────────────


def collect(now: int | None = None, timezone: str | None = None) -> None:
    """Coleta as métricas da conta ativa. Cada parte é independente: uma recusa da Meta não perde as outras."""
    now = now or int(time.time())
    zone = _zone(timezone)
    db = get_settings().db_path
    today = _day(now, zone)
    ig_id = graph._account_id()

    try:
        account = graph.call("GET", "me", fields="followers_count,media_count", timeout=30)
        store.upsert_daily(db, today, followers=account.get("followers_count"), media_count=account.get("media_count"))
    except graph.GraphError:
        pass

    try:
        since = now - REACH_HISTORY_DAYS * 86400
        data = graph.call("GET", f"{ig_id}/insights", metric="reach", period="day", since=since, until=now, timeout=30)
        for item in data.get("data", []):
            for point in item.get("values") or []:
                # end_time marca o FIM do dia medido; o valor pertence ao dia anterior.
                closed = datetime.fromisoformat(point["end_time"].replace("+0000", "+00:00")) - timedelta(days=1)
                if isinstance(point.get("value"), int):
                    store.upsert_daily(db, closed.astimezone(utc_zone.utc).strftime("%Y-%m-%d"), reach=point["value"])
    except (graph.GraphError, KeyError, ValueError):
        pass

    try:
        start = int(datetime.fromtimestamp(now, zone).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        data = graph.call(
            "GET", f"{ig_id}/insights", metric=",".join(TOTAL_METRICS), period="day", metric_type="total_value",
            since=start, until=now, timeout=30,
        )
        totals = {}
        for item in data.get("data", []):
            value = (item.get("total_value") or {}).get("value")
            if item.get("name") in TOTAL_METRICS and isinstance(value, int):
                totals[TOTAL_METRICS[item["name"]]] = value
        if totals:
            store.upsert_daily(db, today, **totals)
    except graph.GraphError:
        pass


# ── painel ──────────────────────────────────────────────────────────────────


def _total(rows_by_day: dict[str, dict], days: list[str], field: str) -> int | None:
    values = [rows_by_day[d][field] for d in days if d in rows_by_day and rows_by_day[d][field] is not None]
    return sum(values) if values else None


def dashboard(days: int = 30, now: int | None = None, timezone: str | None = None) -> dict:
    """Números do período (`days` dias até hoje) com o período anterior de mesmo tamanho para comparar."""
    now = now or int(time.time())
    zone = _zone(timezone)
    db = get_settings().db_path
    current, previous = _days(days, now, zone), _days(days, now, zone, skip=days)
    current_set, previous_set = set(current), set(previous)

    daily = {row["day"]: dict(row) for row in store.list_daily(db, previous[0])}
    window_start = int(datetime.fromisoformat(previous[0]).replace(tzinfo=zone).timestamp())
    events = store.events_since(db, window_start)
    runs = store.runs_since(db, window_start)

    received = {d: 0 for d in current}
    replied = {d: 0 for d in current}
    by_kind = {d: {} for d in current}
    reply_seconds: list[int] = []
    previous_received = previous_replied = 0
    for event in events:
        received_day = _day(event["received_at"], zone)
        if received_day in current_set:
            received[received_day] += 1
            by_kind[received_day][event["kind"]] = by_kind[received_day].get(event["kind"], 0) + 1
        elif received_day in previous_set:
            previous_received += 1
        if event["replied_at"]:
            replied_day = _day(event["replied_at"], zone)
            if replied_day in current_set:
                replied[replied_day] += 1
                reply_seconds.append(max(0, event["replied_at"] - event["received_at"]))
            elif replied_day in previous_set:
                previous_replied += 1

    outcomes = {d: {} for d in current}
    agents: dict[str, dict] = {}
    cost = previous_cost = 0.0
    agent_replied = previous_agent_replied = 0
    for run in runs:
        run_day = _day(run["created_at"], zone)
        if run_day in current_set:
            outcomes[run_day][run["outcome"]] = outcomes[run_day].get(run["outcome"], 0) + 1
            cost += run["cost_usd"] or 0
            agent_replied += run["outcome"] == "replied"
            agent = agents.setdefault(run["agent_name"], {"agent": run["agent_name"], "runs": 0, "replied": 0, "escalated": 0, "errors": 0, "cost": 0.0, "_ms": 0})
            agent["runs"] += 1
            agent["replied"] += run["outcome"] == "replied"
            agent["escalated"] += run["outcome"] == "escalated"
            agent["errors"] += run["outcome"] == "error"
            agent["cost"] += run["cost_usd"] or 0
            agent["_ms"] += run["duration_ms"] or 0
        elif run_day in previous_set:
            previous_cost += run["cost_usd"] or 0
            previous_agent_replied += run["outcome"] == "replied"
    agent_rows = []
    for agent in sorted(agents.values(), key=lambda a: -a["runs"]):
        agent["avg_seconds"] = round(agent.pop("_ms") / agent["runs"] / 1000, 2)
        agent["cost"] = round(agent["cost"], 6)
        agent_rows.append(agent)

    known = [(d, daily[d]["followers"]) for d in current if d in daily and daily[d]["followers"] is not None]
    followers = {
        "now": known[-1][1] if known else None,
        "change": known[-1][1] - known[0][1] if len(known) >= 2 else None,
        "since": known[0][0] if len(known) >= 2 else None,
    }

    series = [
        {
            "day": d,
            "followers": daily[d]["followers"] if d in daily else None,
            "reach": daily[d]["reach"] if d in daily else None,
            "views": daily[d]["views"] if d in daily else None,
            "interactions": daily[d]["interactions"] if d in daily else None,
            "received": received[d],
            "replied": replied[d],
            "by_kind": by_kind[d],
            "outcomes": outcomes[d],
        }
        for d in current
    ]
    return {
        "days": current,
        "followers": followers,
        "totals": {
            "reach": {"value": _total(daily, current, "reach"), "previous": _total(daily, previous, "reach")},
            "views": {"value": _total(daily, current, "views"), "previous": _total(daily, previous, "views")},
            "interactions": {"value": _total(daily, current, "interactions"), "previous": _total(daily, previous, "interactions")},
            "received": {"value": sum(received.values()), "previous": previous_received},
            "replied": {"value": sum(replied.values()), "previous": previous_replied},
            "agent_replied": {"value": agent_replied, "previous": previous_agent_replied},
            "ai_cost": {"value": round(cost, 6), "previous": round(previous_cost, 6)},
        },
        "median_reply_seconds": int(statistics.median(reply_seconds)) if reply_seconds else None,
        "series": series,
        "agents": agent_rows,
        "collecting_since": store.first_daily(db),
    }
