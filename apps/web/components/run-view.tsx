import { ExternalLink } from "lucide-react";

import type { Run } from "@/lib/api";
import { Badge } from "./ui";

const OUTCOMES: Record<string, { label: string; tone: "ok" | "warn" | "danger" | "neutral" }> = {
  replied: { label: "Respondeu", tone: "ok" },
  draft: { label: "Rascunhou", tone: "neutral" },
  escalated: { label: "Passou para você", tone: "warn" },
  skipped: { label: "Ignorou", tone: "neutral" },
  error: { label: "Erro", tone: "danger" },
};

const NODES: Record<string, string> = {
  gate: "Regras de entrada",
  triage: "Triagem (IA)",
  write: "Escrita (IA)",
  check: "Conferência do texto",
  deliver: "Entrega",
  erro: "Falha",
};

export function OutcomeBadge({ run }: { run: Pick<Run, "outcome" | "dry_run"> }) {
  const outcome = OUTCOMES[run.outcome] ?? { label: run.outcome, tone: "neutral" as const };
  return (
    <span className="inline-flex items-center gap-1.5">
      <Badge tone={outcome.tone}>{run.dry_run && run.outcome === "draft" ? "Teste" : outcome.label}</Badge>
    </span>
  );
}

/** Tudo o que aconteceu numa execução: decisão, texto, cada passo do grafo e o link do trace. */
export function RunView({ run }: { run: Run }) {
  return (
    <div className="space-y-3 text-sm">
      <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-2">
        {run.intent ? (
          <div>
            <dt className="text-xs text-muted">O que a pessoa quer</dt>
            <dd>{run.intent}</dd>
          </div>
        ) : null}
        <div>
          <dt className="text-xs text-muted">Por que o agente fez isso</dt>
          <dd className="break-words">{run.reason || "sem motivo registrado"}</dd>
        </div>
      </dl>

      {run.reply_text ? (
        <div>
          <p className="mb-1 text-xs text-muted">{run.outcome === "replied" ? "Resposta enviada" : "Texto que o agente escreveu (não enviado)"}</p>
          <p className="max-w-[72ch] whitespace-pre-wrap break-words rounded-lg border border-line bg-surface px-3 py-2.5 leading-relaxed">{run.reply_text}</p>
        </div>
      ) : null}

      <div>
        <p className="mb-1 text-xs text-muted">Passos</p>
        <ol className="divide-y divide-line rounded-lg border border-line bg-surface">
          {run.steps.map((step, index) => (
            <li key={index} className="flex items-baseline gap-3 px-3 py-2">
              <span className="w-40 shrink-0 font-medium">{NODES[step.node] ?? step.node}</span>
              <span className="min-w-0 flex-1 break-words text-muted">{step.detail}</span>
              <span className="tnum shrink-0 text-xs text-muted">{step.ms} ms</span>
            </li>
          ))}
        </ol>
      </div>

      <p className="tnum flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
        <span>{run.model}</span>
        <span>{(run.duration_ms / 1000).toFixed(1)} s</span>
        <span>US$ {run.cost_usd.toFixed(4)}</span>
        {run.trace_url ? (
          <a href={run.trace_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium text-accent underline">
            Abrir trace no Langfuse
            <ExternalLink aria-hidden className="size-3" />
          </a>
        ) : (
          <span>sem trace (Langfuse não configurado)</span>
        )}
      </p>
    </div>
  );
}
