"""Gera as imagens de um carrossel (1080x1350, JPEG) a partir do conteúdo em post.json.

Renderiza HTML num Chromium headless. O texto vem da IA ou do painel e é sempre
escapado; as páginas não têm script.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from html import escape
from pathlib import Path
from typing import Annotated

from PIL import Image
from pydantic import BaseModel, Field

MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

Short = Annotated[str, Field(min_length=1, max_length=48)]


class Cover(BaseModel):
    title: str = Field(min_length=3, max_length=100)
    subtitle: str = Field(default="", max_length=90)
    teaser: str = Field(default="", max_length=90)


class Point(BaseModel):
    title: str = Field(min_length=2, max_length=60)
    text: str = Field(min_length=2, max_length=240)


class Closing(BaseModel):
    title: str = Field(min_length=2, max_length=50)
    items: list[Short] = Field(min_length=2, max_length=8)
    cta: str = Field(default="", max_length=70)


class PostContent(BaseModel):
    """Texto de um carrossel: capa, de 2 a 8 pontos e um slide de fechamento."""

    tag: str = Field(min_length=2, max_length=30)
    cover: Cover
    points: list[Point] = Field(min_length=2, max_length=8)
    closing: Closing


class SlideError(Exception):
    """Falha ao gerar as imagens, já com mensagem apresentável."""


CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { width: 1080px; height: 1350px; overflow: hidden; }
body {
  font-family: "Inter", -apple-system, "Helvetica Neue", "Liberation Sans", Arial, sans-serif;
  background: #0b1220; color: #f3f6fb;
  display: flex; flex-direction: column; padding: 84px 88px 76px;
  -webkit-font-smoothing: antialiased;
}
body::before {
  content: ""; position: absolute; inset: 0;
  background: radial-gradient(900px 700px at 100% 0%, rgba(61,220,151,.16), transparent 62%);
}
header, main, footer { position: relative; }
header, footer {
  display: flex; justify-content: space-between; align-items: center;
  font-size: 30px; font-weight: 500; color: #9fb0c8; letter-spacing: .01em;
}
header .tag { color: #3ddc97; font-weight: 600; text-transform: uppercase; letter-spacing: .12em; font-size: 26px; }
main { flex: 1; display: flex; flex-direction: column; justify-content: center; }
.num { font-size: 190px; font-weight: 800; line-height: 1; color: #3ddc97; margin-bottom: 28px; letter-spacing: -.04em; }
h1 { font-size: 92px; line-height: 1.07; font-weight: 800; letter-spacing: -.03em; text-wrap: balance; }
h1.long { font-size: 78px; }
h2 { font-size: 72px; line-height: 1.1; font-weight: 800; letter-spacing: -.025em; text-wrap: balance; }
p { font-size: 45px; line-height: 1.36; color: #c9d4e4; margin-top: 40px; text-wrap: pretty; }
p.lead { font-size: 48px; color: #f3f6fb; }
p.loop { color: #3ddc97; font-weight: 600; margin-top: 28px; }
ul { list-style: none; margin-top: 44px; }
li { font-size: 47px; line-height: 1.2; padding: 19px 0; border-bottom: 2px solid rgba(159,176,200,.2);
     display: flex; gap: 26px; align-items: baseline; }
ul.dense li { font-size: 41px; padding: 15px 0; }
li::before { content: "\\2713"; color: #3ddc97; font-weight: 800; }
.cta { margin-top: 48px; font-size: 42px; font-weight: 700; color: #3ddc97; }
footer .next { color: #f3f6fb; font-weight: 600; }
"""


def _page(index: int, total: int, tag: str, body: str, hint: str, handle: str) -> str:
    return (
        f'<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><style>{CSS}</style></head>'
        f'<body><header><span class="tag">{escape(tag)}</span><span>{index}/{total}</span></header>'
        f"<main>{body}</main>"
        f'<footer><span>{escape(handle)}</span><span class="next">{hint}</span></footer></body></html>'
    )


def pages(content: PostContent, handle: str = "") -> list[str]:
    total = len(content.points) + 2
    cover = content.cover
    body = f'<h1 class="{"long" if len(cover.title) > 70 else ""}">{escape(cover.title)}</h1>'
    if cover.subtitle:
        body += f'<p class="lead">{escape(cover.subtitle)}</p>'
    if cover.teaser:
        body += f'<p class="loop">{escape(cover.teaser)}</p>'
    result = [_page(1, total, content.tag, body, "arraste &rarr;", handle)]
    for number, point in enumerate(content.points, start=1):
        body = f'<div class="num">{number}</div><h2>{escape(point.title)}</h2><p>{escape(point.text)}</p>'
        result.append(_page(number + 1, total, content.tag, body, "arraste &rarr;", handle))
    closing = content.closing
    items = "".join(f"<li>{escape(item)}</li>" for item in closing.items)
    body = f'<h2>{escape(closing.title)}</h2><ul class="{"dense" if len(closing.items) > 6 else ""}">{items}</ul>'
    if closing.cta:
        body += f'<div class="cta">{escape(closing.cta)}</div>'
    result.append(_page(total, total, content.tag, body, "salve este post", handle))
    return result


def _browser() -> str:
    candidates = [os.environ.get("CHROME_BIN", ""), "chromium", "chromium-browser", "google-chrome", MAC_CHROME]
    for candidate in candidates:
        if not candidate:
            continue
        found = shutil.which(candidate) or (candidate if Path(candidate).is_file() else None)
        if found:
            return found
    raise SlideError("Não achei um Chromium para gerar as imagens (defina CHROME_BIN).")


def render(post_dir: Path, content: PostContent, handle: str = "") -> list[str]:
    """Gera slides/slide-NN.jpg (e o HTML ao lado). Só troca os slides antigos se tudo der certo."""
    browser = _browser()
    slides_dir = post_dir / "slides"
    with tempfile.TemporaryDirectory(prefix="slides-") as tmp:
        work = Path(tmp)
        names = []
        for index, html in enumerate(pages(content, handle), start=1):
            stem = f"slide-{index:02d}"
            html_path, png_path = work / f"{stem}.html", work / f"{stem}.png"
            html_path.write_text(html, encoding="utf-8")
            try:
                subprocess.run(
                    [browser, "--headless=new", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage",
                     "--hide-scrollbars", "--force-device-scale-factor=1", "--window-size=1080,1350",
                     f"--user-data-dir={work / 'profile'}", f"--screenshot={png_path}", html_path.as_uri()],
                    check=True, capture_output=True, timeout=120,
                )
            except (subprocess.SubprocessError, OSError) as exc:
                raise SlideError(f"O navegador falhou ao gerar o slide {index} ({type(exc).__name__}).") from None
            if not png_path.is_file():
                raise SlideError(f"O navegador não gerou a imagem do slide {index}.")
            with Image.open(png_path) as image:
                if image.size != (1080, 1350):
                    raise SlideError(f"O slide {index} saiu com {image.size[0]}x{image.size[1]}; esperado 1080x1350.")
                image.convert("RGB").save(work / f"{stem}.jpg", "JPEG", quality=92)
            names.append(stem)

        slides_dir.mkdir(parents=True, exist_ok=True)
        for old in slides_dir.glob("slide-*"):
            old.unlink()
        for stem in names:
            shutil.copyfile(work / f"{stem}.jpg", slides_dir / f"{stem}.jpg")
            shutil.copyfile(work / f"{stem}.html", slides_dir / f"{stem}.html")
    return [f"{stem}.jpg" for stem in names]
