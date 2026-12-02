"use client";

import { CircleAlert, CircleCheck, RefreshCw } from "lucide-react";
import Link from "next/link";
import useSWR from "swr";

import { Button, ErrorNote, PageHeader, Skeleton } from "@/components/ui";
import { fetcher, type Check, type Status } from "@/lib/api";

const CHECKS: { key: keyof Pick<Status, "receiver" | "tunnel" | "token" | "webhook" | "ai">; label: string; fix: string }[] = [
  { key: "receiver", label: "Receptor de webhooks", fix: "Suba com ./scripts/run.sh" },
  { key: "tunnel", label: "Túnel público", fix: "Suba com ./scripts/tunnel.sh" },
  { key: "token", label: "Token do Instagram", fix: "Confira INSTAGRAM_ACCESS_TOKEN no .env" },
  { key: "webhook", label: "Assinatura do webhook", fix: "Rode uv run insta subscribe" },
  { key: "ai", label: "Conta Claude para rascunhos", fix: "Rode claude e use /login" },
];

function CheckRow({ label, check, fix }: { label: string; check: Check; fix: string }) {
  const Icon = check.ok ? CircleCheck : CircleAlert;
  return (
    <li className="flex items-start gap-3 px-4 py-3.5">
      <Icon aria-hidden className={`mt-0.5 size-4.5 shrink-0 ${check.ok ? "text-accent" : "text-danger"}`} />
      <div className="min-w-0 flex-1">
        <p className="font-medium">{label}</p>
        <p className="break-words text-sm text-muted">{check.ok ? check.detail || "ok" : `${check.detail || "fora do ar"}. ${fix}.`}</p>
      </div>
      <span className={`text-sm font-medium ${check.ok ? "text-accent" : "text-danger"}`}>{check.ok ? "No ar" : "Atenção"}</span>
    </li>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 px-4 py-3">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="tnum min-w-0 break-all text-right font-medium">{children}</dd>
    </div>
  );
}

export default function StatusPage() {
  const { data, error, isLoading, isValidating, mutate } = useSWR<Status>("/api/status", fetcher, {
    refreshInterval: 30_000,
  });
  const problems = data ? CHECKS.filter((c) => !data[c.key].ok).length : 0;

  return (
    <>
      <PageHeader
        title="Status"
        description={
          data
            ? problems === 0
              ? "Tudo no ar. Comentários e mensagens estão chegando ao painel."
              : `${problems} ${problems === 1 ? "item precisa" : "itens precisam"} de atenção antes de o painel funcionar por completo.`
            : "Conferindo os serviços locais e a conexão com a Meta."
        }
        actions={
          <Button onClick={() => mutate()} loading={isValidating && !isLoading}>
            <RefreshCw aria-hidden className="size-4" />
            Conferir agora
          </Button>
        }
      />

      {error ? <ErrorNote message={error.message} onRetry={() => mutate()} /> : null}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <section aria-labelledby="servicos">
          <h2 id="servicos" className="mb-2 text-sm font-semibold">
            Serviços
          </h2>
          <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
            {data
              ? CHECKS.map((c) => <CheckRow key={c.key} label={c.label} check={data[c.key]} fix={c.fix} />)
              : CHECKS.map((c) => (
                  <li key={c.key} className="px-4 py-3.5">
                    <Skeleton className="h-10 w-full" />
                  </li>
                ))}
          </ul>
        </section>

        <section aria-labelledby="conta">
          <h2 id="conta" className="mb-2 text-sm font-semibold">
            Conta
          </h2>
          {data ? (
            <dl className="divide-y divide-line rounded-xl border border-line bg-surface">
              <Fact label="Perfil">{data.account ? `@${data.account}` : "indisponível"}</Fact>
              <Fact label="Seguidores">{data.followers ?? "indisponível"}</Fact>
              <Fact label="Aguardando resposta">
                <Link href="/inbox" className="underline">
                  {data.pending}
                </Link>
              </Fact>
              <Fact label="Publicações nas últimas 24 h">
                {data.quota_total ? `${data.quota_used} de ${data.quota_total}` : "indisponível"}
              </Fact>
              <Fact label="URL de callback">
                <span className="font-mono text-xs font-normal">{data.public_base}/webhook</span>
              </Fact>
            </dl>
          ) : (
            <Skeleton className="h-64 w-full" />
          )}
        </section>
      </div>
    </>
  );
}
