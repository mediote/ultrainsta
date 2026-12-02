"use client";

import { useState } from "react";
import useSWR from "swr";

import { Button, ErrorNote, PageHeader } from "@/components/ui";
import { ApiError, fetcher, post, ROLE_LABELS, type Session } from "@/lib/api";

const field = "block h-9 w-full rounded-lg border border-line-strong bg-surface px-2.5 text-sm";

export default function AccountPage() {
  const { data: session } = useSWR<Session>("/api/auth/me", fetcher, { revalidateOnFocus: false });
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setDone(false);
    try {
      await post("/api/auth/password", { current, new: next });
      setCurrent("");
      setNext("");
      setDone(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Não consegui trocar a senha.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader title="Sua conta" description={session ? `${session.user.email} · ${ROLE_LABELS[session.role]} em ${session.organization.name}` : undefined} />
      <form onSubmit={submit} className="max-w-sm space-y-4">
        <h2 className="font-semibold">Trocar senha</h2>
        <label className="block">
          <span className="mb-1.5 block text-sm font-medium">Senha atual</span>
          <input type="password" value={current} onChange={(e) => setCurrent(e.target.value)} autoComplete="current-password" required className={field} />
        </label>
        <label className="block">
          <span className="mb-1.5 block text-sm font-medium">Nova senha</span>
          <input type="password" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" minLength={12} required className={field} />
          <span className="mt-1 block text-xs text-muted">Pelo menos 12 caracteres. Se você recebeu uma senha provisória, troque agora.</span>
        </label>
        {error ? <ErrorNote message={error} /> : null}
        {done ? <p role="status" className="rounded-lg bg-accent-soft px-3.5 py-3 text-sm">Senha trocada.</p> : null}
        <Button type="submit" variant="primary" loading={busy} disabled={!current || next.length < 12}>
          Trocar senha
        </Button>
      </form>
    </>
  );
}
