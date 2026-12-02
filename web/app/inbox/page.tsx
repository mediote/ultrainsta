"use client";

import { MessageCircle, MessageSquareText, Send } from "lucide-react";
import { useState } from "react";
import useSWR, { useSWRConfig } from "swr";

import { AiAssist } from "@/components/ai-assist";
import { Badge, Button, EmptyState, ErrorNote, PageHeader, SkeletonRows } from "@/components/ui";
import { ApiError, fetcher, formatWhen, post, type InboxEvent } from "@/lib/api";

type Filter = "pending" | "done";

const LIMITS = { comment: 2200, message: 1000 } as const;

function isMessage(event: InboxEvent) {
  return event.kind === "message";
}

function who(event: InboxEvent) {
  return event.username ? `@${event.username}` : `id ${event.sender_id}`;
}

function EventList({
  events,
  selectedId,
  onSelect,
}: {
  events: InboxEvent[];
  selectedId: number | null;
  onSelect: (id: number) => void;
}) {
  return (
    <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-surface">
      {events.map((event) => {
        const Icon = isMessage(event) ? MessageCircle : MessageSquareText;
        const selected = event.id === selectedId;
        return (
          <li key={event.id}>
            <button
              type="button"
              onClick={() => onSelect(event.id)}
              aria-current={selected ? "true" : undefined}
              className={`flex w-full items-start gap-3 px-3.5 py-3 text-left transition-colors duration-150 ${
                selected ? "bg-accent-soft" : "hover:bg-panel"
              }`}
            >
              <Icon aria-hidden className="mt-0.5 size-4 shrink-0 text-muted" strokeWidth={1.75} />
              <span className="min-w-0 flex-1">
                <span className="flex items-baseline justify-between gap-2">
                  <span className="truncate text-sm font-medium">{who(event)}</span>
                  <span className="tnum shrink-0 text-xs text-muted">{formatWhen(event.received_at)}</span>
                </span>
                <span className="line-clamp-2 text-sm text-muted">{event.text || "(sem texto)"}</span>
                {event.status === "pending" && event.needs_human ? (
                  <span className="mt-1 inline-block text-xs font-medium text-warn">O agente passou para você</span>
                ) : event.status === "pending" && event.draft_text ? (
                  <span className="mt-1 inline-block text-xs font-medium text-accent">Rascunho do agente pronto</span>
                ) : event.agent_state === "replied" ? (
                  <span className="mt-1 inline-block text-xs text-muted">Respondido pelo agente</span>
                ) : null}
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

function ReplyForm({ event, onChanged }: { event: InboxEvent; onChanged: () => void }) {
  const [text, setText] = useState(event.draft_text ?? "");
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState<"send" | "done" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const message = isMessage(event);
  const limit = message ? LIMITS.message : LIMITS.comment;
  const trimmed = text.trim();
  const over = trimmed.length > limit;

  async function run(action: "send" | "done") {
    setBusy(action);
    setError(null);
    try {
      if (action === "send") await post(`/api/events/${event.id}/reply`, { text: trimmed });
      else await post(`/api/events/${event.id}/done`);
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Não consegui concluir a ação.");
      setConfirming(false);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-3">
      {event.needs_human ? (
        <p className="rounded-xl bg-warn-soft px-3.5 py-3 text-sm text-warn">
          <span className="font-medium">O agente não respondeu e passou para você.</span> {event.agent_reason}
        </p>
      ) : event.draft_text ? (
        <p className="rounded-xl bg-accent-soft px-3.5 py-3 text-sm">
          <span className="font-medium">Rascunho do agente.</span> Revise o texto abaixo; ele só é enviado se você confirmar.
        </p>
      ) : null}
      <AiAssist
        kind={message ? "reply_dm" : "reply_comment"}
        eventId={event.id}
        hasText={trimmed.length > 0}
        onText={(value) => {
          setText(value);
          setConfirming(false);
        }}
      />

      <div>
        <label htmlFor="reply" className="mb-1.5 block text-sm font-medium">
          {message ? "Sua resposta por mensagem direta" : "Sua resposta pública ao comentário"}
        </label>
        <textarea
          id="reply"
          value={text}
          onChange={(e) => {
            setText(e.target.value);
            setConfirming(false);
          }}
          rows={6}
          placeholder="Escreva a resposta ou peça uma sugestão acima."
          className="block w-full resize-y rounded-xl border border-line-strong bg-surface px-3.5 py-3 leading-relaxed placeholder:text-muted"
        />
        <p className={`tnum mt-1 text-right text-xs ${over ? "font-medium text-danger" : "text-muted"}`}>
          {trimmed.length} de {limit} caracteres
        </p>
      </div>

      {error ? <ErrorNote message={error} /> : null}

      {confirming ? (
        <div role="group" aria-label="Confirmar envio" className="rounded-xl bg-warn-soft p-3.5">
          <p className="text-sm font-medium text-warn">
            Isto envia de verdade {message ? "uma mensagem direta" : "uma resposta pública"} para {who(event)}.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button variant="primary" loading={busy === "send"} onClick={() => run("send")}>
              <Send aria-hidden className="size-4" />
              Confirmar envio
            </Button>
            <Button variant="ghost" disabled={busy !== null} onClick={() => setConfirming(false)}>
              Voltar a editar
            </Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button variant="primary" disabled={!trimmed || over || busy !== null} onClick={() => setConfirming(true)}>
            Enviar resposta
          </Button>
          <Button loading={busy === "done"} disabled={busy !== null} onClick={() => run("done")}>
            Marcar como tratado sem responder
          </Button>
        </div>
      )}
    </div>
  );
}

function Detail({ event, onChanged }: { event: InboxEvent; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const message = isMessage(event);

  async function reopen() {
    setBusy(true);
    try {
      await post(`/api/events/${event.id}/reopen`);
      onChanged();
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="space-y-5">
      <header>
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-lg font-semibold">{who(event)}</h2>
          <Badge>{message ? "Mensagem direta" : "Comentário"}</Badge>
          {event.status === "done" ? <Badge tone="ok">Tratado</Badge> : <Badge tone="warn">Pendente</Badge>}
        </div>
        <p className="tnum mt-1 text-sm text-muted">Recebido em {formatWhen(event.received_at)}</p>
      </header>

      <blockquote className="max-w-[72ch] whitespace-pre-wrap break-words rounded-xl border border-line bg-surface px-4 py-3.5 leading-relaxed">
        {event.text || "(sem texto)"}
      </blockquote>

      {event.status === "done" ? (
        <div className="space-y-3">
          {event.reply_text ? (
            <div>
              <p className="mb-1.5 text-sm font-medium">
                {event.agent_state === "replied" ? "Resposta enviada pelo agente" : "Resposta enviada"}{" "}
                <span className="tnum font-normal text-muted">em {formatWhen(event.replied_at)}</span>
              </p>
              <p className="max-w-[72ch] whitespace-pre-wrap break-words rounded-xl bg-accent-soft px-4 py-3.5 leading-relaxed">
                {event.reply_text}
              </p>
            </div>
          ) : (
            <p className="text-sm text-muted">Marcado como tratado sem resposta pelo painel.</p>
          )}
          {event.reply_text ? null : (
            <Button loading={busy} onClick={reopen}>
              Reabrir
            </Button>
          )}
        </div>
      ) : (
        <ReplyForm key={event.id} event={event} onChanged={onChanged} />
      )}
    </article>
  );
}

export default function InboxPage() {
  const [filter, setFilter] = useState<Filter>("pending");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const { mutate: mutateGlobal } = useSWRConfig();
  const key = `/api/events?status=${filter === "pending" ? "pending" : "all"}`;
  const { data, error, isLoading, mutate } = useSWR<InboxEvent[]>(key, fetcher, { refreshInterval: 10_000 });

  const events = data ? (filter === "done" ? data.filter((e) => e.status === "done") : data) : [];
  const selected = events.find((e) => e.id === selectedId) ?? events[0] ?? null;

  function refresh() {
    void mutate();
    void mutateGlobal("/api/status");
  }

  return (
    <>
      <PageHeader
        title="Caixa de entrada"
        description="Comentários e mensagens que chegaram pelo webhook. Nada é respondido sem a sua confirmação."
        actions={
          <div role="tablist" aria-label="Filtro" className="flex rounded-lg bg-panel p-0.5">
            {(["pending", "done"] as const).map((value) => (
              <button
                key={value}
                type="button"
                role="tab"
                aria-selected={filter === value}
                onClick={() => {
                  setFilter(value);
                  setSelectedId(null);
                }}
                className={`h-8 rounded-md px-3 text-sm transition-colors duration-150 ${
                  filter === value ? "bg-surface font-medium shadow-[0_1px_2px_rgb(0_0_0/0.08)]" : "text-muted hover:text-ink"
                }`}
              >
                {value === "pending" ? "Pendentes" : "Tratados"}
              </button>
            ))}
          </div>
        }
      />

      {error ? <ErrorNote message={error.message} onRetry={() => mutate()} /> : null}

      {isLoading ? (
        <SkeletonRows />
      ) : events.length === 0 && !error ? (
        <EmptyState title={filter === "pending" ? "Nada aguardando resposta" : "Nenhum evento tratado ainda"}>
          {filter === "pending"
            ? "Quando alguém comentar num post ou mandar uma mensagem para a conta, o evento aparece aqui em até 10 segundos, pronto para você responder."
            : "Os comentários e mensagens que você responder ou marcar como tratados ficam guardados aqui."}
        </EmptyState>
      ) : (
        <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
          <EventList events={events} selectedId={selected?.id ?? null} onSelect={setSelectedId} />
          {selected ? <Detail key={`${selected.id}-${selected.status}`} event={selected} onChanged={refresh} /> : null}
        </div>
      )}
    </>
  );
}
