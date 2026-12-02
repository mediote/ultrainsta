"use client";

import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";
import { useState } from "react";
import useSWR from "swr";

import { Chart, Legend, shortDay, type ChartRow, type Series } from "@/components/charts";
import { ErrorNote, PageHeader, Skeleton } from "@/components/ui";
import { fetcher, type Compared, type Dashboard } from "@/lib/api";

const PERIODS = [7, 30, 90] as const;
const count = new Intl.NumberFormat("pt-BR");
const oneDecimal = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });
const money = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 4 });

const REACH: Series[] = [{ key: "reach", label: "Contas alcançadas", color: "var(--series-1)" }];
const FOLLOWERS: Series[] = [{ key: "followers", label: "Seguidores", color: "var(--series-1)" }];
const INBOX: Series[] = [
  { key: "received", label: "Recebidos", color: "var(--series-1)" },
  { key: "replied", label: "Respondidos", color: "var(--series-2)" },
];
// Ordem fixa: a cor acompanha o desfecho, não a posição do dia.
const OUTCOMES: Series[] = [
  { key: "replied", label: "Respondeu", color: "var(--series-1)" },
  { key: "draft", label: "Rascunhou", color: "var(--series-2)" },
  { key: "escalated", label: "Passou para você", color: "var(--series-3)" },
  { key: "skipped", label: "Ignorou", color: "var(--series-4)" },
  { key: "error", label: "Erro", color: "var(--series-5)" },
];

