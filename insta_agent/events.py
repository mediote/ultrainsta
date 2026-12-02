"""Converte o payload do webhook do Instagram em eventos normalizados.

Formatos conferidos na doc da Meta em 2026-12-02
(developers.facebook.com/documentation/instagram-platform/webhooks/examples):

- comentários: a doc mostra `entry[].changes[] = {field, value}` e, no exemplo de
  login do Instagram, `field`/`value` direto em `entry[]`. Aceitamos os dois.
  O id do comentário vem em `value.id` (login do Instagram) ou `value.comment_id`
  (login do Facebook).
- mensagens: `entry[].messaging[] = {sender, recipient, timestamp, message}`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Event:
    key: str  # chave de deduplicação
    kind: str  # "comment" | "message"
    sender_id: str
    username: str
    text: str
    media_id: str
    parent_id: str
    event_time: int  # unix, segundos
    is_self: bool
    raw: str


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _comment_event(value: dict[str, Any], entry: dict[str, Any], own_ids: set[str]) -> Event | None:
    comment_id = str(value.get("id") or value.get("comment_id") or "")
    if not comment_id:
        return None
    sender = _as_dict(value.get("from"))
    sender_id = str(sender.get("id") or "")
    return Event(
        key=f"comment:{comment_id}",
        kind="comment",
        sender_id=sender_id,
        username=str(sender.get("username") or ""),
        text=str(value.get("text") or ""),
        media_id=str(_as_dict(value.get("media")).get("id") or ""),
        parent_id=str(value.get("parent_id") or ""),
        event_time=int(entry.get("time") or 0),
        is_self=sender_id in own_ids,
        raw=json.dumps(value, ensure_ascii=False),
    )


def _message_event(item: dict[str, Any], own_ids: set[str]) -> Event | None:
    message = _as_dict(item.get("message"))
    mid = str(message.get("mid") or "")
    # Sem `message` são recibos de leitura, reações etc.: não são mensagens.
    if not mid or message.get("is_deleted"):
        return None
    sender_id = str(_as_dict(item.get("sender")).get("id") or "")
    text = str(message.get("text") or "")
    if not text and message.get("attachments"):
        kinds = [str(_as_dict(a).get("type") or "anexo") for a in message["attachments"]]
        text = f"[{', '.join(kinds)}]"
    timestamp = int(item.get("timestamp") or 0)
    return Event(
        key=f"message:{mid}",
        kind="message",
        sender_id=sender_id,
        username="",  # o webhook de mensagens só traz o id do remetente
        text=text,
        media_id="",
        parent_id="",
        event_time=timestamp // 1000 if timestamp > 10**11 else timestamp,
        is_self=bool(message.get("is_echo") or message.get("is_self")) or sender_id in own_ids,
        raw=json.dumps(item, ensure_ascii=False),
    )


def parse_payload(payload: Any, account_id: str) -> list[Event]:
    events: list[Event] = []
    for entry in _as_dict(payload).get("entry") or []:
        entry = _as_dict(entry)
        own_ids = {i for i in (account_id, str(entry.get("id") or "")) if i}

        changes = list(entry.get("changes") or [])
        if "field" in entry:  # formato "achatado" do exemplo de login do Instagram
            changes.append({"field": entry.get("field"), "value": entry.get("value")})
        for change in changes:
            change = _as_dict(change)
            if change.get("field") in ("comments", "live_comments"):
                event = _comment_event(_as_dict(change.get("value")), entry, own_ids)
                if event:
                    events.append(event)

        for item in entry.get("messaging") or []:
            event = _message_event(_as_dict(item), own_ids)
            if event:
                events.append(event)
    return events
