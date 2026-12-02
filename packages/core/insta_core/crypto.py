"""Cifra de segredos guardados no banco (tokens do Instagram, chaves de IA).

A chave vem de INSTA_SECRET_KEY (Fernet). Em produção ela sai do cofre de segredos;
localmente fica no .env. Sem chave, gravar ou ler um segredo falha em vez de usar texto puro.
"""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

from .config import get_settings


class CryptoError(RuntimeError):
    pass


def _fernet() -> Fernet:
    key = get_settings().secret_key
    if not key:
        raise CryptoError("INSTA_SECRET_KEY não está definido; gere com: python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'")
    try:
        return Fernet(key.encode())
    except ValueError:
        raise CryptoError("INSTA_SECRET_KEY inválido: precisa ser uma chave Fernet de 32 bytes em base64") from None


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        raise CryptoError("não consegui decifrar o segredo: a INSTA_SECRET_KEY mudou?") from None


def hint(value: str) -> str:
    """Final do segredo, para o usuário reconhecer qual chave está salva sem revelá-la."""
    return f"…{value[-4:]}" if len(value) >= 12 else "…"
