"""Configuração lida do .env do projeto (ou, se ele não existir, de
~/.claude/channels/instagram/.env).

Os valores nunca são impressos nem logados. O arquivo é relido quando muda,
então preencher o token ou a chave secreta não exige reiniciar o receptor.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path



def _project_root() -> Path:
    """Onde ficam .env, posts/ e data/: INSTA_ROOT, ou a pasta acima que tem o docker-compose.yml."""
    configured = os.environ.get("INSTA_ROOT")
    if configured:
        return Path(configured).expanduser().resolve()
    for folder in (Path.cwd(), *Path.cwd().parents, *Path(__file__).resolve().parents):
        if (folder / "docker-compose.yml").is_file():
            return folder
    return Path.cwd()


PROJECT_ROOT = _project_root()
PROJECT_ENV_FILE = PROJECT_ROOT / ".env"
FALLBACK_ENV_FILE = "~/.claude/channels/instagram/.env"
DEFAULT_API_BASE = "https://graph.instagram.com/v24.0"
DEFAULT_PUBLIC_BASE = "https://capriciously-lawless-shae.ngrok-free.dev"
POSTS_DIR = PROJECT_ROOT / "posts"


@dataclass(frozen=True)
class Settings:
    access_token: str
    app_secret: str
    # Opcional: chave secreta do app Meta "pai". A doc da Meta só diz "App Secret"
    # sem dizer qual dos dois assina os webhooks, então aceitamos qualquer um.
    meta_app_secret: str
    account_id: str
    verify_token: str
    port: int
    timezone: str
    api_base: str
    data_dir: Path
    company_name: str
    contact_email: str
    public_base: str
    ai_model: str
    admin_port: int
    receiver_url: str
    admin_hosts: list[str]
    database_url: str
    secret_key: str
    instagram_app_id: str
    panel_url: str
    cookie_secure: bool
    signup_open: bool
    langfuse_public_key: str
    langfuse_secret_key: str
    langfuse_base_url: str
    langfuse_public_url: str

    @property
    def signing_secrets(self) -> dict[str, str]:
        candidates = {
            "INSTAGRAM_APP_SECRET": self.app_secret,
            "META_APP_SECRET": self.meta_app_secret,
        }
        return {name: value for name, value in candidates.items() if value}

    @property
    def db_path(self) -> Path:
        return self.data_dir / "events.db"


def env_file() -> Path:
    override = os.environ.get("INSTAGRAM_ENV_FILE")
    if override:
        return Path(override).expanduser()
    if PROJECT_ENV_FILE.is_file():
        return PROJECT_ENV_FILE
    return Path(FALLBACK_ENV_FILE).expanduser()


def _parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return values
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip("'\"")
    return values


_cache: tuple[tuple[str, float], Settings] | None = None


def get_settings() -> Settings:
    global _cache
    path = env_file()
    try:
        mtime = path.stat().st_mtime
    except FileNotFoundError:
        mtime = 0.0
    stamp = (str(path), mtime)
    if _cache and _cache[0] == stamp:
        return _cache[1]

    file_values = _parse_env_file(path)

    def get(name: str, default: str = "") -> str:
        # Variável de ambiente do processo tem precedência sobre o arquivo.
        return os.environ.get(name) or file_values.get(name) or default

    settings = Settings(
        access_token=get("INSTAGRAM_ACCESS_TOKEN"),
        app_secret=get("INSTAGRAM_APP_SECRET"),
        meta_app_secret=get("META_APP_SECRET"),
        account_id=get("INSTAGRAM_BUSINESS_ACCOUNT_ID"),
        verify_token=get("INSTAGRAM_VERIFY_TOKEN"),
        port=int(get("INSTAGRAM_PORT", "3790")),
        timezone=get("INSTAGRAM_TIMEZONE", "UTC"),
        api_base=get("INSTAGRAM_API_BASE", DEFAULT_API_BASE).rstrip("/"),
        data_dir=Path(get("INSTAGRAM_DATA_DIR", str(PROJECT_ROOT / "data"))).expanduser(),
        company_name=get("COMPANY_NAME"),
        contact_email=get("PRIVACY_CONTACT_EMAIL"),
        public_base=get("INSTAGRAM_PUBLIC_BASE", DEFAULT_PUBLIC_BASE).rstrip("/"),
        ai_model=get("INSTA_AI_MODEL", "claude-sonnet-5-5"),
        admin_port=int(get("INSTA_ADMIN_PORT", "3791")),
        receiver_url=get("INSTA_RECEIVER_URL", f"http://127.0.0.1:{get('INSTAGRAM_PORT', '3790')}").rstrip("/"),
        database_url=get("DATABASE_URL"),
        secret_key=get("INSTA_SECRET_KEY"),
        instagram_app_id=get("INSTAGRAM_APP_ID"),
        panel_url=get("INSTA_PANEL_URL", "http://127.0.0.1:3000").rstrip("/"),
        cookie_secure=get("INSTA_COOKIE_SECURE", "0") == "1",
        signup_open=get("INSTA_SIGNUP_OPEN", "1") == "1",
        langfuse_public_key=get("LANGFUSE_PUBLIC_KEY"),
        langfuse_secret_key=get("LANGFUSE_SECRET_KEY"),
        langfuse_base_url=get("LANGFUSE_BASE_URL", get("LANGFUSE_HOST")).rstrip("/"),
        # URL que o SEU navegador abre; difere da interna quando o painel roda em contêiner.
        langfuse_public_url=get("LANGFUSE_PUBLIC_URL", get("LANGFUSE_BASE_URL", get("LANGFUSE_HOST"))).rstrip("/"),
        admin_hosts=[h.strip() for h in get("INSTA_ADMIN_HOSTS", "127.0.0.1,localhost").split(",") if h.strip()],
    )
    _cache = (stamp, settings)
    return settings
