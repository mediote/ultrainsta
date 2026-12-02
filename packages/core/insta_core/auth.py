"""Login local: usuários, senhas, sessões e participação em organizações.

Senhas com scrypt e sal por usuário; a sessão é um token aleatório entregue em cookie
httpOnly, e o banco guarda só o hash dele. Quando entrar um provedor externo (OIDC),
só a parte de senha deste módulo muda: sessões, organizações e papéis continuam iguais.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from pathlib import Path

from .config import get_settings
from .store import connect

ROLES = ("viewer", "editor", "admin", "owner")  # do menor para o maior
SESSION_SECONDS = 14 * 24 * 3600
THROTTLE_WINDOW = 15 * 60
THROTTLE_FAILURES = 5
SCRYPT = {"n": 2**15, "r": 8, "p": 1, "maxmem": 128 * 1024 * 1024, "dklen": 32}


class AuthError(Exception):
    """Falha de login ou de gestão de membros, com mensagem apresentável e status HTTP."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def role_at_least(role: str, minimum: str) -> bool:
    return ROLES.index(role) >= ROLES.index(minimum)


def _db() -> Path:
    return get_settings().db_path


def normalize_email(email: str) -> str:
    return email.strip().lower()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **SCRYPT)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_b64, digest_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest_b64)
        actual = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt_b64), **SCRYPT)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


# Verificada quando o e-mail não existe, para o tempo de resposta não revelar quais e-mails têm conta.
_DUMMY_HASH = hash_password("senha-que-ninguem-usa")


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _public_user(row) -> dict:
    return {"id": row["id"], "email": row["email"], "name": row["name"], "is_platform_admin": bool(row["is_platform_admin"])}


def _create_user(db, email: str, name: str, password: str, platform_admin: bool = False) -> int:
    if db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
        raise AuthError("já existe uma conta com este e-mail", 409)
    row = db.execute(
        "INSERT INTO users (email, name, password_hash, is_platform_admin, created_at) VALUES (?, ?, ?, ?, ?) RETURNING id",
        (email, name.strip(), hash_password(password), int(platform_admin), int(time.time())),
    ).fetchone()
    return row["id"]


def _new_session(db, user_id: int, org_id: int) -> str:
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    db.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
    db.execute(
        "INSERT INTO sessions (token_hash, user_id, org_id, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
        (_token_hash(token), user_id, org_id, now, now + SESSION_SECONDS),
    )
    return token


def signup(email: str, name: str, password: str, organization: str) -> str:
    """Cria a conta e a organização dela, e devolve o token da sessão.

    A primeira pessoa a se cadastrar assume a organização inicial (a que herdou os dados
    de quando o sistema tinha um dono só) e vira administradora da plataforma.
    """
    if not get_settings().signup_open:
        raise AuthError("o cadastro está fechado; peça um convite a quem administra a organização", 403)
    email = normalize_email(email)
    with connect(_db()) as db:
        if db.postgres:
            db.execute("SELECT pg_advisory_xact_lock(727275)")  # dois "primeiros cadastros" não passam juntos
        first_user = db.execute("SELECT 1 FROM users LIMIT 1").fetchone() is None
        user_id = _create_user(db, email, name, password, platform_admin=first_user)
        if first_user:
            org_id = db.execute("SELECT id FROM organizations ORDER BY id LIMIT 1").fetchone()["id"]
            if organization.strip():
                db.execute("UPDATE organizations SET name = ? WHERE id = ?", (organization.strip(), org_id))
        else:
            org_id = db.execute(
                "INSERT INTO organizations (name, created_at) VALUES (?, ?) RETURNING id",
                (organization.strip() or name.strip(), int(time.time())),
            ).fetchone()["id"]
        db.execute("INSERT INTO memberships (org_id, user_id, role) VALUES (?, ?, 'owner')", (org_id, user_id))
        return _new_session(db, user_id, org_id)


