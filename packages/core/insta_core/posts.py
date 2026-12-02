"""Posts locais em posts/<nome>/: slides/*.jpg, caption.txt e published.json."""

from __future__ import annotations

import json
import re
import shutil
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import config, tenancy

def _root() -> Path:
    """Pasta de posts da conta ativa: posts/<organização>/<conta>/."""
    account_id = tenancy.current_account()
    if account_id is None:
        raise PostError("conecte uma conta do Instagram antes de criar posts")
    return config.POSTS_DIR / str(tenancy.current_org()) / str(account_id)


SAFE_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
SAFE_IMAGE = re.compile(r"^[a-z0-9][a-z0-9-]*\.jpg$")
MAX_CAPTION = 2200


class PostError(Exception):
    pass


@dataclass(frozen=True)
class Post:
    name: str
    slides: list[str]
    caption: str
    published: dict | None
    content: dict | None = None
    fact_check: tuple[str, ...] = ()

    @property
    def path(self) -> Path:
        return _root() / self.name


def post_dir(name: str) -> Path:
    if not SAFE_NAME.match(name):
        raise PostError("nome de post inválido")
    path = _root() / name
    if not path.is_dir():
        raise PostError(f"post {name} não existe")
    return path


def slide_path(name: str, filename: str) -> Path:
    if not SAFE_IMAGE.match(filename):
        raise PostError("nome de imagem inválido")
    path = post_dir(name) / "slides" / filename
    if not path.is_file():
        raise PostError("imagem não existe")
    return path


def get_post(name: str) -> Post:
    path = post_dir(name)
    caption_path = path / "caption.txt"
    published_path = path / "published.json"
    published = None
    if published_path.is_file():
        try:
            published = json.loads(published_path.read_text(encoding="utf-8"))
        except ValueError:
            published = {"media_id": "", "permalink": "", "published_at": ""}
    content, fact_check = None, ()
    content_path = path / "post.json"
    if content_path.is_file():
        try:
            data = json.loads(content_path.read_text(encoding="utf-8"))
            content, fact_check = data.get("content"), tuple(data.get("fact_check") or ())
        except ValueError:
            pass
    return Post(
        content=content,
        fact_check=fact_check,
        name=name,
        slides=sorted(p.name for p in (path / "slides").glob("*.jpg")),
        caption=caption_path.read_text(encoding="utf-8").strip() if caption_path.is_file() else "",
        published=published,
    )


def list_posts() -> list[Post]:
    if tenancy.current_account() is None or not _root().is_dir():
        return []
    names = sorted((p.name for p in _root().iterdir() if p.is_dir() and SAFE_NAME.match(p.name)), reverse=True)
    return [get_post(name) for name in names]


def save_caption(name: str, text: str) -> Post:
    path = post_dir(name)
    text = text.strip()
    if len(text) > MAX_CAPTION:
        raise PostError(f"legenda com {len(text)} caracteres; o limite é {MAX_CAPTION}")
    if get_post(name).published:
        raise PostError("post já publicado; a legenda local não muda o que está no Instagram")
    (path / "caption.txt").write_text(text + "\n", encoding="utf-8")
    return get_post(name)


def mark_published(name: str, media_id: str, permalink: str) -> Post:
    data = {
        "media_id": media_id,
        "permalink": permalink,
        "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (post_dir(name) / "published.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return get_post(name)


def new_name(topic: str, today: str) -> str:
    """Nome de pasta para um post novo: <data>-<tema-em-slug>, sem repetir um existente."""
    ascii_topic = unicodedata.normalize("NFKD", topic).encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_topic).strip("-")[:48].strip("-") or "post"
    base = f"{today}-{slug}"
    name, suffix = base, 2
    while (_root() / name).exists():
        name, suffix = f"{base}-{suffix}", suffix + 1
    return name


def write_content(name: str, content: dict, fact_check: list[str] | None = None, *, create: bool = False) -> Path:
    """Grava post.json. Com create=True, cria a pasta do post."""
    if not SAFE_NAME.match(name):
        raise PostError("nome de post inválido")
    path = _root() / name
    if create:
        path.mkdir(parents=True, exist_ok=False)
    elif not path.is_dir():
        raise PostError(f"post {name} não existe")
    if (path / "published.json").is_file():
        raise PostError("post já publicado; os slides não podem mais mudar")
    if fact_check is None:
        fact_check = list(get_post(name).fact_check)
    data = {"content": content, "fact_check": fact_check}
    (path / "post.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def delete_draft(name: str) -> None:
    """Apaga a pasta de um rascunho. Posts publicados ficam como registro."""
    path = post_dir(name)
    if (path / "published.json").is_file():
        raise PostError("post já publicado; a pasta fica como registro")
    shutil.rmtree(path)
