"use client";

import { ExternalLink } from "lucide-react";
import { useState } from "react";
import useSWR from "swr";

import { OutcomeBadge, RunView } from "@/components/run-view";
import { EmptyState, ErrorNote, PageHeader, SkeletonRows } from "@/components/ui";
import { fetcher, formatWhen, type AgentsState, type Run } from "@/lib/api";

type Filter = "real" | "test" | "all";

const FILTERS: { value: Filter; label: string }[] = [
  { value: "real", label: "Reais" },
  { value: "test", label: "Testes" },
  { value: "all", label: "Tudo" },
];

export default function ActivityPage() {
  const [filter, setFilter] = useState<Filter>("real");
  const { data, error, isLoading, mutate } = useSWR<Run[]>("/api/runs?limit=100", fetcher, { refreshInterval: 10_000 });
  const { data: state } = useSWR<AgentsState>("/api/agents/state", fetcher, { refreshInterval: 30_000 });
  const runs = data ? data.filter((run) => filter === "all" || (filter === "test") === run.dry_run) : [];

  return (
    <>
      <PageHeader
        title="Atividade"
        description="Cada vez que um agente olhou para uma mensagem: o que decidiu, o que escreveu e por quê. Abra uma linha para ver os passos."
        actions={
          <div className="flex flex-wrap items-center gap-3">
            {state?.langfuse_url ? (
              <a href={state.langfuse_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-sm font-medium text-accent underline">
                Abrir o Langfuse
                <ExternalLink aria-hidden className="size-3.5" />
              </a>
            ) : null}
            <div role="tablist" aria-label="Filtro" className="flex rounded-lg bg-panel p-0.5">
              {FILTERS.map(({ value, label }) => (
                <button
                  key={value}
                  type="button"
                  role="tab"
                  aria-selected={filter === value}
                  onClick={() => setFilter(value)}
                  className={`h-8 rounded-md px-3 text-sm transition-colors duration-150 ${
                    filter === value ? "bg-surface font-medium shadow-[0_1px_2px_rgb(0_0_0/0.08)]" : "text-muted hover:text-ink"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
        }
      />

      {error ? <ErrorNote message={error.message} onRetry={() => mutate()} /> : null}

      {isLoading ? (
        <SkeletonRows />
      ) : runs.length === 0 && !error ? (
        <EmptyState title={filter === "test" ? "Nenhum teste ainda" : "Nenhuma execução ainda"}>
          {filter === "test"
            ? "Em Agentes, use “Testar sem enviar” para ver como um agente responderia a uma mensagem de exemplo."
            : "Quando um agente ativo tratar um comentário ou uma mensagem, a execução aparece aqui em até 10 segundos."}
        </EmptyState>
      ) : (
        <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-surface">
          {runs.map((run) => (
            <li key={run.id}>
              <details className="group">
                <summary className="flex cursor-pointer list-none items-center gap-3 px-4 py-3 transition-colors duration-150 hover:bg-panel [&::-webkit-details-marker]:hidden">
                  <span className="tnum w-28 shrink-0 text-xs text-muted">{formatWhen(run.created_at)}</span>
                  <span className="w-32 shrink-0 truncate text-sm font-medium">{run.agent_name}</span>
                  <span className="min-w-0 flex-1 truncate text-sm">
                    <span className="text-muted">{run.username ? `@${run.username}` : run.sender_id}: </span>
                    {run.message || "(sem texto)"}
                  </span>
                  <OutcomeBadge run={run} />
                </summary>
                <div className="border-t border-line bg-bg px-4 py-4">
                  <p className="mb-3 max-w-[72ch] whitespace-pre-wrap break-words text-sm">
                    <span className="text-xs text-muted">Mensagem recebida ({run.kind === "comment" ? "comentário" : "mensagem direta"})</span>
                    <br />
                    {run.message}
                  </p>
                  <RunView run={run} />
                </div>
              </details>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
