"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { ErrorNote, PageHeader } from "@/components/ui";
import { ApiError, post, type Account } from "@/lib/api";

const DENIALS: Record<string, string> = {
  access_denied: "Você cancelou a autorização no Instagram. Nenhuma conta foi conectada.",
};

type Result = { kind: "working" } | { kind: "done"; account: Account } | { kind: "error"; message: string };

function initialResult(): Result {
  if (typeof window === "undefined") return { kind: "working" };
  const params = new URLSearchParams(window.location.search);
  const error = params.get("error");
  if (error) return { kind: "error", message: DENIALS[error] ?? "O Instagram não autorizou a conexão." };
  if (!params.get("code") || !params.get("state")) return { kind: "error", message: "Esta página só funciona na volta do login do Instagram." };
  return { kind: "working" };
}

/** Volta do login do Instagram: conclui a conexão com a sessão de quem está logado. */
export default function ConnectPage() {
  const [result, setResult] = useState<Result>(initialResult);
  // O React repete efeitos em desenvolvimento. O código é de uso único, então a troca só pode sair uma vez,
  // e o resultado dela tem de chegar à tela mesmo que o primeiro efeito já tenha sido desfeito.
  const started = useRef(false);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const code = params.get("code");
    const state = params.get("state");
    if (!code || !state || params.get("error") || started.current) return;
    started.current = true;
    // O código é de uso único: tira da barra de endereço antes de usar, para um F5 não repetir a troca.
    window.history.replaceState(null, "", "/settings/connect");
    post<Account>("/api/settings/accounts/oauth", { code, state })
      .then((account) => setResult({ kind: "done", account }))
      .catch((err) => setResult({ kind: "error", message: err instanceof ApiError ? err.message : "Não consegui concluir a conexão." }));
  }, []);

  return (
    <>
      <PageHeader title="Conectar conta do Instagram" />
      <div className="max-w-xl space-y-4">
        {result.kind === "working" ? (
          <p className="text-sm text-muted" aria-live="polite">
            Concluindo a conexão com a Meta. Leva alguns segundos.
          </p>
        ) : null}
        {result.kind === "done" ? (
          <>
            <p role="status" className="rounded-xl bg-accent-soft px-4 py-3.5 text-sm">
              <span className="font-medium">
                {result.account.username ? `@${result.account.username}` : `Conta ${result.account.ig_user_id}`} conectada.
              </span>{" "}
              O acesso é renovado automaticamente.
            </p>
            {result.account.webhooks === false ? (
              <ErrorNote message="A conta foi conectada, mas a Meta não aceitou a assinatura dos webhooks. Comentários e mensagens desta conta não vão chegar até isso ser resolvido no painel do app." />
            ) : null}
          </>
        ) : null}
        {result.kind === "error" ? <ErrorNote message={result.message} /> : null}
        {result.kind === "working" ? null : (
          <Link href="/settings" className="inline-flex text-sm font-medium text-accent underline">
            Voltar para Administração
          </Link>
        )}
      </div>
    </>
  );
}