def login(email: str, password: str) -> str:
    """Devolve o token da sessão, ou "" se e-mail ou senha não conferem."""
    email = normalize_email(email)
    now = int(time.time())
    # 1) A tentativa é gravada ANTES de conferir a senha: pedidos em paralelo não escapam do limite.
    with connect(_db()) as db:
        db.execute("DELETE FROM login_attempts WHERE created_at < ?", (now - THROTTLE_WINDOW,))
        failures = db.execute("SELECT COUNT(*) AS total FROM login_attempts WHERE email = ?", (email,)).fetchone()["total"]
        if failures >= THROTTLE_FAILURES:
            raise AuthError("muitas tentativas; espere 15 minutos e tente de novo", 429)
        db.execute("INSERT INTO login_attempts (email, created_at) VALUES (?, ?)", (email, now))
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    # 2) Conferência fora da transação (scrypt é lento de propósito).
    if not (verify_password(password, user["password_hash"] if user else _DUMMY_HASH) and user is not None):
        return ""
    # 3) Senha certa: zera o contador e abre a sessão.
    with connect(_db()) as db:
        membership = db.execute("SELECT org_id FROM memberships WHERE user_id = ? ORDER BY org_id LIMIT 1", (user["id"],)).fetchone()
        if membership is None:
            raise AuthError("esta conta não participa de nenhuma organização", 403)
        db.execute("DELETE FROM login_attempts WHERE email = ?", (email,))
        return _new_session(db, user["id"], membership["org_id"])


def change_password(user_id: int, current: str, new: str) -> None:
    with connect(_db()) as db:
        user = db.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None or not verify_password(current, user["password_hash"]):
        raise AuthError("a senha atual não confere", 403)
    with connect(_db()) as db:
        db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new), user_id))


def resolve_session(token: str | None) -> dict | None:
    """Quem é o dono do cookie: usuário, organização, papel, contas e conta ativa. None se a sessão não vale."""
    if not token:
        return None
    with connect(_db()) as db:
        row = db.execute(
            """SELECT u.id, u.email, u.name, u.is_platform_admin, s.org_id, s.account_id, m.role, o.name AS org_name
               FROM sessions s
               JOIN users u ON u.id = s.user_id
               JOIN memberships m ON m.user_id = s.user_id AND m.org_id = s.org_id
               JOIN organizations o ON o.id = s.org_id
               WHERE s.token_hash = ? AND s.expires_at > ?""",
            (_token_hash(token), int(time.time())),
        ).fetchone()
        if row is None:
            return None
        accounts = [
            dict(account)
            for account in db.execute(
                "SELECT id, ig_user_id, username FROM instagram_accounts WHERE org_id = ? AND disconnected_at IS NULL ORDER BY id",
                (row["org_id"],),
            ).fetchall()
        ]
    # A conta escolhida vale enquanto existir; senão, a primeira da organização.
    active = next((a for a in accounts if a["id"] == row["account_id"]), accounts[0] if accounts else None)
    return {
        "user": _public_user(row),
        "organization": {"id": row["org_id"], "name": row["org_name"]},
        "role": row["role"],
        "accounts": accounts,
        "account": active,
    }


def select_account(token: str, org_id: int, account_id: int) -> None:
    """Troca a conta ativa da sessão. Só aceita conta da própria organização."""
    with connect(_db()) as db:
        owned = db.execute(
            "SELECT 1 FROM instagram_accounts WHERE org_id = ? AND id = ? AND disconnected_at IS NULL", (org_id, account_id)
        ).fetchone()
        if owned is None:
            raise AuthError("conta não encontrada", 404)
        db.execute("UPDATE sessions SET account_id = ? WHERE token_hash = ?", (account_id, _token_hash(token)))


