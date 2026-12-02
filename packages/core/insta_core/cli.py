"""CLI: fila de eventos, assinatura dos campos na Meta e teste do receptor.

    uv run insta status           configuração (sem valores) e contagem da fila
    uv run insta pending          eventos aguardando resposta
    uv run insta all              últimos eventos, qualquer status
    uv run insta show <id>        evento completo, com o payload bruto
    uv run insta done <id>        marca como tratado
    uv run insta forget <usuário> apaga todos os eventos de um usuário (pedido de exclusão)
    uv run insta migrate-sqlite [arquivo]  copia a fila de um SQLite antigo para o banco atual
    uv run insta check-isolation  confere no PostgreSQL que uma organização não vê dados de outra
    uv run insta subscribe        assina comments,messages para a conta
    uv run insta subscriptions    confere a assinatura ativa
    uv run insta smoke [--base URL]   GET de verificação + POST assinado de exemplo
    uv run insta publish-carousel <pasta do post> [--dry-run]   publica slides/*.jpg + caption.txt

`publish-carousel` publica de verdade: só rode com texto e imagens aprovados.
O CLI não responde comentários nem envia DMs.
"""

from __future__ import annotations

import argparse
import os
import hashlib
import hmac
import json
import sys
import time
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from . import graph, posts, store, tenancy
from .config import env_file, get_settings

DEFAULT_FIELDS = "comments,messages"


def _when(ts: int, tz: str) -> str:
    if not ts:
        return "-"
    return datetime.fromtimestamp(ts, ZoneInfo(tz)).strftime("%Y-%m-%d %H:%M:%S")


def _print_rows(rows, tz: str) -> None:
    if not rows:
        print("(nenhum evento)")
        return
    for row in rows:
        who = f"@{row['username']}" if row["username"] else f"id {row['sender_id']}"
        print(f"#{row['id']} [{row['status']}] {row['kind']} {_when(row['received_at'], tz)} {who}")
        print(f"    {row['text']}")
        ids = [row["event_key"]]
        if row["media_id"]:
            ids.append(f"media:{row['media_id']}")
        if row["parent_id"]:
            ids.append(f"resposta a:{row['parent_id']}")
        print(f"    {'  '.join(ids)}")


def cmd_status(_args) -> int:
    s = get_settings()
    print(f"arquivo de credenciais: {env_file()}")
    for name, value in [
        ("INSTAGRAM_APP_SECRET", s.app_secret),
        ("META_APP_SECRET (opcional)", s.meta_app_secret),
        ("INSTAGRAM_VERIFY_TOKEN", s.verify_token),
        ("COMPANY_NAME (páginas legais)", s.company_name),
        ("PRIVACY_CONTACT_EMAIL (páginas legais)", s.contact_email),
    ]:
        print(f"  {name}: {'definido' if value else 'VAZIO'}")
    print(f"  conta: {s.account_id}  porta: {s.port}  fuso: {s.timezone}")
    print(f"  API: {s.api_base}")
    print(f"fila: {'PostgreSQL (DATABASE_URL)' if s.database_url else s.db_path}")
    print(f"  pendentes: {len(store.list_events(s.db_path, 'pending', 10_000))}")
    return 0


def cmd_pending(args) -> int:
    s = get_settings()
    _print_rows(store.list_events(s.db_path, "pending", args.limit), s.timezone)
    return 0


def cmd_all(args) -> int:
    s = get_settings()
    _print_rows(store.list_events(s.db_path, None, args.limit), s.timezone)
    return 0


def cmd_show(args) -> int:
    s = get_settings()
    row = store.get_event(s.db_path, args.id)
    if row is None:
        print(f"evento #{args.id} não existe", file=sys.stderr)
        return 1
    data = dict(row)
    data["raw"] = json.loads(data["raw"])
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def cmd_done(args) -> int:
    s = get_settings()
    if not store.set_status(s.db_path, args.id, "done"):
        print(f"evento #{args.id} não existe", file=sys.stderr)
        return 1
    print(f"evento #{args.id} marcado como tratado")
    return 0


def cmd_forget(args) -> int:
    s = get_settings()
    removed = store.forget_user(s.db_path, args.user)
    print(f"{removed} evento(s) de {args.user} apagado(s)")
    return 0


def cmd_migrate_sqlite(args) -> int:
    s = get_settings()
    if not s.database_url:
        print("DATABASE_URL não está definido: o banco atual já é o SQLite", file=sys.stderr)
        return 1
    source = Path(args.file) if args.file else s.db_path
    if not source.is_file():
        print(f"arquivo não encontrado: {source}", file=sys.stderr)
        return 1
    copied, existing = store.copy_from_sqlite(source)
    print(f"{copied} evento(s) copiado(s), {existing} já existiam no banco atual")
    return 0


def cmd_check_isolation(_args) -> int:
    problems = store.check_isolation(get_settings().db_path)
    if problems:
        for problem in problems:
            print(f"FALHA: {problem}", file=sys.stderr)
        return 1
    print("isolamento ok: outra organização não lê nem grava dados alheios no banco")
    return 0


def _run(action) -> int:
    try:
        result = action()
    except graph.GraphError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_subscribe(args) -> int:
    return _run(lambda: graph.subscribe(args.fields))


def cmd_subscriptions(_args) -> int:
    return _run(graph.subscriptions)


