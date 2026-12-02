"use client";

import { CircleAlert, CircleCheck, Pause, Play, Plus } from "lucide-react";
import { useState } from "react";
import useSWR from "swr";

import { AiControls, useAiSelection } from "@/components/ai-assist";
import { OutcomeBadge, RunView } from "@/components/run-view";
import { Badge, Button, EmptyState, ErrorNote, PageHeader, SkeletonRows } from "@/components/ui";
import { ApiError, fetcher, post, put, type Agent, type AgentInput, type AgentsState, type Channel, type Check, type Run } from "@/lib/api";

const BLANK: AgentInput = {
  name: "",
  enabled: false,
  mode: "draft",
  channels: ["message"],
  model: "",
  instructions: "",
  skills: [],
  disclosure: "",
  max_per_user_hour: 5,
  max_per_day: 100,
};

const CHANNELS: { value: Channel; label: string; hint: string }[] = [
  { value: "message", label: "Mensagens diretas", hint: "conversa privada" },
  { value: "comment", label: "Comentários", hint: "a resposta fica pública no post" },
];

function StateItem({ label, check }: { label: string; check: Check }) {
  const Icon = check.ok ? CircleCheck : CircleAlert;
  return (
    <span className="inline-flex items-center gap-1.5 text-sm" title={check.detail}>
      <Icon aria-hidden className={`size-4 ${check.ok ? "text-accent" : "text-danger"}`} />
      <span className="font-medium">{label}</span>
      {check.ok ? null : <span className="text-muted">{check.detail}</span>}
    </span>
  );
}

function fieldClass(extra = "") {
  return `block w-full rounded-lg border border-line-strong bg-surface px-2.5 text-sm placeholder:text-muted ${extra}`;
}

