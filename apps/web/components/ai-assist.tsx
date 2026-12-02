"use client";

import { ChevronDown, Sparkles, Square } from "lucide-react";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import useSWR from "swr";

import { ApiError, fetcher, streamDraft, type AIOptions, type DraftKind } from "@/lib/api";
import { Button, ErrorNote } from "./ui";

const PREFS_KEY = "insta-ai-prefs:v1";
const MAX_SKILLS = 4;

type Prefs = { model: string; skills: string[] };

function parsePrefs(raw: string | null): Prefs | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Partial<Prefs>;
    if (typeof parsed.model !== "string" || !Array.isArray(parsed.skills)) return null;
    return { model: parsed.model, skills: parsed.skills.filter((s): s is string => typeof s === "string") };
  } catch {
    return null;
  }
}

// As preferências moram no localStorage; useSyncExternalStore lê depois da hidratação
// e mantém em sincronia os painéis de IA abertos em outras abas.
const listeners = new Set<() => void>();

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

function readRaw(): string | null {
  try {
    return localStorage.getItem(PREFS_KEY);
  } catch {
    return null;
  }
}

function writePrefs(prefs: Prefs) {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
  } catch {
    // Sem armazenamento local: as escolhas não ficam lembradas.
  }
  listeners.forEach((listener) => listener());
}

/** Modelo e skills escolhidos, lembrados no navegador e compartilhados por todas as telas. */
export function useAiSelection() {
  const { data: options, error } = useSWR<AIOptions>("/api/ai/options", fetcher, { revalidateOnFocus: false });
  const rawPrefs = useSyncExternalStore(subscribe, readRaw, () => null);
  const prefs = useMemo(() => parsePrefs(rawPrefs), [rawPrefs]);
  const installed = useMemo(() => new Set(options?.skills.map((s) => s.id)), [options]);

  const model =
    prefs && options?.models.some((m) => m.id === prefs.model) ? prefs.model : (options?.default_model ?? "");
  const skills = (prefs ? prefs.skills : (options?.default_skills ?? [])).filter((id) => installed.has(id));

  return {
    options,
    error,
    model,
    skills,
    available: options ? options.auth.ok : false,
    setModel: (next: string) => writePrefs({ model: next, skills }),
    toggleSkill: (id: string) =>
      writePrefs({ model, skills: skills.includes(id) ? skills.filter((s) => s !== id) : [...skills, id] }),
  };
}

type Selection = ReturnType<typeof useAiSelection>;

/** Seletor de modelo e lista de skills, usados em qualquer formulário que chame a IA. */
export function AiControls({ selection, disabled, id }: { selection: Selection; disabled?: boolean; id: string }) {
  const { options, model, skills } = selection;
  const [filter, setFilter] = useState("");
  const query = filter.trim().toLowerCase();
  const visible = options
    ? options.skills.filter((s) => !query || s.id.toLowerCase().includes(query) || s.description.toLowerCase().includes(query))
    : [];

  return (
    <>
      <label className="sr-only" htmlFor={`ai-model-${id}`}>
        Modelo
      </label>
      <select
        id={`ai-model-${id}`}
        value={model}
        disabled={!options || disabled}
        onChange={(e) => selection.setModel(e.target.value)}
        className="h-9 rounded-lg border border-line-strong bg-surface px-2.5 text-sm"
      >
        {options ? null : <option value="">Carregando modelos…</option>}
        {options?.models.map((m) => (
          <option key={m.id} value={m.id} title={m.hint}>
            {m.label}
          </option>
        ))}
      </select>

      <details className="group relative">
        <summary className="flex h-9 cursor-pointer list-none items-center gap-1.5 rounded-lg border border-line-strong bg-surface px-2.5 text-sm [&::-webkit-details-marker]:hidden">
          Skills
          <span className="tnum rounded-full bg-panel px-1.5 text-xs text-muted">{skills.length}</span>
          <ChevronDown aria-hidden className="size-3.5 text-muted transition-transform duration-150 group-open:rotate-180" />
        </summary>
        <div className="absolute left-0 z-20 mt-1.5 w-[min(26rem,calc(100vw-2rem))] rounded-xl border border-line bg-surface p-2.5 shadow-[0_8px_24px_rgb(0_0_0/0.14)]">
          <input
            type="search"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="Filtrar skills instaladas"
            aria-label="Filtrar skills instaladas"
            className="mb-2 h-9 w-full rounded-lg border border-line-strong bg-surface px-2.5 text-sm placeholder:text-muted"
          />
          <ul className="max-h-64 space-y-0.5 overflow-y-auto">
            {visible.map((skill) => {
              const checked = skills.includes(skill.id);
              const blocked = !checked && skills.length >= MAX_SKILLS;
              return (
                <li key={skill.id}>
                  <label className={`flex gap-2.5 rounded-lg px-2 py-1.5 hover:bg-panel ${blocked ? "cursor-not-allowed opacity-50" : "cursor-pointer"}`}>
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={blocked || disabled}
                      onChange={() => selection.toggleSkill(skill.id)}
                      className="mt-1 size-4 shrink-0 accent-(--accent)"
                    />
                    <span className="min-w-0">
                      <span className="block text-sm font-medium">{skill.id}</span>
                      {skill.description ? <span className="line-clamp-2 text-xs text-muted">{skill.description}</span> : null}
                    </span>
                  </label>
                </li>
              );
            })}
            {options && visible.length === 0 ? <li className="px-2 py-3 text-sm text-muted">Nenhuma skill com esse nome.</li> : null}
          </ul>
          <p className="mt-2 border-t border-line pt-2 text-xs text-muted">
            Até {MAX_SKILLS} por rascunho. Entram como guia de estilo; a IA não usa ferramentas.
          </p>
        </div>
      </details>
    </>
  );
}