def set_oauth_nonce(token: str, nonce: str) -> None:
    """Guarda na sessão o nonce do pedido de conexão em andamento (um por vez)."""
    with connect(_db()) as db:
        db.execute("UPDATE sessions SET oauth_nonce = ? WHERE token_hash = ?", (nonce, _token_hash(token)))


def consume_oauth_nonce(token: str, nonce: str) -> bool:
    """True uma única vez para o nonce guardado: o mesmo `state` não conclui duas conexões."""
    with connect(_db()) as db:
        return db.execute(
            "UPDATE sessions SET oauth_nonce = NULL WHERE token_hash = ? AND oauth_nonce = ?", (_token_hash(token), nonce)
        ).rowcount > 0


def logout(token: str | None) -> None:
    if token:
        with connect(_db()) as db:
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


# ── membros da organização ──────────────────────────────────────────────────


def list_members(org_id: int) -> list[dict]:
    with connect(_db()) as db:
        rows = db.execute(
            "SELECT u.id, u.email, u.name, m.role FROM memberships m JOIN users u ON u.id = m.user_id WHERE m.org_id = ? ORDER BY u.id",
            (org_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def _owner_count(db, org_id: int) -> int:
    return db.execute("SELECT COUNT(*) AS total FROM memberships WHERE org_id = ? AND role = 'owner'", (org_id,)).fetchone()["total"]


def add_member(org_id: int, email: str, name: str, role: str, password: str, granted_by_role: str) -> dict:
    """Inclui alguém na organização (criando a conta com senha provisória) ou muda o papel de um membro.

    Quem já tem conta em outra organização não pode ser anexado daqui: isso mudaria, sem o
    consentimento da pessoa, a organização em que ela entra. Convites com aceite vêm depois.
    """
    if role not in ROLES:
        raise AuthError("papel desconhecido", 422)
    if role == "owner" and granted_by_role != "owner":
        raise AuthError("só quem é dono pode tornar outra pessoa dona", 403)
    email = normalize_email(email)
    with connect(_db()) as db:
        user = db.execute("SELECT id, name FROM users WHERE email = ?", (email,)).fetchone()
        if user is None:
            user_id = _create_user(db, email, name, password)
            db.execute("INSERT INTO memberships (org_id, user_id, role) VALUES (?, ?, ?)", (org_id, user_id, role))
            return {"id": user_id, "email": email, "name": name.strip(), "role": role}
        membership = db.execute("SELECT role FROM memberships WHERE org_id = ? AND user_id = ?", (org_id, user["id"])).fetchone()
        if membership is None:
            raise AuthError("não foi possível incluir este e-mail; se a pessoa já usa a plataforma, ela precisa de um convite", 409)
        if membership["role"] == "owner" and role != "owner":
            if granted_by_role != "owner":
                raise AuthError("só quem é dono pode mudar o papel de outro dono", 403)
            if _owner_count(db, org_id) <= 1:
                raise AuthError("a organização precisa de pelo menos uma pessoa dona", 409)
        db.execute("UPDATE memberships SET role = ? WHERE org_id = ? AND user_id = ?", (role, org_id, user["id"]))
        return {"id": user["id"], "email": email, "name": user["name"], "role": role}


def remove_member(org_id: int, user_id: int, removed_by_role: str) -> None:
    with connect(_db()) as db:
        member = db.execute("SELECT role FROM memberships WHERE org_id = ? AND user_id = ?", (org_id, user_id)).fetchone()
        if member is None:
            raise AuthError("esta pessoa não participa da organização", 404)
        if member["role"] == "owner":
            if removed_by_role != "owner":
                raise AuthError("só quem é dono pode remover outro dono", 403)
            if _owner_count(db, org_id) <= 1:
                raise AuthError("a organização precisa de pelo menos uma pessoa dona", 409)
        db.execute("DELETE FROM memberships WHERE org_id = ? AND user_id = ?", (org_id, user_id))
        db.execute("DELETE FROM sessions WHERE org_id = ? AND user_id = ?", (org_id, user_id))
