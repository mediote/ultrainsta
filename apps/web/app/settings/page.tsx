"use client";

import { CircleAlert, CircleCheck } from "lucide-react";
import { useState } from "react";
import useSWR from "swr";

import { Badge, Button, ErrorNote, PageHeader, Skeleton } from "@/components/ui";
import {
  ApiError,
  fetcher,
  formatWhen,
  post,
  put,
  ROLE_LABELS,
  type Account,
  type AuditEntry,
  type Check,
  type Member,
  type OrgSettings,
  type Role,
  type SecretStatus,
  type Session,
} from "@/lib/api";

const field = "block h-9 w-full rounded-lg border border-line-strong bg-surface px-2.5 text-sm placeholder:text-muted";

const ACTIONS: Record<string, string> = {
  "secret.set": "Gravou um segredo",
  "secret.clear": "Apagou um segredo",
  "member.add": "Incluiu um membro",
  "member.remove": "Removeu um membro",
  "account.add": "Conectou uma conta",
  "account.remove": "Desconectou uma conta",
  "account.reconnect": "Reconectou uma conta",
  "agent.create": "Criou um agente",
  "agent.update": "Alterou um agente",
  "agents.pause": "Pausou os agentes",
  "agents.resume": "Retomou os agentes",
  "event.reply": "Respondeu pela caixa de entrada",
  "post.publish": "Publicou um post",
  "organization.rename": "Renomeou a organização",
  "agent.delete": "Apagou um agente",
  "user.password": "Trocou a própria senha",
};