function Editor({ agent, onDone }: { agent: Agent | null; onDone: () => void }) {
  const selection = useAiSelection();
  const [form, setForm] = useState<AgentInput>(agent ? pick(agent) : BLANK);
  const [busy, setBusy] = useState<"save" | "delete" | "test" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [sample, setSample] = useState("");
  const [sampleKind, setSampleKind] = useState<Channel>("message");
  const [result, setResult] = useState<Run | null>(null);

  // Agente novo herda o modelo e as skills que você usa nos rascunhos; depois de salvo, valem os dele.
  const model = form.model || selection.model;
  const skills = agent ? form.skills : form.skills.length ? form.skills : selection.skills;
  const controls = {
    ...selection,
    model,
    skills,
    setModel: (next: string) => setForm((f) => ({ ...f, model: next })),
    toggleSkill: (id: string) =>
      setForm((f) => {
        const current = agent || f.skills.length ? f.skills : selection.skills;
        return { ...f, skills: current.includes(id) ? current.filter((s) => s !== id) : [...current, id] };
      }),
  };
  const payload: AgentInput = { ...form, model, skills };
  const dirty = !agent || JSON.stringify(payload) !== JSON.stringify(pick(agent));
  const publicAuto = form.mode === "auto" && form.channels.includes("comment");

  function set<K extends keyof AgentInput>(key: K, value: AgentInput[K]) {
    setForm((f) => ({ ...f, [key]: value }));
  }

  async function run<T>(action: "save" | "delete" | "test", work: () => Promise<T>): Promise<T | undefined> {
    setBusy(action);
    setError(null);
    try {
      return await work();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Não consegui concluir a ação.");
    } finally {
      setBusy(null);
    }
  }

  async function save() {
    const saved = await run("save", () => (agent ? put<Agent>(`/api/agents/${agent.id}`, payload) : post<Agent>("/api/agents", payload)));
    if (saved) onDone();
  }

  async function remove() {
    if (!agent) return;
    const done = await run("delete", () => post(`/api/agents/${agent.id}/delete`));
    if (done) onDone();
  }

  async function test() {
    if (!agent) return;
    setResult(null);
    const tested = await run("test", () => post<Run>(`/api/agents/${agent.id}/test`, { text: sample, kind: sampleKind }));
    if (tested) setResult(tested);
  }

  return (
    <div className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_auto]">
        <label className="block">
          <span className="mb-1.5 block text-sm font-medium">Nome</span>
          <input value={form.name} maxLength={60} onChange={(e) => set("name", e.target.value)} placeholder="Atendimento" className={fieldClass("h-9")} />
        </label>
        <div>
          <p className="mb-1.5 text-sm font-medium">Modelo e guias de estilo</p>
          <div className="flex flex-wrap items-center gap-2">
            <AiControls selection={controls} id={`agent-${agent?.id ?? "new"}`} />
          </div>
        </div>
      </div>

      <label className="block">
        <span className="mb-1.5 block text-sm font-medium">Instruções do agente</span>
        <textarea
          value={form.instructions}
          maxLength={6000}
          rows={10}
          onChange={(e) => set("instructions", e.target.value)}
          placeholder={"Quem você é, para quem fala e em que tom.\nO que pode responder e o que deve passar para uma pessoa.\nFatos que pode citar (serviços, horários, links permitidos)."}
          className={fieldClass("resize-y py-2.5 leading-relaxed")}
        />
        <span className="mt-1 block text-xs text-muted">
          O agente só usa links que estiverem escritos aqui. O que não souber, ele passa para você em vez de inventar.
        </span>
      </label>

      <div className="grid gap-5 sm:grid-cols-2">
        <fieldset>
          <legend className="mb-1.5 text-sm font-medium">Onde atua</legend>
          <div className="space-y-1.5">
            {CHANNELS.map(({ value, label, hint }) => (
              <label key={value} className="flex items-start gap-2.5 text-sm">
                <input
                  type="checkbox"
                  checked={form.channels.includes(value)}
                  onChange={(e) => set("channels", e.target.checked ? [...form.channels, value] : form.channels.filter((c) => c !== value))}
                  className="mt-0.5 size-4 accent-(--accent)"
                />
                <span>
                  {label} <span className="text-muted">({hint})</span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>

        <fieldset>
          <legend className="mb-1.5 text-sm font-medium">O que faz com a resposta</legend>
          <div className="space-y-1.5">
            {(
              [
                ["draft", "Só rascunha", "o texto fica na caixa de entrada esperando você"],
                ["auto", "Responde sozinho", "envia na hora, sem revisão"],
              ] as const
            ).map(([value, label, hint]) => (
              <label key={value} className="flex items-start gap-2.5 text-sm">
                <input type="radio" name={`mode-${agent?.id ?? "new"}`} checked={form.mode === value} onChange={() => set("mode", value)} className="mt-0.5 size-4 accent-(--accent)" />
                <span>
                  {label} <span className="text-muted">({hint})</span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>
      </div>

      {publicAuto ? (
        <p className="rounded-xl bg-warn-soft px-3.5 py-3 text-sm text-warn">
          Com esta combinação o agente publica respostas em comentários, visíveis para todos, sem revisão. Teste bastante antes de ativar.
        </p>
      ) : null}

      <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_9rem_9rem]">
        <label className="block">
          <span className="mb-1.5 block text-sm font-medium">
            Aviso no primeiro contato <span className="font-normal text-muted">(opcional)</span>
          </span>
          <input value={form.disclosure} maxLength={200} onChange={(e) => set("disclosure", e.target.value)} placeholder="Sou o assistente virtual da Ultra Intelligence." className={fieldClass("h-9")} />
        </label>
        <label className="block">
          <span className="mb-1.5 block text-sm font-medium">Por pessoa, por hora</span>
          <input type="number" min={1} max={60} value={form.max_per_user_hour} onChange={(e) => set("max_per_user_hour", Number(e.target.value))} className={fieldClass("tnum h-9")} />
        </label>
        <label className="block">
          <span className="mb-1.5 block text-sm font-medium">Total por dia</span>
          <input type="number" min={1} max={2000} value={form.max_per_day} onChange={(e) => set("max_per_day", Number(e.target.value))} className={fieldClass("tnum h-9")} />
        </label>
      </div>

      <label className="flex items-start gap-2.5 text-sm">
        <input type="checkbox" checked={form.enabled} onChange={(e) => set("enabled", e.target.checked)} className="mt-0.5 size-4 accent-(--accent)" />
        <span>
          <span className="font-medium">Ativo</span>{" "}
          <span className="text-muted">
            (passa a tratar mensagens novas assim que você salvar; as que já estavam na caixa de entrada há mais de 15 minutos não são tocadas)
          </span>
        </span>
      </label>

      {error ? <ErrorNote message={error} /> : null}

      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" loading={busy === "save"} disabled={busy !== null || !dirty || form.name.trim().length < 2 || form.channels.length === 0} onClick={save}>
          {agent ? "Salvar alterações" : "Criar agente"}
        </Button>
        <Button variant="ghost" disabled={busy !== null} onClick={onDone}>
          Fechar
        </Button>
        {agent ? (
          confirmDelete ? (
            <span className="ml-auto flex flex-wrap items-center gap-2 text-sm">
              Apagar este agente? O histórico de execuções fica.
              <Button variant="danger" loading={busy === "delete"} onClick={remove}>
                Apagar
              </Button>
              <Button variant="ghost" onClick={() => setConfirmDelete(false)}>
                Manter
              </Button>
            </span>
          ) : (
            <Button variant="ghost" className="ml-auto" disabled={busy !== null} onClick={() => setConfirmDelete(true)}>
              Apagar agente
            </Button>
          )
        ) : null}
      </div>

      {agent ? (
        <section aria-labelledby={`test-${agent.id}`} className="border-t border-line pt-5">
          <h3 id={`test-${agent.id}`} className="text-sm font-semibold">
            Testar sem enviar
          </h3>
          <p className="mt-1 text-sm text-muted">
            Escreva uma mensagem como se fosse um seguidor. O agente roda por inteiro, mas nada vai para o Instagram.
            {dirty ? " O teste usa a versão salva: salve antes para testar as alterações." : ""}
          </p>
          <div className="mt-3 flex flex-wrap items-start gap-2">
            <textarea
              value={sample}
              rows={2}
              maxLength={2000}
              onChange={(e) => setSample(e.target.value)}
              placeholder="Oi! Vocês fazem consultoria para colocar agentes em produção?"
              aria-label="Mensagem de exemplo"
              className={fieldClass("min-w-60 flex-1 resize-y py-2")}
            />
            <select value={sampleKind} onChange={(e) => setSampleKind(e.target.value as Channel)} aria-label="Canal do teste" className="h-9 rounded-lg border border-line-strong bg-surface px-2.5 text-sm">
              <option value="message">Mensagem direta</option>
              <option value="comment">Comentário</option>
            </select>
            <Button loading={busy === "test"} disabled={busy !== null || !sample.trim()} onClick={test}>
              {busy === "test" ? "Rodando" : "Testar"}
            </Button>
          </div>
          {result ? (
            <div className="mt-4 rounded-xl bg-panel p-4">
              <p className="mb-3 flex items-center gap-2 text-sm font-medium">
                Resultado do teste <OutcomeBadge run={result} />
              </p>
              <RunView run={result} />
            </div>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}

function pick(agent: Agent): AgentInput {
  const { name, enabled, mode, channels, model, instructions, skills, disclosure, max_per_user_hour, max_per_day } = agent;
  return { name, enabled, mode, channels, model, instructions, skills, disclosure, max_per_user_hour, max_per_day };
}

export default function AgentsPage() {
  const { data: agents, error, isLoading, mutate } = useSWR<Agent[]>("/api/agents", fetcher);
  const { data: state, mutate: mutateState } = useSWR<AgentsState>("/api/agents/state", fetcher, { refreshInterval: 15_000 });
  const [open, setOpen] = useState<number | "new" | null>(null);
  const [pausing, setPausing] = useState(false);

  async function togglePause() {
    if (!state) return;
    setPausing(true);
    try {
      await mutateState(post<AgentsState>("/api/agents/pause", { paused: !state.paused }), { revalidate: false });
    } finally {
      setPausing(false);
    }
  }

  function close() {
    setOpen(null);
    void mutate();
  }

  return (
    <>
      <PageHeader
        title="Agentes"
        description="Cada agente tem instruções próprias e trata os comentários ou mensagens que chegam. Tudo o que ele faz fica registrado em Atividade e no Langfuse."
        actions={
          <div className="flex flex-wrap gap-2">
            <Button onClick={togglePause} loading={pausing} disabled={!state}>
              {state?.paused ? <Play aria-hidden className="size-4" /> : <Pause aria-hidden className="size-4" />}
              {state?.paused ? "Retomar agentes" : "Pausar todos"}
            </Button>
            <Button variant="primary" onClick={() => setOpen("new")} disabled={open === "new"}>
              <Plus aria-hidden className="size-4" />
              Novo agente
            </Button>
          </div>
        }
      />

      {state ? (
        <div className={`mb-6 flex flex-wrap items-center gap-x-6 gap-y-2 rounded-xl px-4 py-3 ${state.paused ? "bg-warn-soft" : "bg-panel"}`}>
          {state.paused ? <span className="text-sm font-medium text-warn">Pausado: nenhum agente responde nem rascunha.</span> : null}
          <StateItem label="Worker" check={state.worker} />
          <StateItem label="IA" check={state.ai} />
          <StateItem label="Langfuse" check={state.langfuse} />
        </div>
      ) : null}

      {error ? <ErrorNote message={error.message} onRetry={() => mutate()} /> : null}

      {open === "new" ? (
        <section aria-label="Novo agente" className="mb-6 rounded-xl border border-line bg-surface p-5">
          <h2 className="mb-4 font-semibold">Novo agente</h2>
          <Editor agent={null} onDone={close} />
        </section>
      ) : null}

      {isLoading ? (
        <SkeletonRows rows={2} />
      ) : agents && agents.length === 0 && open !== "new" ? (
        <EmptyState title="Nenhum agente criado">
          Crie um agente, escreva as instruções e use &ldquo;Testar sem enviar&rdquo; para ver como ele responde. Ele nasce desativado e em modo rascunho.
        </EmptyState>
      ) : (
        <ul className="space-y-3">
          {agents?.map((agent) => (
            <li key={agent.id} className="rounded-xl border border-line bg-surface">
              <button
                type="button"
                onClick={() => setOpen(open === agent.id ? null : agent.id)}
                aria-expanded={open === agent.id}
                className="flex w-full flex-wrap items-center gap-3 rounded-xl px-5 py-4 text-left transition-colors duration-150 hover:bg-panel"
              >
                <span className="min-w-0 flex-1">
                  <span className="block font-medium">{agent.name}</span>
                  <span className="block text-sm text-muted">
                    {agent.channels.map((c) => (c === "message" ? "mensagens diretas" : "comentários")).join(" e ")} ·{" "}
                    {agent.mode === "auto" ? "responde sozinho" : "só rascunha"}
                  </span>
                </span>
                {agent.enabled ? <Badge tone="ok">Ativo</Badge> : <Badge>Desativado</Badge>}
              </button>
              {open === agent.id ? (
                <div className="border-t border-line p-5">
                  <Editor key={agent.updated_at} agent={agent} onDone={close} />
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
