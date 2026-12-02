"""Gera os slides do carrossel (1080x1350, JPEG) a partir do texto abaixo.

    python3 posts/2026-12-02-agente-azure-governavel/build.py

Renderiza HTML com o Chrome em modo headless e converte para JPEG com o sips.
"""

from __future__ import annotations

import subprocess
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "slides"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
HANDLE = "@ultra_intelligence"

CONTROLS = [
    (
        "Identidade própria, privilégio mínimo",
        "Cada agente com sua identidade no Microsoft Entra, sem chave compartilhada. "
        "RBAC só nos recursos que ele usa.",
    ),
    (
        "O usuário acessa como ele mesmo",
        "Com o fluxo On-Behalf-Of, o agente consulta os dados com a identidade de quem perguntou. "
        "Cada pessoa vê só o que já podia ver.",
    ),
    (
        "Seus dados nos seus recursos",
        "No setup standard, as conversas ficam no seu Cosmos DB, os arquivos no seu Storage "
        "e os vetores no seu AI Search.",
    ),
    (
        "Rede privada",
        "VNet com subnet delegada e private endpoints, que não são criados sozinhos. "
        "Crie o projeto por IaC: o criado pelo portal não herda os controles de rede.",
    ),
    (
        "AI Gateway na frente de tudo",
        "Modelos e ferramentas MCP passam pelo API Management: limite de tokens, cotas e rate limit, "
        "sem mexer no código do agente. Feche o endpoint direto, senão as políticas são puladas.",
    ),
    (
        "Filtros de conteúdo",
        "Filtros integrados contra prompt injection, inclusive a indireta (que chega por documentos "
        "e ferramentas), e contra saídas inseguras.",
    ),
    (
        "Observabilidade",
        "Tracing de ponta a ponta, métricas e avaliações no Application Insights. "
        "Cada chamada de modelo e de ferramenta fica registrada.",
    ),
]

CHECKLIST = [
    "Identidade própria do agente",
    "Usuário acessa como ele mesmo (OBO)",
    "Dados nos seus recursos",
    "Rede privada",
    "AI Gateway",
    "Filtros de conteúdo",
    "Tracing e avaliações",
]

TOTAL = len(CONTROLS) + 2

CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { width: 1080px; height: 1350px; overflow: hidden; }
body {
  font-family: "Inter", -apple-system, "Helvetica Neue", Arial, sans-serif;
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
h2 { font-size: 72px; line-height: 1.1; font-weight: 800; letter-spacing: -.025em; text-wrap: balance; }
p { font-size: 45px; line-height: 1.36; color: #c9d4e4; margin-top: 40px; text-wrap: pretty; }
p.lead { font-size: 48px; color: #f3f6fb; }
p.loop { color: #3ddc97; font-weight: 600; margin-top: 28px; }
ul { list-style: none; margin-top: 44px; }
li { font-size: 47px; line-height: 1.2; padding: 19px 0; border-bottom: 2px solid rgba(159,176,200,.2);
     display: flex; gap: 26px; align-items: baseline; }
li::before { content: "✓"; color: #3ddc97; font-weight: 800; }
.cta { margin-top: 48px; font-size: 42px; font-weight: 700; color: #3ddc97; }
footer .next { color: #f3f6fb; font-weight: 600; }
"""


def page(index: int, body: str, hint: str) -> str:
    return f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><style>{CSS}</style></head>
<body><header><span class="tag">Agentes de IA na Azure</span><span>{index}/{TOTAL}</span></header>
<main>{body}</main>
<footer><span>{HANDLE}</span><span class="next">{hint}</span></footer></body></html>"""


def slides() -> list[str]:
    pages = [
        page(
            1,
            "<h1>Seu agente de IA na Azure funciona. Ele passaria numa auditoria?</h1>"
            f'<p class="lead">{len(CONTROLS)} controles para configurar antes da produção.</p>'
            '<p class="loop">O último é o que te salva no dia do incidente.</p>',
            "arraste →",
        )
    ]
    for number, (title, text) in enumerate(CONTROLS, start=1):
        pages.append(
            page(
                number + 1,
                f'<div class="num">{number}</div><h2>{escape(title)}</h2><p>{escape(text)}</p>',
                "arraste →",
            )
        )
    items = "".join(f"<li>{escape(item)}</li>" for item in CHECKLIST)
    pages.append(
        page(
            TOTAL,
            f'<h2>Checklist do agente governável</h2><ul>{items}</ul>'
            '<div class="cta">Salve para a próxima revisão de arquitetura.</div>',
            "salve este post",
        )
    )
    return pages


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for index, html in enumerate(slides(), start=1):
        stem = OUT / f"slide-{index:02d}"
        html_path, png_path, jpg_path = stem.with_suffix(".html"), stem.with_suffix(".png"), stem.with_suffix(".jpg")
        html_path.write_text(html, encoding="utf-8")
        subprocess.run(
            [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
             "--window-size=1080,1350", f"--screenshot={png_path}", html_path.as_uri()],
            check=True, capture_output=True, timeout=120,
        )
        subprocess.run(
            ["sips", "-s", "format", "jpeg", "-s", "formatOptions", "92", str(png_path), "--out", str(jpg_path)],
            check=True, capture_output=True,
        )
        png_path.unlink()
        print(jpg_path.name)


if __name__ == "__main__":
    main()