function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function run<T>(work: () => Promise<T>): Promise<T | undefined> {
    setBusy(true);
    setError(null);
    try {
      return await work();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Não consegui concluir a ação.");
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}

function Section({ id, title, description, children }: { id: string; title: string; description: string; children: React.ReactNode }) {
  return (
    <section aria-labelledby={id} className="grid gap-x-8 gap-y-4 border-t border-line py-8 first:border-t-0 first:pt-0 lg:grid-cols-[18rem_minmax(0,1fr)]">
      <div>
        <h2 id={id} className="font-semibold">
          {title}
        </h2>
        <p className="mt-1 text-sm text-muted">{description}</p>
      </div>
      <div className="min-w-0 space-y-4">{children}</div>
    </section>
  );
}

function StatusLine({ check, okLabel }: { check: Check; okLabel: string }) {
  const Icon = check.ok ? CircleCheck : CircleAlert;
  return (
    <p className="flex items-start gap-2 text-sm">
      <Icon aria-hidden className={`mt-0.5 size-4 shrink-0 ${check.ok ? "text-accent" : "text-danger"}`} />
      <span>
        <span className="font-medium">{check.ok ? okLabel : "Atenção"}:</span> <span className="text-muted">{check.detail}</span>
      </span>
    </p>
  );
}

function SecretRow({ secret, onChanged }: { secret: SecretStatus; onChanged: () => void }) {
  const [value, setValue] = useState("");
  const [editing, setEditing] = useState(false);
  const { busy, error, run } = useAction();

  async function save() {
    const done = await run(() => put(`/api/settings/secrets/${secret.key}`, { value }));
    if (done) {
      setValue("");
      setEditing(false);
      onChanged();
    }
  }

  async function clear() {
    if (await run(() => post(`/api/settings/secrets/${secret.key}/clear`))) onChanged();
  }

  return (
    <li className="px-4 py-3.5">
      <div className="flex flex-wrap items-center gap-3">
        <div className="min-w-0 flex-1">
          <p className="font-medium">{secret.label}</p>
          <p className="tnum text-sm text-muted">
            {secret.set ? `Salva, termina em ${secret.hint.replace("…", "")}. Atualizada em ${formatWhen(secret.updated_at)}.` : "Não configurada."}
          </p>
        </div>
        {editing ? null : (
          <>
            <Button onClick={() => setEditing(true)}>{secret.set ? "Trocar" : "Configurar"}</Button>
            {secret.set ? (
              <Button variant="ghost" loading={busy} onClick={clear}>
                Apagar
              </Button>
            ) : null}
          </>
        )}
      </div>
      {editing ? (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <input
            type="password"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            autoComplete="off"
            autoFocus
            placeholder="Cole o valor aqui"
            aria-label={secret.label}
            className={`${field} min-w-60 flex-1 font-mono`}
          />
          <Button variant="primary" loading={busy} disabled={value.trim().length < 8} onClick={save}>
            Salvar
          </Button>
          <Button variant="ghost" disabled={busy} onClick={() => { setEditing(false); setValue(""); }}>
            Cancelar
          </Button>
        </div>
      ) : null}
      {error ? (
        <div className="mt-3">
          <ErrorNote message={error} />
        </div>
      ) : null}
    </li>
  );
}

function Accounts({ session }: { session: Session }) {
  const { data, mutate } = useSWR<Account[]>("/api/settings/accounts", fetcher);
  const connect = useAction();

  async function connectWithInstagram() {
    const result = await connect.run(() => fetcher<{ url: string }>("/api/settings/accounts/connect-url"));
    if (result) window.location.assign(result.url); // sai para o Instagram; a volta cai em /settings/connect
  }
  const [token, setToken] = useState("");
  const [adding, setAdding] = useState(false);
  const { busy, error, run } = useAction();

  async function add() {
    if (await run(() => post<Account>("/api/settings/accounts", { token }))) {
      setToken("");
      setAdding(false);
      void mutate();
    }
  }

  async function remove(id: number) {
    if (await run(() => post(`/api/settings/accounts/${id}/remove`))) void mutate();
  }

  return (
    <>
      {data ? (
        data.length ? (
          <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
            {data.map((account) => (
              <li key={account.id} className="flex flex-wrap items-center gap-3 px-4 py-3.5">
                <div className="min-w-0 flex-1">
                  <p className="font-medium">{account.username ? `@${account.username}` : `Conta ${account.ig_user_id}`}</p>
                  <p className="tnum text-sm text-muted">
                    ID {account.ig_user_id}
                    {account.token_expires_at
                      ? ` · acesso válido até ${formatWhen(account.token_expires_at)}, renovado automaticamente`
                      : " · conectada por token colado, sem renovação automática"}
                  </p>
                </div>
                {account.id === session.account?.id ? <Badge tone="ok">Em uso</Badge> : <Badge>Conectada</Badge>}
                <Button variant="ghost" disabled={busy} onClick={() => remove(account.id)}>
                  Desconectar
                </Button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="rounded-xl border border-dashed border-line-strong px-4 py-6 text-sm text-muted">
            Nenhuma conta conectada. Sem conta, a organização não recebe comentários nem mensagens e não publica.
          </p>
        )
      ) : (
        <Skeleton className="h-16 w-full" />
      )}
      {adding ? (
        <div className="space-y-2">
          <label className="block">
            <span className="mb-1.5 block text-sm font-medium">Token de acesso da conta</span>
            <input type="password" value={token} onChange={(e) => setToken(e.target.value)} autoComplete="off" autoFocus className={`${field} font-mono`} />
            <span className="mt-1 block text-xs text-muted">
              Gerado no painel do app na Meta (API do Instagram com login do Instagram). O token é conferido na Meta e guardado cifrado.
            </span>
          </label>
          <div className="flex gap-2">
            <Button variant="primary" loading={busy} disabled={token.trim().length < 20} onClick={add}>
              Conectar conta
            </Button>
            <Button variant="ghost" disabled={busy} onClick={() => setAdding(false)}>
              Cancelar
            </Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button variant="primary" loading={connect.busy} onClick={connectWithInstagram}>
            Conectar com o Instagram
          </Button>
          <Button onClick={() => setAdding(true)}>Conectar por token</Button>
        </div>
      )}
      {error ? <ErrorNote message={error} /> : null}
      {connect.error ? <ErrorNote message={connect.error} /> : null}
      <p className="text-xs text-muted">
        Cada conta tem caixa de entrada, agentes e posts próprios. Troque a conta em uso no menu lateral.
      </p>
    </>
  );
}

function Members({ session }: { session: Session }) {
  const { data, mutate } = useSWR<Member[]>("/api/settings/members", fetcher);
  const [form, setForm] = useState({ name: "", email: "", role: "editor" as Role, password: "" });
  const [adding, setAdding] = useState(false);
  const { busy, error, run } = useAction();
  const roles: Role[] = session.role === "owner" ? ["viewer", "editor", "admin", "owner"] : ["viewer", "editor", "admin"];

  async function add() {
    if (await run(() => post<Member>("/api/settings/members", form))) {
      setForm({ name: "", email: "", role: "editor", password: "" });
      setAdding(false);
      void mutate();
    }
  }

  async function remove(id: number) {
    if (await run(() => post(`/api/settings/members/${id}/remove`))) void mutate();
  }

  return (
    <>
      {data ? (
        <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
          {data.map((member) => (
            <li key={member.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium">{member.name}</p>
                <p className="truncate text-sm text-muted">{member.email}</p>
              </div>
              <Badge tone={member.role === "owner" ? "ok" : "neutral"}>{ROLE_LABELS[member.role]}</Badge>
              {member.id === session.user.id ? (
                <span className="w-24 text-right text-sm text-muted">você</span>
              ) : (
                <Button variant="ghost" className="w-24" disabled={busy} onClick={() => remove(member.id)}>
                  Remover
                </Button>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <Skeleton className="h-16 w-full" />
      )}
      {adding ? (
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="mb-1.5 block text-sm font-medium">Nome</span>
            <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className={field} />
          </label>
          <label className="block">
            <span className="mb-1.5 block text-sm font-medium">E-mail</span>
            <input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} className={field} />
          </label>
          <label className="block">
            <span className="mb-1.5 block text-sm font-medium">Papel</span>
            <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as Role })} className={field}>
              {roles.map((role) => (
                <option key={role} value={role}>
                  {ROLE_LABELS[role]}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="mb-1.5 block text-sm font-medium">Senha provisória</span>
            <input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} autoComplete="new-password" className={field} />
            <span className="mt-1 block text-xs text-muted">Pelo menos 12 caracteres. Vale só para contas novas; passe para a pessoa por um canal seguro.</span>
          </label>
          <div className="flex gap-2 sm:col-span-2">
            <Button variant="primary" loading={busy} disabled={!form.email.includes("@") || !form.name.trim() || form.password.length < 12} onClick={add}>
              Incluir membro
            </Button>
            <Button variant="ghost" disabled={busy} onClick={() => setAdding(false)}>
              Cancelar
            </Button>
          </div>
        </div>
      ) : (
        <Button onClick={() => setAdding(true)}>Incluir membro</Button>
      )}
      {error ? <ErrorNote message={error} /> : null}
      <p className="text-xs text-muted">
        Leitor só consulta. Editor responde, publica e gerencia agentes. Administrador também acessa esta tela. Dono pode nomear outros donos.
      </p>
    </>
  );
}

function Audit() {
  const { data } = useSWR<AuditEntry[]>("/api/settings/audit?limit=50", fetcher, { refreshInterval: 30_000 });
  if (!data) return <Skeleton className="h-24 w-full" />;
  if (data.length === 0) return <p className="text-sm text-muted">Nenhuma ação registrada ainda.</p>;
  return (
    <ul className="divide-y divide-line rounded-xl border border-line bg-surface text-sm">
      {data.map((entry) => (
        <li key={entry.id} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 px-4 py-2.5">
          <span className="tnum w-28 shrink-0 text-xs text-muted">{formatWhen(entry.created_at)}</span>
          <span className="font-medium">{ACTIONS[entry.action] ?? entry.action}</span>
          <span className="min-w-0 flex-1 break-words text-muted">{entry.detail}</span>
          <span className="text-xs text-muted">{entry.user_email || "sistema"}</span>
        </li>
      ))}
    </ul>
  );
}

export default function SettingsPage() {
  const { data: session } = useSWR<Session>("/api/auth/me", fetcher, { revalidateOnFocus: false });
  const { data: settings, error, mutate } = useSWR<OrgSettings>("/api/settings", fetcher);
  const [name, setName] = useState<string | null>(null);
  const rename = useAction();

  const currentName = name ?? settings?.organization.name ?? "";

  async function saveName() {
    if (await rename.run(() => put("/api/settings/organization", { name: currentName }))) {
      setName(null);
      void mutate();
      window.location.reload(); // o nome aparece na navegação
    }
  }

  return (
    <>
      <PageHeader title="Administração" description="Configurações da organização. Chaves e tokens ficam cifrados e nunca são mostrados de volta: só dá para trocar ou apagar." />
      {error ? <ErrorNote message={error.message} onRetry={() => mutate()} /> : null}

      {settings && session ? (
        <div>
          <Section id="org" title="Organização" description="O nome aparece na navegação para todos os membros.">
            <div className="flex flex-wrap items-end gap-2">
              <label className="block min-w-60 flex-1">
                <span className="mb-1.5 block text-sm font-medium">Nome</span>
                <input value={currentName} maxLength={80} onChange={(e) => setName(e.target.value)} className={field} />
              </label>
              <Button loading={rename.busy} disabled={name === null || currentName.trim().length < 2 || currentName === settings.organization.name} onClick={saveName}>
                Salvar nome
              </Button>
            </div>
            {rename.error ? <ErrorNote message={rename.error} /> : null}
          </Section>

          <Section id="accounts" title="Contas do Instagram" description="Perfis profissionais que esta organização opera. Os webhooks de cada conta chegam só para a organização que a conectou.">
            <Accounts session={session} />
          </Section>

          <Section id="ai" title="Inteligência artificial" description="Credencial usada nos rascunhos, na geração de posts e pelos agentes desta organização.">
            <StatusLine check={settings.ai} okLabel="IA disponível" />
            {settings.encryption.ok ? null : <StatusLine check={settings.encryption} okLabel="Cifra" />}
            <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
              {settings.secrets.map((secret) => (
                <SecretRow key={secret.key} secret={secret} onChanged={() => mutate()} />
              ))}
            </ul>
            <p className="text-xs text-muted">Se as duas estiverem configuradas, a chave de API tem precedência.</p>
          </Section>

          <Section id="members" title="Membros" description="Quem acessa esta organização e o que cada pessoa pode fazer.">
            <Members session={session} />
          </Section>

          <Section id="audit" title="Auditoria" description="Ações que publicam, enviam ou mudam configurações, com quem fez e quando.">
            <Audit />
          </Section>
        </div>
      ) : error ? null : (
        <div className="space-y-4">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-40 w-full" />
        </div>
      )}
    </>
  );
}