/**
 * Pede um rascunho à IA e entrega o texto, em streaming, ao campo do formulário.
 * Nunca envia nada ao Instagram: quem envia é o usuário, no botão do formulário.
 */
export function AiAssist({
  kind,
  eventId,
  post,
  hasText,
  onText,
}: {
  kind: DraftKind;
  eventId?: number;
  post?: string;
  hasText: boolean;
  onText: (text: string) => void;
}) {
  const selection = useAiSelection();
  const { options, model, skills } = selection;
  const [instruction, setInstruction] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => () => abortRef.current?.abort(), []);

  async function suggest() {
    if (!options || !model) return;
    const controller = new AbortController();
    abortRef.current = controller;
    setBusy(true);
    setError(null);
    let text = "";
    try {
      await streamDraft(
        { kind, event_id: eventId, post, model, skills, instruction },
        (delta) => {
          text += delta;
          onText(text);
        },
        controller.signal,
      );
    } catch (err) {
      if (!controller.signal.aborted) {
        setError(err instanceof ApiError ? err.message : "Falha ao gerar o rascunho.");
      }
    } finally {
      setBusy(false);
    }
  }

  if (selection.error) {
    return <ErrorNote message="Não consegui carregar as opções de IA. A API do painel está no ar?" />;
  }

  const loggedOut = options ? !options.auth.ok : false;

  return (
    <section aria-label="Rascunho com IA" className="rounded-xl bg-panel p-3">
      <div className="flex flex-wrap items-center gap-2">
        <AiControls selection={selection} disabled={busy} id={kind} />
        <input
          value={instruction}
          onChange={(e) => setInstruction(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !busy) void suggest();
          }}
          maxLength={500}
          placeholder="Pedido opcional: mais curto, tom mais técnico…"
          aria-label="Pedido opcional para a IA"
          className="h-9 min-w-40 flex-1 rounded-lg border border-line-strong bg-surface px-2.5 text-sm placeholder:text-muted"
        />
        {busy ? (
          <Button onClick={() => abortRef.current?.abort()}>
            <Square aria-hidden className="size-3.5" />
            Parar
          </Button>
        ) : (
          <Button variant="primary" onClick={suggest} disabled={!options || loggedOut}>
            <Sparkles aria-hidden className="size-4" />
            {hasText ? "Sugerir de novo" : "Sugerir"}
          </Button>
        )}
      </div>

      <p className="mt-2 text-xs text-muted" aria-live="polite">
        {busy
          ? "Escrevendo…"
          : loggedOut
            ? `IA indisponível: ${options?.auth.detail}`
            : options
              ? `Usa ${options.auth.detail}. A sugestão substitui o texto do campo; nada é enviado sem você confirmar.`
              : "Carregando opções de IA…"}
      </p>
      {error ? (
        <div className="mt-2">
          <ErrorNote message={error} />
        </div>
      ) : null}
    </section>
  );
}
