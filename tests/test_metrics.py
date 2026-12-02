"""Painel de métricas: coleta diária da conta e agregados de caixa de entrada e agentes."""

import asyncio
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

TZ = ZoneInfo("UTC")
NOW = int(datetime(2026, 12, 10, 15, 0, tzinfo=TZ).timestamp())  # 10/12/2026, 15h


def day(offset: int) -> str:
    """Data ISO de `offset` dias antes de NOW (0 = hoje)."""
    return (datetime.fromtimestamp(NOW, TZ) - timedelta(days=offset)).strftime("%Y-%m-%d")


def at(offset_days: int, hour: int = 12) -> int:
    base = datetime.fromtimestamp(NOW, TZ).replace(hour=hour, minute=0, second=0) - timedelta(days=offset_days)
    return int(base.timestamp())


@pytest.fixture
def db(client, env):
    return env / "data" / "events.db"


def add_event(db, key, kind="message", received=NOW, replied=None, sender="5"):
    from insta_core import store
    from insta_core.events import Event

    store.insert_event(db, Event(f"{kind}:{key}", kind, sender, "fulana", "oi", "", "", 1, False, "{}"))
    with store.connect(db) as conn:
        conn.execute(
            "UPDATE events SET received_at = ?, replied_at = ?, status = ? WHERE event_key = ?",
            (received, replied, "done" if replied else "pending", f"{kind}:{key}"),
        )


def add_run(db, outcome, created, agent="Atendimento", cost=0.01, ms=2000, dry_run=False):
    from insta_core import store

    run_id = store.record_run(db, {
        "agent_id": 1, "agent_name": agent, "kind": "message", "outcome": outcome, "dry_run": dry_run,
        "reason": "teste", "intent": "", "message": "oi", "reply_text": "", "trace_id": "", "trace_url": "",
        "event_id": None, "sender_id": "5", "username": "fulana",
        "model": "claude-haiku-5-5", "cost_usd": cost, "duration_ms": ms, "steps": [],
    })
    with store.connect(db) as conn:
        conn.execute("UPDATE agent_runs SET created_at = ? WHERE id = ?", (created, run_id))


def test_dashboard_aggregates_the_period_and_compares_with_the_previous_one(client, db):
    from insta_core import metrics, store

    for offset, followers, reach in ((0, 120, 50), (1, 118, 30), (6, 100, 20), (8, 90, 400)):
        store.upsert_daily(db, day(offset), followers=followers, reach=reach, views=reach * 2)
    add_event(db, "a", received=at(0, 9), replied=at(0, 9) + 600)       # respondido em 10 min
    add_event(db, "b", received=at(1), replied=at(1) + 1800)           # 30 min
    add_event(db, "c", kind="comment", received=at(2))                 # pendente
    add_event(db, "old", received=at(9), replied=at(9) + 60)           # período anterior
    add_run(db, "replied", at(0), cost=0.02)
    add_run(db, "escalated", at(0), cost=0.01)
    add_run(db, "replied", at(3), agent="Vendas", cost=0.03, ms=4000)
    add_run(db, "replied", at(10), cost=0.5)                           # período anterior
    add_run(db, "draft", at(0), dry_run=True, cost=9)                  # teste: nunca conta

    d = metrics.dashboard(7, now=NOW, timezone="UTC")
    assert d["days"] == [day(o) for o in range(6, -1, -1)]
    assert d["followers"] == {"now": 120, "change": 20, "since": day(6)}
    assert d["totals"]["reach"] == {"value": 100, "previous": 400}
    assert d["totals"]["views"] == {"value": 200, "previous": 800}
    assert d["totals"]["received"] == {"value": 3, "previous": 1}
    assert d["totals"]["replied"] == {"value": 2, "previous": 1}
    assert d["totals"]["agent_replied"] == {"value": 2, "previous": 1}
    assert d["totals"]["ai_cost"]["value"] == pytest.approx(0.06) and d["totals"]["ai_cost"]["previous"] == pytest.approx(0.5)
    assert d["median_reply_seconds"] == 1200  # mediana de 600 e 1800

    by_day = {row["day"]: row for row in d["series"]}
    assert by_day[day(0)]["reach"] == 50 and by_day[day(0)]["followers"] == 120
    assert by_day[day(3)]["reach"] is None and by_day[day(3)]["followers"] is None  # dia sem coleta não vira zero
    assert (by_day[day(0)]["received"], by_day[day(0)]["replied"]) == (1, 1)
    assert by_day[day(2)]["received"] == 1 and by_day[day(2)]["replied"] == 0
    assert by_day[day(0)]["outcomes"] == {"replied": 1, "escalated": 1}
    assert by_day[day(3)]["outcomes"] == {"replied": 1}

    agents = {a["agent"]: a for a in d["agents"]}
    assert agents["Atendimento"]["runs"] == 2 and agents["Atendimento"]["replied"] == 1
    assert agents["Vendas"]["avg_seconds"] == pytest.approx(4.0) and agents["Vendas"]["cost"] == pytest.approx(0.03)
    assert d["collecting_since"] == day(8)