def cmd_publish_carousel(args) -> int:
    name = Path(args.post_dir).resolve().name
    try:
        post = posts.get_post(name)
        if post.published:
            print(f"{name} já foi publicado: {post.published.get('permalink')}", file=sys.stderr)
            return 1
        urls, caption = graph.carousel_urls(post.path)
        print(f"{len(urls)} imagens acessíveis; legenda com {len(caption)} caracteres")
        if args.dry_run:
            print("dry-run: nada foi enviado à Meta")
            return 0
        result = graph.publish_carousel(post.path, on_progress=lambda i, n: print(f"imagem {i}/{n} pronta"))
        posts.mark_published(name, result["media_id"], result["permalink"])
    except (graph.GraphError, posts.PostError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"publicado: {result['media_id']} {result['permalink']}")
    return 0


def cmd_smoke(args) -> int:
    s = get_settings()
    base = (args.base or f"http://127.0.0.1:{s.port}").rstrip("/")
    ok = True

    challenge = str(int(time.time()))
    r = httpx.get(
        f"{base}/webhook",
        params={"hub.mode": "subscribe", "hub.verify_token": s.verify_token, "hub.challenge": challenge},
        timeout=30,
    )
    passed = r.status_code == 200 and r.text == challenge
    ok &= passed
    print(f"GET verificação: HTTP {r.status_code} -> {'ok' if passed else 'FALHOU'}")

    r = httpx.get(
        f"{base}/webhook",
        params={"hub.mode": "subscribe", "hub.verify_token": "errado", "hub.challenge": "1"},
        timeout=30,
    )
    passed = r.status_code == 403
    ok &= passed
    print(f"GET com token errado: HTTP {r.status_code} -> {'ok' if passed else 'FALHOU'}")

    comment_id = f"smoke-{challenge}"
    body = json.dumps(
        {
            "object": "instagram",
            "entry": [
                {
                    "id": s.account_id,
                    "time": int(challenge),
                    "changes": [
                        {
                            "field": "comments",
                            "value": {
                                "from": {"id": "0", "username": "smoke_test"},
                                "media": {"id": "0", "media_product_type": "FEED"},
                                "id": comment_id,
                                "text": "comentário de exemplo (smoke test, não é real)",
                            },
                        }
                    ],
                }
            ],
        }
    ).encode()

    r = httpx.post(f"{base}/webhook", content=body, headers={"Content-Type": "application/json"}, timeout=30)
    passed = r.status_code == 401
    ok &= passed
    print(f"POST sem assinatura: HTTP {r.status_code} -> {'ok' if passed else 'FALHOU'}")

    secrets = s.signing_secrets
    if not secrets:
        print("POST assinado: PULADO (INSTAGRAM_APP_SECRET vazio no .env)")
        return 1
    secret = next(iter(secrets.values()))
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    headers = {"Content-Type": "application/json", "X-Hub-Signature-256": signature}
    for label in ("POST assinado", "POST assinado (reenvio)"):
        r = httpx.post(f"{base}/webhook", content=body, headers=headers, timeout=30)
        passed = r.status_code == 200
        ok &= passed
        print(f"{label}: HTTP {r.status_code} em {r.elapsed.total_seconds() * 1000:.0f} ms -> {'ok' if passed else 'FALHOU'}")

    time.sleep(0.5)
    rows = [row for row in store.list_events(s.db_path, None, 10_000) if row["event_key"] == f"comment:{comment_id}"]
    passed = len(rows) == 1
    ok &= passed
    print(f"evento na fila exatamente uma vez: {'ok' if passed else 'FALHOU'} ({len(rows)})")
    for row in rows:
        store.set_status(s.db_path, row["id"], "done")
    return 0 if ok else 1


def main() -> None:
    parser = argparse.ArgumentParser(prog="insta", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status").set_defaults(func=cmd_status)
    for name, func in (("pending", cmd_pending), ("all", cmd_all)):
        p = sub.add_parser(name)
        p.add_argument("--limit", type=int, default=50)
        p.set_defaults(func=func)
    for name, func in (("show", cmd_show), ("done", cmd_done)):
        p = sub.add_parser(name)
        p.add_argument("id", type=int)
        p.set_defaults(func=func)
    p = sub.add_parser("forget")
    p.add_argument("user", help="nome de usuário (com ou sem @) ou id do remetente")
    p.set_defaults(func=cmd_forget)
    p = sub.add_parser("migrate-sqlite")
    p.add_argument("file", nargs="?", help="arquivo SQLite de origem (padrão: data/events.db)")
    p.set_defaults(func=cmd_migrate_sqlite)
    sub.add_parser("check-isolation").set_defaults(func=cmd_check_isolation)
    p = sub.add_parser("subscribe")
    p.add_argument("--fields", default=DEFAULT_FIELDS)
    p.set_defaults(func=cmd_subscribe)
    sub.add_parser("subscriptions").set_defaults(func=cmd_subscriptions)
    p = sub.add_parser("publish-carousel")
    p.add_argument("post_dir", help="pasta com slides/*.jpg e caption.txt")
    p.add_argument("--dry-run", action="store_true", help="só confere imagens e legenda")
    p.set_defaults(func=cmd_publish_carousel)
    p = sub.add_parser("smoke")
    p.add_argument("--base", help="URL base do receptor (padrão: http://127.0.0.1:<porta>)")
    p.set_defaults(func=cmd_smoke)

    parser.add_argument("--org", type=int, default=int(os.environ.get("INSTA_ORG", "1")), help="id da organização (padrão: 1)")
    parser.add_argument("--account", type=int, default=None, help="id da conta do Instagram (padrão: a primeira da organização)")
    args = parser.parse_args()
    tenancy.set_org(args.org)
    if args.func is not cmd_check_isolation:
        account = args.account or next((a["id"] for a in store.list_accounts(get_settings().db_path)), None)
        tenancy.set_account(account)
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
