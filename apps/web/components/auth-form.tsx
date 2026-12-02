"use client";

import Link from "next/link";
import { useState } from "react";

import { ApiError, post, type Session } from "@/lib/api";
import { Button, ErrorNote } from "./ui";

const field = "block h-10 w-full rounded-lg border border-line-strong bg-surface px-3 text-sm placeholder:text-muted";

function safeNext(): string {
  // Só caminhos internos: um ?next= de fora não pode mandar a pessoa para outro site depois do login.
  const next = new URLSearchParams(window.location.search).get("next") ?? "/";
  return next.startsWith("/") && !next.startsWith("//") ? next : "/";
}

export function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const signup = mode === "signup";
  const [form, setForm] = useState({ name: "", organization: "", email: "", password: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ready = form.email.includes("@") && (signup ? form.password.length >= 12 && form.name.trim().length > 0 : form.password.length > 0);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!ready || busy) return;
    setBusy(true);
    setError(null);
    try {
      await post<Session>(signup ? "/api/auth/signup" : "/api/auth/login", signup ? form : { email: form.email, password: form.password });
      window.location.assign(safeNext());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Não consegui concluir. Tente de novo.");
      setBusy(false);
    }
  }

  function set(key: keyof typeof form) {
    return (e: React.ChangeEvent<HTMLInputElement>) => setForm((f) => ({ ...f, [key]: e.target.value }));
  }

  return (
    <div className="w-full max-w-sm">
      <h1 className="text-2xl font-semibold tracking-[-0.02em]">{signup ? "Criar conta" : "Entrar"}</h1>
      <p className="mt-1.5 text-sm text-muted">
        {signup
          ? "Você cria a sua conta e a organização em que vai conectar os perfis do Instagram."
          : "Acesse o painel de gestão de conteúdo da sua organização."}
      </p>

      <form onSubmit={submit} className="mt-6 space-y-4">
        {signup ? (
          <>
            <label className="block">
              <span className="mb-1.5 block text-sm font-medium">Seu nome</span>
              <input value={form.name} onChange={set("name")} autoComplete="name" maxLength={80} required className={field} />
            </label>
            <label className="block">
              <span className="mb-1.5 block text-sm font-medium">Organização</span>
              <input value={form.organization} onChange={set("organization")} autoComplete="organization" maxLength={80} placeholder="Nome da empresa ou do projeto" className={field} />
            </label>
          </>
        ) : null}
        <label className="block">
          <span className="mb-1.5 block text-sm font-medium">E-mail</span>
          <input type="email" value={form.email} onChange={set("email")} autoComplete="email" required className={field} />
        </label>
        <label className="block">
          <span className="mb-1.5 block text-sm font-medium">Senha</span>
          <input
            type="password"
            value={form.password}
            onChange={set("password")}
            autoComplete={signup ? "new-password" : "current-password"}
            minLength={signup ? 12 : undefined}
            required
            className={field}
          />
          {signup ? <span className="mt-1 block text-xs text-muted">Pelo menos 12 caracteres.</span> : null}
        </label>

        {error ? <ErrorNote message={error} /> : null}

        <Button type="submit" variant="primary" loading={busy} disabled={!ready} className="h-10 w-full">
          {signup ? "Criar conta" : "Entrar"}
        </Button>
      </form>

      <p className="mt-5 text-sm text-muted">
        {signup ? "Já tem conta? " : "Ainda não tem conta? "}
        <Link href={signup ? "/login" : "/signup"} className="font-medium text-accent underline">
          {signup ? "Entrar" : "Criar conta"}
        </Link>
      </p>
    </div>
  );
}