def test_empty_account_returns_zeros_and_unknowns_not_errors(client, db):
    from insta_core import metrics

    d = metrics.dashboard(30, now=NOW, timezone="UTC")
    assert len(d["days"]) == 30 and d["followers"] == {"now": None, "change": None, "since": None}
    assert d["totals"]["received"] == {"value": 0, "previous": 0} and d["totals"]["reach"] == {"value": None, "previous": None}
    assert d["median_reply_seconds"] is None and d["agents"] == [] and d["collecting_since"] is None


def test_days_are_bucketed_in_the_configured_timezone(client, db):
    from insta_core import metrics

    late = int(datetime(2026, 12, 10, 1, 30, tzinfo=TZ).timestamp())  # 01:30 UTC = 22:30 do dia 9 em São Paulo
    add_event(db, "tz", received=late)
    assert {r["day"]: r["received"] for r in metrics.dashboard(7, now=NOW, timezone="UTC")["series"]}[day(0)] == 1
    sao_paulo = {r["day"]: r["received"] for r in metrics.dashboard(7, now=NOW, timezone="America/Sao_Paulo")["series"]}
    assert sao_paulo[day(1)] == 1 and sao_paulo[day(0)] == 0


def test_upsert_keeps_known_values_when_a_later_collection_has_none(client, db):
    from insta_core import store

    store.upsert_daily(db, day(0), followers=10, reach=5)
    store.upsert_daily(db, day(0), reach=7)          # coleta parcial: não apaga os seguidores
    store.upsert_daily(db, day(0), followers=None, views=3)
    (row,) = store.list_daily(db, day(0))
    assert (row["followers"], row["reach"], row["views"]) == (10, 7, 3)


def test_collect_stores_followers_reach_series_and_totals(client, db, monkeypatch):
    from insta_core import graph, metrics, store

    calls = []

    def fake_call(method, path, **kwargs):
        calls.append((path, kwargs))
        if path == "me":
            return {"username": "ultra", "followers_count": 77, "media_count": 4}
        if kwargs.get("metric") == "reach":
            return {"data": [{"name": "reach", "values": [
                {"value": 9, "end_time": "2026-12-09T08:00:00+0000"},   # fecha o dia 8
                {"value": 12, "end_time": "2026-12-10T08:00:00+0000"},  # fecha o dia 9
            ]}]}
        return {"data": [{"name": "views", "total_value": {"value": 40}}, {"name": "total_interactions", "total_value": {"value": 6}},
                         {"name": "accounts_engaged", "total_value": {"value": 3}}]}

    monkeypatch.setattr(graph, "call", fake_call)
    metrics.collect(now=NOW, timezone="UTC")
    rows = {r["day"]: r for r in store.list_daily(db, day(5))}
    assert rows[day(0)]["followers"] == 77 and rows[day(0)]["media_count"] == 4
    assert (rows[day(2)]["reach"], rows[day(1)]["reach"]) == (9, 12)
    assert (rows[day(0)]["views"], rows[day(0)]["interactions"], rows[day(0)]["engaged"]) == (40, 6, 3)
    assert not any("access_token" in str(c) for c in calls)


def test_collect_survives_a_metric_meta_refuses(client, db, monkeypatch):
    from insta_core import graph, metrics, store

    def fake_call(method, path, **kwargs):
        if path == "me":
            return {"followers_count": 5, "media_count": 1}
        raise graph.GraphError("Meta recusou (HTTP 400): métrica indisponível para esta conta", 400)

    monkeypatch.setattr(graph, "call", fake_call)
    metrics.collect(now=NOW, timezone="UTC")  # não levanta
    (row,) = store.list_daily(db, day(0))
    assert row["followers"] == 5 and row["reach"] is None


def test_metrics_are_per_account(client, db):
    from insta_core import metrics, store, tenancy

    store.upsert_daily(db, day(0), followers=10, reach=5)
    add_event(db, "x", received=at(0))
    tenancy.set_account(999)
    d = metrics.dashboard(7, now=NOW, timezone="UTC")
    assert d["followers"]["now"] is None and d["totals"]["received"]["value"] == 0


def test_dashboard_route_validates_period_and_requires_login(client, env):
    from fastapi.testclient import TestClient
    from insta_api.main import admin_app

    ok = client.get("/api/dashboard?days=30")
    assert ok.status_code == 200 and len(ok.json()["days"]) == 30
    assert client.get("/api/dashboard?days=500").status_code == 422
    assert TestClient(admin_app).get("/api/dashboard").status_code == 401


def test_worker_collects_each_account_a_few_times_a_day(client, db, monkeypatch):
    from insta_core import metrics
    from insta_worker import main as worker

    collected = []
    monkeypatch.setattr(metrics, "collect", lambda **k: collected.append(1))
    worker._collected_at.clear()
    asyncio.run(worker.collect_metrics())
    asyncio.run(worker.collect_metrics())
    assert collected == [1]  # a segunda passada, logo em seguida, não repete
    worker._collected_at.update({k: time.time() - 7 * 3600 for k in worker._collected_at})
    asyncio.run(worker.collect_metrics())
    assert collected == [1, 1]


def test_collecting_since_is_the_first_day_with_followers_not_the_reach_history(client, db):
    from insta_core import metrics, store

    store.upsert_daily(db, day(15), reach=4)       # histórico de alcance que a Meta devolve
    store.upsert_daily(db, day(0), followers=10)   # primeira coleta feita pelo painel
    assert metrics.dashboard(30, now=NOW, timezone="UTC")["collecting_since"] == day(0)
