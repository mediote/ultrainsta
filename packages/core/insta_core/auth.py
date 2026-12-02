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
    email = normalize_email(email)
    now = int(time.time())
    with connect(_db()) as db:
        db.execute("DELETE FROM login_attempts WHERE created_at < ?", (now - THROTTLE_WINDOW,))
        failures = db.execute("SELECT COUNT(*) AS total FROM login_attempts WHERE email = ?", (email,)).fetchone()["total"]
        if failures >= THROTTLE_FAILURES:
            raise AuthError("muitas tentativas; espere 15 minutos e tente de novo", 429)
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        valid = verify_password(password, user["password_hash"] if user else _DUMMY_HASH) and user is not None
        if not valid:
            db.execute("INSERT INTO login_attempts (email, created_at) VALUES (?, ?)", (email, now))
            return ""  # o chamador responde 401; a tentativa precisa ficar gravada (sem exceção, senão o commit some)
        membership = db.execute("SELECT org_id FROM memberships WHERE user_id = ? ORDER BY org_id LIMIT 1", (user["id"],)).fetchone()
        if membership is None:
            raise AuthError("esta conta não participa de nenhuma organização", 403)
        db.execute("DELETE FROM login_attempts WHERE email = ?", (email,))
        return _new_session(db, user["id"], membership["org_id"])


def resolve_session(token: str | None) -> dict | None:
    """Quem é o dono do cookie: usuário, organização ativa e papel. None se a sessão não vale."""
    if not token:
        return None
    with connect(_db()) as db:
        row = db.execute(
            """SELECT u.id, u.email, u.name, u.is_platform_admin, s.org_id, m.role, o.name AS org_name
               FROM sessions s
               JOIN users u ON u.id = s.user_id
               JOIN memberships m ON m.user_id = s.user_id AND m.org_id = s.org_id
               JOIN organizations o ON o.id = s.org_id
               WHERE s.token_hash = ? AND s.expires_at > ?""",
            (_token_hash(token), int(time.time())),
        ).fetchone()
    if row is None:
        return None
    return {"user": _public_user(row), "organization": {"id": row["org_id"], "name": row["org_name"]}, "role": row["role"]}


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


def add_member(org_id: int, email: str, name: str, role: str, password: str, granted_by_role: str) -> dict:
    """Inclui alguém na organização, criando a conta com senha provisória se ainda não existir."""
    if role not in ROLES:
        raise AuthError("papel desconhecido", 422)
    if role == "owner" and granted_by_role != "owner":
        raise AuthError("só quem é dono pode tornar outra pessoa dona", 403)
    email = normalize_email(email)
    with connect(_db()) as db:
        user = db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        user_id = user["id"] if user else _create_user(db, email, name, password)
        if db.execute("SELECT 1 FROM memberships WHERE org_id = ? AND user_id = ?", (org_id, user_id)).fetchone():
            db.execute("UPDATE memberships SET role = ? WHERE org_id = ? AND user_id = ?", (role, org_id, user_id))
        else:
            db.execute("INSERT INTO memberships (org_id, user_id, role) VALUES (?, ?, ?)", (org_id, user_id, role))
    return {"id": user_id, "email": email, "name": name.strip(), "role": role}


def remove_member(org_id: int, user_id: int, removed_by_role: str) -> None:
    with connect(_db()) as db:
        member = db.execute("SELECT role FROM memberships WHERE org_id = ? AND user_id = ?", (org_id, user_id)).fetchone()
        if member is None:
            raise AuthError("esta pessoa não participa da organização", 404)
        if member["role"] == "owner":
            if removed_by_role != "owner":
                raise AuthError("só quem é dono pode remover outro dono", 403)
            owners = db.execute("SELECT COUNT(*) AS total FROM memberships WHERE org_id = ? AND role = 'owner'", (org_id,)).fetchone()["total"]
            if owners <= 1:
                raise AuthError("a organização precisa de pelo menos uma pessoa dona", 409)
        db.execute("DELETE FROM memberships WHERE org_id = ? AND user_id = ?", (org_id, user_id))
        db.execute("DELETE FROM sessions WHERE org_id = ? AND user_id = ?", (org_id, user_id))