function duration(seconds: number): string {
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`;
  return `${Math.round(hours / 24)} dias`;
}

function Change({ data, days }: { data: Compared; days: number }) {
  if (data.value === null) return <p className="text-xs text-muted">Ainda sem coleta</p>;
  if (!data.previous || data.compared === null) return <p className="text-xs text-muted">Sem base nos {days} dias anteriores</p>;
  const change = (data.compared - data.previous) / data.previous;
  const Icon = change > 0.005 ? ArrowUpRight : change < -0.005 ? ArrowDownRight : Minus;
  const percent = Math.abs(change) >= 10 ? `${Math.round(change + 1)}×` : `${change > 0 ? "+" : ""}${Math.round(change * 100)}%`;
  return (
    <p className="flex items-center gap-1 text-xs text-muted">
      <Icon aria-hidden className="size-3.5" />
      <span className="tnum font-medium text-ink">{percent}</span> ante os {days} dias anteriores
    </p>
  );
}

function Tile({ label, value, children }: { label: string; value: string; children?: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-line bg-surface px-4 py-3.5">
      <p className="text-sm text-muted">{label}</p>
      <p className="tnum mt-1 text-2xl font-semibold tracking-[-0.02em]">{value}</p>
      <div className="mt-1 min-h-4">{children}</div>
    </div>
  );
}

function Card({ title, note, series, children }: { title: string; note?: string; series?: Series[]; children: React.ReactNode }) {
  return (
    <section className="min-w-0 rounded-xl border border-line bg-surface p-4">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 className="font-medium">{title}</h2>
        {series && series.length > 1 ? <Legend series={series} /> : null}
      </div>
      {children}
      {note ? <p className="mt-2 text-xs text-muted">{note}</p> : null}
    </section>
  );
}

export default function DashboardPage() {
  const [days, setDays] = useState<(typeof PERIODS)[number]>(30);
  const { data, error, isLoading, mutate } = useSWR<Dashboard>(`/api/dashboard?days=${days}`, fetcher, {
    keepPreviousData: true,
    refreshInterval: 5 * 60_000,
  });

  const rows = (pick: (day: Dashboard["series"][number]) => Record<string, number | null>): ChartRow[] =>
    (data?.series ?? []).map((day) => ({ day: day.day, values: pick(day) }));
  const outcomeKeys = new Set(OUTCOMES.map((s) => s.key));
  const shownOutcomes = data
    ? OUTCOMES.filter((s) => data.series.some((day) => (day.outcomes[s.key] ?? 0) > 0))
    : OUTCOMES;
  const startedMidPeriod = data?.collecting_since && data.collecting_since > data.days[0];

  return (
    <>
      <PageHeader
        title="Painel"
        description="Alcance da conta, atendimento da caixa de entrada e trabalho dos agentes, comparados com o período anterior."
        actions={
          <div role="group" aria-label="Período" className="flex rounded-lg border border-line-strong bg-surface p-0.5">
            {PERIODS.map((period) => (
              <button
                key={period}
                type="button"
                aria-pressed={days === period}
                onClick={() => setDays(period)}
                className={`rounded-md px-3 py-1.5 text-sm transition-colors duration-150 ${
                  days === period ? "bg-accent-soft font-medium text-ink" : "text-muted hover:text-ink"
                }`}
              >
                {period} dias
              </button>
            ))}
          </div>
        }
      />
      {error ? <ErrorNote message="Não consegui carregar as métricas." onRetry={() => mutate()} /> : null}
      {isLoading || !data ? (
        error ? null : (
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {Array.from({ length: 6 }, (_, i) => (
              <Skeleton key={i} className="h-24" />
            ))}
          </div>
        )
      ) : (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            <Tile label="Seguidores" value={data.followers.now === null ? "—" : count.format(data.followers.now)}>
              <p className="text-xs text-muted">
                {data.followers.change === null || !data.followers.since ? (
                  "Variação disponível a partir do segundo dia de coleta"
                ) : (
                  <>
                    <span className="tnum font-medium text-ink">
                      {data.followers.change > 0 ? "+" : ""}
                      {count.format(data.followers.change)}
                    </span>{" "}
                    desde {shortDay(data.followers.since)}
                  </>
                )}
              </p>
            </Tile>
            <Tile label="Alcance médio por dia" value={data.totals.reach.value === null ? "—" : oneDecimal.format(data.totals.reach.value)}>
              <Change data={data.totals.reach} days={days} />
            </Tile>
            <Tile label="Visualizações" value={data.totals.views.value === null ? "—" : count.format(data.totals.views.value)}>
              <Change data={data.totals.views} days={days} />
            </Tile>
            <Tile label="Mensagens e comentários recebidos" value={count.format(data.totals.received.value ?? 0)}>
              <Change data={data.totals.received} days={days} />
            </Tile>
            <Tile label="Respondidos" value={count.format(data.totals.replied.value ?? 0)}>
              <p className="text-xs text-muted">
                {data.median_reply_seconds === null ? (
                  "Nenhuma resposta no período"
                ) : (
                  <>
                    Tempo mediano de resposta: <span className="tnum font-medium text-ink">{duration(data.median_reply_seconds)}</span>
                    {data.totals.agent_replied.value ? `; ${count.format(data.totals.agent_replied.value)} pelos agentes` : ""}
                  </>
                )}
              </p>
            </Tile>
            <Tile label="Custo de IA dos agentes" value={money.format(data.totals.ai_cost.value ?? 0)}>
              <Change data={data.totals.ai_cost} days={days} />
            </Tile>
          </div>

          <div className="grid gap-4 xl:grid-cols-2">
            <Card title="Contas alcançadas por dia" note="A Meta fecha o alcance de cada dia na manhã seguinte; hoje ainda não aparece.">
              <Chart title="Contas alcançadas por dia" mode="grouped" series={REACH} rows={rows((d) => ({ reach: d.reach }))} />
            </Card>
            <Card
              title="Seguidores"
              note={
                startedMidPeriod && data.collecting_since
                  ? `O painel registra os seguidores uma vez por dia desde ${shortDay(data.collecting_since)}; a Meta não fornece o histórico anterior.`
                  : undefined
              }
            >
              <Chart title="Seguidores por dia" mode="line" series={FOLLOWERS} rows={rows((d) => ({ followers: d.followers }))} />
            </Card>
            <Card title="Caixa de entrada" series={INBOX}>
              <Chart title="Recebidos e respondidos por dia" mode="grouped" series={INBOX} rows={rows((d) => ({ received: d.received, replied: d.replied }))} />
            </Card>
            <Card title="O que os agentes fizeram" series={shownOutcomes} note="Só execuções reais; os testes de agente não entram.">
              <Chart
                title="Desfechos dos agentes por dia"
                mode="stacked"
                series={shownOutcomes}
                rows={rows((d) => Object.fromEntries(Object.entries(d.outcomes).filter(([key]) => outcomeKeys.has(key))))}
              />
            </Card>
          </div>

          <Card title="Por agente">
            {data.agents.length === 0 ? (
              <p className="text-sm text-muted">Nenhum agente tratou eventos neste período.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[34rem] text-left text-sm">
                  <thead className="text-xs text-muted">
                    <tr>
                      <th className="py-1.5 pr-4 font-medium">Agente</th>
                      <th className="py-1.5 pr-4 text-right font-medium">Execuções</th>
                      <th className="py-1.5 pr-4 text-right font-medium">Respondeu</th>
                      <th className="py-1.5 pr-4 text-right font-medium">Passou para você</th>
                      <th className="py-1.5 pr-4 text-right font-medium">Erros</th>
                      <th className="py-1.5 pr-4 text-right font-medium">Tempo médio</th>
                      <th className="py-1.5 text-right font-medium">Custo</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.agents.map((agent) => (
                      <tr key={agent.agent} className="border-t border-line">
                        <td className="py-2 pr-4 font-medium">{agent.agent}</td>
                        <td className="tnum py-2 pr-4 text-right">{count.format(agent.runs)}</td>
                        <td className="tnum py-2 pr-4 text-right">{count.format(agent.replied)}</td>
                        <td className="tnum py-2 pr-4 text-right">{count.format(agent.escalated)}</td>
                        <td className="tnum py-2 pr-4 text-right">{count.format(agent.errors)}</td>
                        <td className="tnum py-2 pr-4 text-right">{agent.avg_seconds.toLocaleString("pt-BR", { maximumFractionDigits: 1 })} s</td>
                        <td className="tnum py-2 text-right">{money.format(agent.cost)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}
    </>
  );
}
