"""Banco de dados. PostgreSQL quando DATABASE_URL está definido; senão, SQLite local.

O SQL é o mesmo para os dois bancos (com `?` como marcador). Todo dado de domínio
pertence a uma organização: as consultas filtram por tenancy.current_org() e, no
PostgreSQL, a mesma regra é imposta por Row-Level Security.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from . import config, crypto, tenancy
from .config import get_settings
from .events import Event

Row = Mapping[str, Any]

# ── esquema ─────────────────────────────────────────────────────────────────

TABLES = {
    "organizations": "name TEXT NOT NULL, created_at BIGINT NOT NULL",
    "users": """
        email TEXT NOT NULL UNIQUE, name TEXT NOT NULL, password_hash TEXT NOT NULL,
        is_platform_admin INTEGER NOT NULL DEFAULT 0, created_at BIGINT NOT NULL""",
    "instagram_accounts": """
        org_id BIGINT NOT NULL, ig_user_id TEXT NOT NULL UNIQUE, username TEXT NOT NULL DEFAULT '',
        access_token_enc TEXT NOT NULL, created_at BIGINT NOT NULL""",
    "events": """
        event_key TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, sender_id TEXT, username TEXT, text TEXT,
        media_id TEXT, parent_id TEXT, event_time BIGINT, received_at BIGINT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending', raw TEXT NOT NULL,
        reply_text TEXT, reply_id TEXT, replied_at BIGINT""",
    "agents": """
        name TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 0, mode TEXT NOT NULL DEFAULT 'auto',
        channels TEXT NOT NULL DEFAULT 'message', model TEXT NOT NULL, instructions TEXT NOT NULL DEFAULT '',
        skills TEXT NOT NULL DEFAULT '[]', disclosure TEXT NOT NULL DEFAULT '',
        max_per_user_hour INTEGER NOT NULL DEFAULT 5, max_per_day INTEGER NOT NULL DEFAULT 100,
        created_at BIGINT NOT NULL, updated_at BIGINT NOT NULL""",
    "agent_runs": """
        agent_id BIGINT, agent_name TEXT NOT NULL, event_id BIGINT, sender_id TEXT, username TEXT, kind TEXT,
        message TEXT, dry_run INTEGER NOT NULL DEFAULT 0, outcome TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '',
        intent TEXT NOT NULL DEFAULT '', reply_text TEXT NOT NULL DEFAULT '', steps TEXT NOT NULL DEFAULT '[]',
        trace_id TEXT NOT NULL DEFAULT '', trace_url TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '',
        cost_usd REAL NOT NULL DEFAULT 0, duration_ms INTEGER NOT NULL DEFAULT 0, created_at BIGINT NOT NULL""",
    "audit_log": """
        org_id BIGINT NOT NULL, user_id BIGINT, user_email TEXT NOT NULL DEFAULT '', action TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '', created_at BIGINT NOT NULL""",
}
KEYED_TABLES = [
    "CREATE TABLE IF NOT EXISTS usernames (user_id TEXT PRIMARY KEY, username TEXT NOT NULL, cached_at BIGINT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS memberships (org_id BIGINT NOT NULL, user_id BIGINT NOT NULL, role TEXT NOT NULL, PRIMARY KEY (org_id, user_id))",
    "CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, user_id BIGINT NOT NULL, org_id BIGINT NOT NULL, created_at BIGINT NOT NULL, expires_at BIGINT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS login_attempts (email TEXT NOT NULL, created_at BIGINT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS account_daily (org_id BIGINT NOT NULL, account_id BIGINT NOT NULL, day TEXT NOT NULL, "
    "followers BIGINT, media_count BIGINT, reach BIGINT, views BIGINT, interactions BIGINT, engaged BIGINT, "
    "updated_at BIGINT NOT NULL, PRIMARY KEY (account_id, day))",
    "CREATE TABLE IF NOT EXISTS org_settings (org_id BIGINT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (org_id, key))",
    "CREATE TABLE IF NOT EXISTS org_secrets (org_id BIGINT NOT NULL, key TEXT NOT NULL, value_enc TEXT NOT NULL, hint TEXT NOT NULL DEFAULT '', updated_at BIGINT NOT NULL, PRIMARY KEY (org_id, key))",
]
# Colunas acrescentadas a tabelas que já existiam em bancos antigos.
ADDED_COLUMNS = {
    "events": ["agent_state TEXT", "draft_text TEXT", "needs_human INTEGER", "agent_reason TEXT", "org_id BIGINT", "account_id BIGINT"],
    "agents": ["org_id BIGINT", "account_id BIGINT"],
    "agent_runs": ["org_id BIGINT", "account_id BIGINT"],
    "sessions": ["account_id BIGINT", "oauth_nonce TEXT"],
    "instagram_accounts": ["token_expires_at BIGINT", "disconnected_at BIGINT"],
}
# Tabelas cujo conteúdo é de uma organização: filtro na consulta e RLS no PostgreSQL.
ORG_TABLES = ("events", "agents", "agent_runs", "org_settings", "org_secrets", "audit_log", "account_daily")
INDEXES = [
    "CREATE INDEX IF NOT EXISTS events_org_status_idx ON events (org_id, status, id)",
    "CREATE INDEX IF NOT EXISTS agent_runs_org_created_idx ON agent_runs (org_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS audit_org_created_idx ON audit_log (org_id, created_at DESC)",
]

APP_ROLE = "insta_app"  # papel sem privilégios que as conexões assumem no PostgreSQL

_ready: set[str] = set()


def reset_for_tests() -> None:
    _ready.clear()


class _Database:
    """Camada fina sobre a conexão: aceita `?` nos dois bancos e devolve linhas por nome."""

    def __init__(self, conn: Any, postgres: bool):
        self._conn = conn
        self.postgres = postgres

    def execute(self, sql: str, params: tuple = ()) -> Any:
        return self._conn.execute(sql.replace("?", "%s") if self.postgres else sql, params)

    def columns(self, table: str) -> set[str]:
        if self.postgres:
            rows = self.execute("SELECT column_name AS name FROM information_schema.columns WHERE table_name = ?", (table,))
        else:
            rows = self._conn.execute(f"PRAGMA table_info({table})")
        return {row["name"] for row in rows.fetchall()}


def _migrate(db: _Database) -> None:
    """Cria e atualiza o esquema. Idempotente: roda a cada início de processo."""
    id_column = "id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY" if db.postgres else "id INTEGER PRIMARY KEY AUTOINCREMENT"
    for table, columns in TABLES.items():
        db.execute(f"CREATE TABLE IF NOT EXISTS {table} ({id_column}, {columns})")
    for statement in KEYED_TABLES:
        db.execute(statement)
    for table, columns in ADDED_COLUMNS.items():
        existing = db.columns(table)
        for column in columns:
            if column.split()[0] not in existing:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column}")

    # Organização inicial: herda os dados de quando o sistema tinha um dono só.
    first = db.execute("SELECT id FROM organizations ORDER BY id LIMIT 1").fetchone()
    if first is None:
        name = get_settings().company_name or "Organização inicial"
        first = db.execute("INSERT INTO organizations (name, created_at) VALUES (?, ?) RETURNING id", (name, int(time.time()))).fetchone()
    first_org = first["id"]
    for table in ("events", "agents", "agent_runs"):
        db.execute(f"UPDATE {table} SET org_id = ? WHERE org_id IS NULL", (first_org,))
    legacy_pause = db.execute("SELECT value FROM settings WHERE key = 'agents_paused'").fetchone()
    if legacy_pause:
        db.execute(
            "INSERT INTO org_settings (org_id, key, value) VALUES (?, 'agents_paused', ?) ON CONFLICT (org_id, key) DO NOTHING",
            (first_org, legacy_pause["value"]),
        )
        db.execute("DELETE FROM settings WHERE key = 'agents_paused'")

    # Conta do .env vira a primeira conta conectada da organização inicial.
    # É uma migração de uma vez só: se a conta for desconectada no painel, ela não volta no próximo início.
    s = get_settings()
    migrated = db.execute("SELECT 1 FROM settings WHERE key = 'env_account_migrated'").fetchone() is not None
    if s.account_id and s.access_token and not migrated:
        if not s.secret_key:
            # Sem chave não há como guardar o token, e sem conta todo webhook seria descartado em silêncio.
            raise crypto.CryptoError(
                "INSTA_SECRET_KEY não está definido e há uma conta do Instagram no .env para migrar; "
                "defina a chave (veja .env.example) e inicie de novo"
            )
        if db.execute("SELECT 1 FROM instagram_accounts WHERE ig_user_id = ?", (s.account_id,)).fetchone() is None:
            db.execute(
                "INSERT INTO instagram_accounts (org_id, ig_user_id, access_token_enc, created_at) VALUES (?, ?, ?, ?)",
                (first_org, s.account_id, crypto.encrypt(s.access_token), int(time.time())),
            )
        db.execute("INSERT INTO settings (key, value) VALUES ('env_account_migrated', '1') ON CONFLICT (key) DO NOTHING")

    # Dados de antes das várias contas pertencem à primeira conta da organização.
    for table in ("events", "agents", "agent_runs"):
        db.execute(
            f"UPDATE {table} SET account_id = (SELECT MIN(a.id) FROM instagram_accounts a WHERE a.org_id = {table}.org_id) "
            "WHERE account_id IS NULL"
        )
    first_accounts = {
        row["org_id"]: row["account_id"]
        for row in db.execute("SELECT org_id, MIN(id) AS account_id FROM instagram_accounts GROUP BY org_id").fetchall()
    }

    for statement in INDEXES:
        db.execute(statement)
    if db.postgres:
        # Superusuário e dono de tabela ignoram RLS. As conexões da aplicação assumem este papel sem
        # privilégios logo depois de abrir (ver connect), e é para ele que as políticas valem.
        db.execute(
            f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN "
            f"CREATE ROLE {APP_ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS; END IF; END $$"
        )
        db.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
        db.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}")
        db.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")
        for table in ORG_TABLES:
            db.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            db.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
            db.execute(f"DROP POLICY IF EXISTS org_isolation ON {table}")
            db.execute(
                f"CREATE POLICY org_isolation ON {table} "
                "USING (org_id = NULLIF(current_setting('app.org_id', true), '')::bigint) "
                "WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::bigint)"
            )
    _move_legacy_posts(first_org, first_accounts)


def _move(source: Path, target: Path) -> None:
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            shutil.move(str(source), str(target))
    except OSError:
        pass  # outro serviço moveu ao mesmo tempo


def _move_legacy_posts(first_org: int, first_accounts: dict[int, int]) -> None:
    """Traz pastas antigas para posts/<organização>/<conta>/<nome>.

    Pastas com nome numérico são níveis (organização, conta); as demais são posts.
    """
    root = config.POSTS_DIR
    if not root.is_dir():
        return
    for folder in list(root.iterdir()):  # de quando havia um dono só: posts/<nome>
        if folder.is_dir() and not folder.name.isdigit():
            _move(folder, root / str(first_org) / folder.name)
    for org_dir in root.iterdir():  # de quando havia uma conta por organização: posts/<org>/<nome>
        account_id = first_accounts.get(int(org_dir.name)) if org_dir.name.isdigit() else None
        if account_id is None or not org_dir.is_dir():
            continue
        for folder in list(org_dir.iterdir()):
            if folder.is_dir() and not folder.name.isdigit():
                _move(folder, org_dir / str(account_id) / folder.name)


@contextmanager
def connect(db_path: Path) -> Iterator[_Database]:
    """Abre a conexão, garante o esquema, aplica a organização ativa, confirma ao sair e fecha."""
    url = get_settings().database_url
    if url:
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(url, row_factory=dict_row, connect_timeout=10) as conn:
            db = _Database(conn, postgres=True)
            if url not in _ready:
                conn.execute("SELECT pg_advisory_xact_lock(727274)")  # um serviço migra por vez
                _migrate(db)
                conn.commit()
                _ready.add(url)
            conn.execute(f"SET ROLE {APP_ROLE}")
            org = tenancy.maybe_org()
            conn.execute("SELECT set_config('app.org_id', %s, false)", (str(org) if org is not None else "",))
            yield db
        return

    db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    conn = sqlite3.connect(db_path, timeout=10)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        db = _Database(conn, postgres=False)
        if str(db_path) not in _ready:
            _migrate(db)
            conn.commit()
            _ready.add(str(db_path))
        yield db
        conn.commit()
    finally:
        conn.close()


def _org() -> int:
    return tenancy.current_org()


def _acct() -> int | None:
    """Conta ativa. Com None as consultas não acham nada (account_id = NULL nunca é verdadeiro)."""
    return tenancy.current_account()


def _require_account() -> int:
    account_id = tenancy.current_account()
    if account_id is None:
        raise NoAccountError("conecte uma conta do Instagram antes de continuar")
    return account_id


class NoAccountError(RuntimeError):
    """Operação que precisa de uma conta do Instagram, numa organização sem conta ativa."""


# ── eventos ─────────────────────────────────────────────────────────────────


def insert_event(db_path: Path, event: Event, account_id: int | None = None) -> bool:
    """Grava o evento na organização ativa. Devolve False se já existia (entrega duplicada)."""
    with connect(db_path) as db:
        cursor = db.execute(
            """INSERT INTO events
               (org_id, account_id, event_key, kind, sender_id, username, text, media_id, parent_id, event_time, received_at, raw)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (event_key) DO NOTHING""",
            (
                _org(), account_id if account_id is not None else _acct(), event.key, event.kind, event.sender_id, event.username, event.text,
                event.media_id, event.parent_id, event.event_time, int(time.time()), event.raw,
            ),
        )
        return cursor.rowcount > 0


def list_events(db_path: Path, status: str | None = "pending", limit: int = 50) -> list[Row]:
    with connect(db_path) as db:
        if status:
            return db.execute(
                "SELECT * FROM events WHERE org_id = ? AND account_id = ? AND status = ? ORDER BY id LIMIT ?", (_org(), _acct(), status, limit)
            ).fetchall()
        return db.execute(
            "SELECT * FROM events WHERE org_id = ? AND account_id = ? ORDER BY id DESC LIMIT ?", (_org(), _acct(), limit)
        ).fetchall()


def get_event(db_path: Path, event_id: int) -> Row | None:
    with connect(db_path) as db:
        return db.execute(
            "SELECT * FROM events WHERE org_id = ? AND account_id = ? AND id = ?", (_org(), _acct(), event_id)
        ).fetchone()


def forget_user(db_path: Path, identifier: str) -> int:
    """Apaga todos os eventos de uma pessoa (nome de usuário ou id) na organização ativa. Devolve quantos."""
    ident = identifier.lstrip("@")
    with connect(db_path) as db:
        removed = db.execute(
            "DELETE FROM events WHERE org_id = ? AND (lower(username) = lower(?) OR sender_id = ?)", (_org(), ident, ident)
        ).rowcount
        db.execute("DELETE FROM usernames WHERE lower(username) = lower(?) OR user_id = ?", (ident, ident))
        return removed


def set_status(db_path: Path, event_id: int, status: str) -> bool:
    with connect(db_path) as db:
        return db.execute("UPDATE events SET status = ? WHERE org_id = ? AND account_id = ? AND id = ?", (status, _org(), _acct(), event_id)).rowcount > 0


def record_reply(db_path: Path, event_id: int, text: str, reply_id: str) -> bool:
    """Grava a resposta enviada e marca o evento como tratado."""
    with connect(db_path) as db:
        return db.execute(
            "UPDATE events SET reply_text = ?, reply_id = ?, replied_at = ?, status = 'done' WHERE org_id = ? AND account_id = ? AND id = ?",
            (text, reply_id, int(time.time()), _org(), _acct(), event_id),
        ).rowcount > 0


def count_events(db_path: Path, status: str) -> int:
    with connect(db_path) as db:
        return db.execute(
            "SELECT COUNT(*) AS total FROM events WHERE org_id = ? AND account_id = ? AND status = ?", (_org(), _acct(), status)
        ).fetchone()["total"]


def cached_username(db_path: Path, user_id: str) -> str | None:
    with connect(db_path) as db:
        row = db.execute("SELECT username FROM usernames WHERE user_id = ?", (user_id,)).fetchone()
        return row["username"] if row else None


def cache_username(db_path: Path, user_id: str, username: str) -> None:
    with connect(db_path) as db:
        db.execute(
            """INSERT INTO usernames (user_id, username, cached_at) VALUES (?, ?, ?)
               ON CONFLICT (user_id) DO UPDATE SET username = excluded.username, cached_at = excluded.cached_at""",
            (user_id, username, int(time.time())),
        )


def copy_from_sqlite(sqlite_path: Path) -> tuple[int, int]:
    """Copia eventos de um SQLite antigo para a organização ativa. Devolve (copiados, já existentes)."""
    skip = {"id", "org_id", "account_id"}
    source = sqlite3.connect(sqlite_path)
    source.row_factory = sqlite3.Row
    try:
        columns = [r["name"] for r in source.execute("PRAGMA table_info(events)") if r["name"] not in skip]
        rows = source.execute(f"SELECT {', '.join(columns)} FROM events ORDER BY id").fetchall()
    finally:
        source.close()
    copied = 0
    with connect(sqlite_path) as db:  # o caminho é ignorado quando DATABASE_URL está definido
        for row in rows:
            cursor = db.execute(
                f"INSERT INTO events (org_id, account_id, {', '.join(columns)}) VALUES (?, ?, {', '.join('?' * len(columns))}) "
                "ON CONFLICT (event_key) DO NOTHING",
                (_org(), _acct(), *(row[c] for c in columns)),
            )
            copied += cursor.rowcount
    return copied, len(rows) - copied


# ── organizações e contas do Instagram ──────────────────────────────────────


def list_org_ids(db_path: Path) -> list[int]:
    with connect(db_path) as db:
        return [row["id"] for row in db.execute("SELECT id FROM organizations ORDER BY id").fetchall()]


def get_org(db_path: Path, org_id: int) -> Row | None:
    with connect(db_path) as db:
        return db.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()


def account_by_ig_id(db_path: Path, ig_user_id: str) -> Row | None:
    """Usado pelo receptor de webhooks para descobrir de quem é um evento."""
    with connect(db_path) as db:
        return db.execute(
            "SELECT id, org_id, ig_user_id FROM instagram_accounts WHERE ig_user_id = ? AND disconnected_at IS NULL", (ig_user_id,)
        ).fetchone()


def find_account(db_path: Path, ig_user_id: str) -> Row | None:
    """Como account_by_ig_id, mas inclui contas desconectadas (para reconectar sem perder os dados)."""
    with connect(db_path) as db:
        return db.execute(
            "SELECT id, org_id, ig_user_id, disconnected_at FROM instagram_accounts WHERE ig_user_id = ?", (ig_user_id,)
        ).fetchone()


def list_accounts(db_path: Path) -> list[dict]:
    """Contas da organização ativa, sem o token."""
    with connect(db_path) as db:
        rows = db.execute(
            "SELECT id, ig_user_id, username, created_at, token_expires_at FROM instagram_accounts "
            "WHERE org_id = ? AND disconnected_at IS NULL ORDER BY id",
            (_org(),),
        ).fetchall()
        return [dict(row) for row in rows]


def active_account(db_path: Path) -> dict | None:
    """Conta usada nas chamadas à Meta, com o token decifrado: a ativa, ou a primeira da organização."""
    with connect(db_path) as db:
        if _acct() is not None:
            row = db.execute(
                "SELECT * FROM instagram_accounts WHERE org_id = ? AND id = ? AND disconnected_at IS NULL", (_org(), _acct())
            ).fetchone()
        else:
            row = db.execute(
                "SELECT * FROM instagram_accounts WHERE org_id = ? AND disconnected_at IS NULL ORDER BY id LIMIT 1", (_org(),)
            ).fetchone()
    if row is None:
        return None
    return {"id": row["id"], "ig_user_id": row["ig_user_id"], "username": row["username"], "token": crypto.decrypt(row["access_token_enc"])}


def add_account(db_path: Path, ig_user_id: str, username: str, token: str, expires_at: int | None = None) -> dict:
    with connect(db_path) as db:
        row = db.execute(
            "INSERT INTO instagram_accounts (org_id, ig_user_id, username, access_token_enc, token_expires_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?) RETURNING id",
            (_org(), ig_user_id, username, crypto.encrypt(token), expires_at, int(time.time())),
        ).fetchone()
        return {"id": row["id"], "ig_user_id": ig_user_id, "username": username, "token_expires_at": expires_at}


def update_account_token(db_path: Path, account_id: int, token: str, expires_at: int | None) -> None:
    with connect(db_path) as db:
        db.execute(
            "UPDATE instagram_accounts SET access_token_enc = ?, token_expires_at = ?, disconnected_at = NULL WHERE org_id = ? AND id = ?",
            (crypto.encrypt(token), expires_at, _org(), account_id),
        )


def accounts_expiring(db_path: Path, before: int) -> list[dict]:
    """Contas da organização ativa cujo token vence antes de `before`, ou cuja validade é desconhecida.

    Renovar um token sem validade conhecida (conta vinda do .env ou colada) é como se descobre quando ele vence.
    """
    with connect(db_path) as db:
        rows = db.execute(
            "SELECT id, ig_user_id, username, token_expires_at FROM instagram_accounts "
            "WHERE org_id = ? AND disconnected_at IS NULL AND (token_expires_at IS NULL OR token_expires_at < ?)",
            (_org(), before),
        ).fetchall()
        return [dict(row) for row in rows]


def remove_account(db_path: Path, account_id: int) -> bool:
    """Desconecta: apaga o token e tira a conta de uso, mas mantém a linha.

    Eventos, agentes e posts apontam para o id da conta; mantê-lo é o que permite reconectar sem perder nada.
    """
    with connect(db_path) as db:
        return db.execute(
            "UPDATE instagram_accounts SET disconnected_at = ?, access_token_enc = '', token_expires_at = NULL "
            "WHERE org_id = ? AND id = ? AND disconnected_at IS NULL",
            (int(time.time()), _org(), account_id),
        ).rowcount > 0


def release_ig_id(db_path: Path, account_id: int) -> None:
    """Libera o id do Instagram de uma conta desconectada, para outra organização poder conectá-la do zero."""
    with connect(db_path) as db:
        db.execute(
            "UPDATE instagram_accounts SET ig_user_id = ig_user_id || '#desconectada-' || id "
            "WHERE id = ? AND disconnected_at IS NOT NULL",
            (account_id,),
        )


def set_account_username(db_path: Path, account_id: int, username: str) -> None:
    with connect(db_path) as db:
        db.execute("UPDATE instagram_accounts SET username = ? WHERE org_id = ? AND id = ?", (username, _org(), account_id))


# ── agentes ─────────────────────────────────────────────────────────────────

AGENT_FIELDS = (
    "name", "enabled", "mode", "channels", "model", "instructions", "skills",
    "disclosure", "max_per_user_hour", "max_per_day",
)


def _agent(row: Row | None) -> dict | None:
    if row is None:
        return None
    agent = dict(row)
    agent["enabled"] = bool(agent["enabled"])
    agent["channels"] = [c for c in agent["channels"].split(",") if c]
    agent["skills"] = json.loads(agent["skills"] or "[]")
    return agent


def _agent_values(data: dict) -> dict:
    values = {key: data[key] for key in AGENT_FIELDS if key in data}
    if "enabled" in values:
        values["enabled"] = int(bool(values["enabled"]))
    if "channels" in values:
        values["channels"] = ",".join(values["channels"])
    if "skills" in values:
        values["skills"] = json.dumps(values["skills"])
    return values


def list_agents(db_path: Path) -> list[dict]:
    with connect(db_path) as db:
        return [_agent(row) for row in db.execute("SELECT * FROM agents WHERE org_id = ? AND account_id = ? ORDER BY id", (_org(), _acct())).fetchall()]


def get_agent(db_path: Path, agent_id: int) -> dict | None:
    with connect(db_path) as db:
        return _agent(db.execute("SELECT * FROM agents WHERE org_id = ? AND account_id = ? AND id = ?", (_org(), _acct(), agent_id)).fetchone())


def create_agent(db_path: Path, data: dict) -> dict:
    values = _agent_values(data)
    now = int(time.time())
    columns = ["org_id", "account_id", *values, "created_at", "updated_at"]
    with connect(db_path) as db:
        row = db.execute(
            f"INSERT INTO agents ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))}) RETURNING id",
            (_org(), _require_account(), *values.values(), now, now),
        ).fetchone()
    return get_agent(db_path, row["id"])


def update_agent(db_path: Path, agent_id: int, data: dict) -> dict | None:
    values = _agent_values(data)
    if values:
        assignments = ", ".join(f"{column} = ?" for column in values)
        with connect(db_path) as db:
            db.execute(
                f"UPDATE agents SET {assignments}, updated_at = ? WHERE org_id = ? AND account_id = ? AND id = ?",
                (*values.values(), int(time.time()), _org(), _acct(), agent_id),
            )
    return get_agent(db_path, agent_id)


def delete_agent(db_path: Path, agent_id: int) -> bool:
    with connect(db_path) as db:
        return db.execute("DELETE FROM agents WHERE org_id = ? AND account_id = ? AND id = ?", (_org(), _acct(), agent_id)).rowcount > 0


# ── execuções dos agentes ───────────────────────────────────────────────────


def record_run(db_path: Path, run: dict) -> int:
    columns = [
        "agent_id", "agent_name", "event_id", "sender_id", "username", "kind", "message", "dry_run", "outcome",
        "reason", "intent", "reply_text", "steps", "trace_id", "trace_url", "model", "cost_usd", "duration_ms",
    ]
    values = [run.get(c) if c != "steps" else json.dumps(run.get("steps", []), ensure_ascii=False) for c in columns]
    values[columns.index("dry_run")] = int(bool(run.get("dry_run")))
    with connect(db_path) as db:
        row = db.execute(
            f"INSERT INTO agent_runs (org_id, account_id, {', '.join(columns)}, created_at) "
            f"VALUES (?, ?, {', '.join('?' * len(columns))}, ?) RETURNING id",
            (_org(), _acct(), *values, int(time.time())),
        ).fetchone()
        return row["id"]


def _run(row: Row) -> dict:
    run = dict(row)
    run["dry_run"] = bool(run["dry_run"])
    run["steps"] = json.loads(run["steps"] or "[]")
    return run


def list_runs(db_path: Path, limit: int = 50, agent_id: int | None = None) -> list[dict]:
    with connect(db_path) as db:
        if agent_id is not None:
            rows = db.execute(
                "SELECT * FROM agent_runs WHERE org_id = ? AND account_id = ? AND agent_id = ? ORDER BY id DESC LIMIT ?",
                (_org(), _acct(), agent_id, limit),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT * FROM agent_runs WHERE org_id = ? AND account_id = ? ORDER BY id DESC LIMIT ?", (_org(), _acct(), limit)
            ).fetchall()
        return [_run(row) for row in rows]


def get_run(db_path: Path, run_id: int) -> dict | None:
    with connect(db_path) as db:
        row = db.execute(
            "SELECT * FROM agent_runs WHERE org_id = ? AND account_id = ? AND id = ?", (_org(), _acct(), run_id)
        ).fetchone()
        return _run(row) if row else None


def count_replies(db_path: Path, agent_id: int, since: int, sender_id: str | None = None) -> int:
    """Respostas reais (não testes) que o agente enviou desde `since`, no total ou para uma pessoa."""
    sql = (
        "SELECT COUNT(*) AS total FROM agent_runs "
        "WHERE org_id = ? AND account_id = ? AND agent_id = ? AND outcome = 'replied' AND dry_run = 0 AND created_at >= ?"
    )
    params: tuple = (_org(), _acct(), agent_id, since)
    if sender_id is not None:
        sql, params = sql + " AND sender_id = ?", (*params, sender_id)
    with connect(db_path) as db:
        return db.execute(sql, params).fetchone()["total"]


def history_for(db_path: Path, sender_id: str, before_id: int, limit: int = 6) -> list[Row]:
    """Mensagens anteriores da mesma pessoa, com o que foi respondido, da mais antiga para a mais nova."""
    with connect(db_path) as db:
        rows = db.execute(
            "SELECT kind, text, reply_text, received_at FROM events WHERE org_id = ? AND account_id = ? AND sender_id = ? AND id < ? ORDER BY id DESC LIMIT ?",
            (_org(), _acct(), sender_id, before_id, limit),
        ).fetchall()
        return list(reversed(rows))


# ── fila dos agentes ────────────────────────────────────────────────────────


def claim_events(db_path: Path, max_age_seconds: int, limit: int = 5) -> list[Row]:
    """Reserva eventos pendentes ainda sem agente. Os antigos demais são marcados e nunca respondidos sozinhos."""
    cutoff = int(time.time()) - max_age_seconds
    claimed: list[Row] = []
    with connect(db_path) as db:
        db.execute(
            "UPDATE events SET agent_state = 'stale' WHERE org_id = ? AND account_id = ? AND status = 'pending' AND agent_state IS NULL AND received_at < ?",
            (_org(), _acct(), cutoff),
        )
        candidates = db.execute(
            "SELECT * FROM events WHERE org_id = ? AND account_id = ? AND status = 'pending' AND agent_state IS NULL ORDER BY id LIMIT ?",
            (_org(), _acct(), limit),
        ).fetchall()
        for row in candidates:
            taken = db.execute(
                "UPDATE events SET agent_state = 'processing' WHERE org_id = ? AND id = ? AND agent_state IS NULL",
                (_org(), row["id"]),
            ).rowcount
            if taken:
                claimed.append(row)
    return claimed


def finish_event(
    db_path: Path, event_id: int, state: str, *, draft: str | None = None, needs_human: bool = False, reason: str = ""
) -> None:
    with connect(db_path) as db:
        db.execute(
            "UPDATE events SET agent_state = ?, draft_text = ?, needs_human = ?, agent_reason = ? WHERE org_id = ? AND account_id = ? AND id = ?",
            (state, draft, int(needs_human), reason, _org(), _acct(), event_id),
        )


# ── ajustes ─────────────────────────────────────────────────────────────────


def get_setting(db_path: Path, key: str, default: str = "") -> str:
    """Ajuste da plataforma inteira (batimento do worker)."""
    with connect(db_path) as db:
        row = db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default


def set_setting(db_path: Path, key: str, value: str) -> None:
    with connect(db_path) as db:
        db.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


def get_org_setting(db_path: Path, key: str, default: str = "") -> str:
    """Ajuste da organização ativa (pausa dos agentes, preferências)."""
    with connect(db_path) as db:
        row = db.execute("SELECT value FROM org_settings WHERE org_id = ? AND key = ?", (_org(), key)).fetchone()
        return row["value"] if row else default


def set_org_setting(db_path: Path, key: str, value: str) -> None:
    with connect(db_path) as db:
        db.execute(
            "INSERT INTO org_settings (org_id, key, value) VALUES (?, ?, ?) "
            "ON CONFLICT (org_id, key) DO UPDATE SET value = excluded.value",
            (_org(), key, value),
        )


# ── segredos da organização ─────────────────────────────────────────────────


def set_secret(db_path: Path, key: str, value: str) -> None:
    with connect(db_path) as db:
        db.execute(
            "INSERT INTO org_secrets (org_id, key, value_enc, hint, updated_at) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT (org_id, key) DO UPDATE SET value_enc = excluded.value_enc, hint = excluded.hint, updated_at = excluded.updated_at",
            (_org(), key, crypto.encrypt(value), crypto.hint(value), int(time.time())),
        )


def get_secret(db_path: Path, key: str) -> str | None:
    with connect(db_path) as db:
        row = db.execute("SELECT value_enc FROM org_secrets WHERE org_id = ? AND key = ?", (_org(), key)).fetchone()
    return crypto.decrypt(row["value_enc"]) if row else None


def clear_secret(db_path: Path, key: str) -> bool:
    with connect(db_path) as db:
        return db.execute("DELETE FROM org_secrets WHERE org_id = ? AND key = ?", (_org(), key)).rowcount > 0


def secret_hints(db_path: Path) -> dict[str, dict]:
    """Quais segredos existem e o final de cada um. Nunca devolve o valor."""
    with connect(db_path) as db:
        rows = db.execute("SELECT key, hint, updated_at FROM org_secrets WHERE org_id = ?", (_org(),)).fetchall()
        return {row["key"]: {"hint": row["hint"], "updated_at": row["updated_at"]} for row in rows}


# ── auditoria ───────────────────────────────────────────────────────────────


def audit(db_path: Path, action: str, detail: str = "", user_id: int | None = None, user_email: str = "") -> None:
    with connect(db_path) as db:
        db.execute(
            "INSERT INTO audit_log (org_id, user_id, user_email, action, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (_org(), user_id, user_email, action, detail[:500], int(time.time())),
        )


def list_audit(db_path: Path, limit: int = 100) -> list[dict]:
    with connect(db_path) as db:
        rows = db.execute("SELECT * FROM audit_log WHERE org_id = ? ORDER BY id DESC LIMIT ?", (_org(), limit)).fetchall()
        return [dict(row) for row in rows]


def check_isolation(db_path: Path) -> list[str]:
    """Confere no banco real que uma organização não enxerga nem grava dados de outra. Devolve os problemas.

    Não altera nada: a tentativa de gravação roda numa transação que é sempre desfeita.
    """
    if not get_settings().database_url:
        return ["sem DATABASE_URL: o isolamento por linha só existe no PostgreSQL"]
    problems: list[str] = []
    outsider = 2_000_000_000  # id que nenhuma organização tem
    with tenancy.org_scope(outsider):
        with connect(db_path) as db:
            role = db.execute("SELECT current_user AS name").fetchone()["name"]
            flags = db.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user").fetchone()
            if flags["rolsuper"] or flags["rolbypassrls"]:
                problems.append(f"as conexões rodam como {role}, que ignora RLS")
            for table in ORG_TABLES:
                visible = db.execute(f"SELECT COUNT(*) AS total FROM {table}").fetchone()["total"]
                if visible:
                    problems.append(f"{table}: {visible} linha(s) de outras organizações visíveis sem filtro")
            first = db.execute("SELECT id FROM organizations ORDER BY id LIMIT 1").fetchone()
            try:
                with db._conn.transaction(force_rollback=True):
                    db.execute("INSERT INTO org_settings (org_id, key, value) VALUES (?, 'teste-de-isolamento', 'x')", (first["id"],))
                problems.append("org_settings: foi possível gravar em nome de outra organização")
            except Exception:
                pass  # recusado pela política, como deve ser
    return problems


# ── métricas diárias da conta ───────────────────────────────────────────────

DAILY_FIELDS = ("followers", "media_count", "reach", "views", "interactions", "engaged")


def upsert_daily(db_path: Path, day: str, **values: int | None) -> None:
    """Grava as métricas de um dia da conta ativa. Um valor None não apaga o que já se sabia."""
    unknown = set(values) - set(DAILY_FIELDS)
    if unknown:
        raise ValueError(f"métricas desconhecidas: {sorted(unknown)}")
    account_id = _require_account()
    row = [values.get(field) for field in DAILY_FIELDS]
    keep = ", ".join(f"{field} = COALESCE(excluded.{field}, account_daily.{field})" for field in DAILY_FIELDS)
    with connect(db_path) as db:
        db.execute(
            f"INSERT INTO account_daily (org_id, account_id, day, {', '.join(DAILY_FIELDS)}, updated_at) "
            f"VALUES (?, ?, ?, {', '.join('?' * len(DAILY_FIELDS))}, ?) "
            f"ON CONFLICT (account_id, day) DO UPDATE SET {keep}, updated_at = excluded.updated_at",
            (_org(), account_id, day, *row, int(time.time())),
        )


def list_daily(db_path: Path, since_day: str) -> list[Row]:
    with connect(db_path) as db:
        return db.execute(
            "SELECT * FROM account_daily WHERE org_id = ? AND account_id = ? AND day >= ? ORDER BY day",
            (_org(), _acct(), since_day),
        ).fetchall()


def first_daily(db_path: Path) -> str | None:
    """Primeiro dia em que o painel registrou os seguidores da conta ativa (o alcance tem histórico na Meta)."""
    with connect(db_path) as db:
        row = db.execute(
            "SELECT MIN(day) AS day FROM account_daily WHERE org_id = ? AND account_id = ? AND followers IS NOT NULL",
            (_org(), _acct()),
        ).fetchone()
        return row["day"] if row else None


def events_since(db_path: Path, since: int) -> list[Row]:
    """Eventos recebidos ou respondidos desde `since` (só os campos que as métricas usam)."""
    with connect(db_path) as db:
        return db.execute(
            "SELECT kind, received_at, replied_at FROM events "
            "WHERE org_id = ? AND account_id = ? AND (received_at >= ? OR replied_at >= ?)",
            (_org(), _acct(), since, since),
        ).fetchall()


def runs_since(db_path: Path, since: int) -> list[Row]:
    """Execuções reais (não testes) dos agentes desde `since`."""
    with connect(db_path) as db:
        return db.execute(
            "SELECT agent_id, agent_name, outcome, cost_usd, duration_ms, created_at FROM agent_runs "
            "WHERE org_id = ? AND account_id = ? AND dry_run = 0 AND created_at >= ?",
            (_org(), _acct(), since),
        ).fetchall()
