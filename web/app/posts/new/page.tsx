"use client";

import { ArrowLeft, Sparkles } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useSWRConfig } from "swr";

import { AiControls, useAiSelection } from "@/components/ai-assist";
import { Button, ErrorNote, PageHeader } from "@/components/ui";
import { ApiError, post as postJson, type Post } from "@/lib/api";

const POINT_OPTIONS = [3, 4, 5, 6, 7, 8];

export default function NewPostPage() {
  const router = useRouter();
  const { mutate } = useSWRConfig();
  const selection = useAiSelection();
  const [topic, setTopic] = useState("");
  const [points, setPoints] = useState(5);
  const [instruction, setInstruction] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ready = topic.trim().length >= 8 && selection.available && Boolean(selection.model);

  async function generate(event: React.FormEvent) {
    event.preventDefault();
    if (!ready || busy) return;
    setBusy(true);
    setError(null);
    try {
      const created = await postJson<Post>("/api/posts/generate", {
        topic: topic.trim(),
        points,
        model: selection.model,
        skills: selection.skills,
        instruction,
      });
      await mutate("/api/posts");
      router.push(`/posts/${created.name}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Não consegui gerar o post.");
      setBusy(false);
    }
  }

  return (
    <>
      <Link href="/posts" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted hover:text-ink">
        <ArrowLeft aria-hidden className="size-4" />
        Todos os posts
      </Link>
      <PageHeader
        title="Novo post"
        description="Descreva o tema. A IA escreve os slides e a legenda e o painel gera as imagens. O resultado é um rascunho: você revisa, corrige e só então publica."
      />

      <form onSubmit={generate} className="max-w-2xl space-y-5">
        <div>
          <label htmlFor="topic" className="mb-1.5 block text-sm font-medium">
            Tema do carrossel
          </label>
          <textarea
            id="topic"
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            rows={5}
            maxLength={1500}
            disabled={busy}
            placeholder="Ex.: o que registrar de um agente de IA na Azure para conseguir investigar um incidente. Público: quem aprova o deploy."
            className="block w-full resize-y rounded-xl border border-line-strong bg-surface px-3.5 py-3 leading-relaxed placeholder:text-muted"
          />
          <p className="mt-1 text-xs text-muted">
            Quanto mais específico, melhor: público, ângulo e os pontos que não podem faltar. Fatos e números que você fornecer aqui serão usados.
          </p>
        </div>

        <div className="flex flex-wrap items-end gap-x-5 gap-y-3">
          <div>
            <label htmlFor="points" className="mb-1.5 block text-sm font-medium">
              Pontos
            </label>
            <select
              id="points"
              value={points}
              disabled={busy}
              onChange={(e) => setPoints(Number(e.target.value))}
              className="h-9 rounded-lg border border-line-strong bg-surface px-2.5 text-sm"
            >
              {POINT_OPTIONS.map((n) => (
                <option key={n} value={n}>
                  {n} pontos ({n + 2} slides)
                </option>
              ))}
            </select>
          </div>
          <div>
            <p className="mb-1.5 text-sm font-medium">Modelo e guias de estilo</p>
            <div className="flex flex-wrap items-center gap-2">
              <AiControls selection={selection} disabled={busy} id="new-post" />
            </div>
          </div>
        </div>

        <div>
          <label htmlFor="instruction" className="mb-1.5 block text-sm font-medium">
            Pedido adicional <span className="font-normal text-muted">(opcional)</span>
          </label>
          <input
            id="instruction"
            value={instruction}
            onChange={(e) => setInstruction(e.target.value)}
            maxLength={500}
            disabled={busy}
            placeholder="Tom mais direto, citar o Foundry Agent Service, terminar com pergunta…"
            className="h-9 w-full rounded-lg border border-line-strong bg-surface px-2.5 text-sm placeholder:text-muted"
          />
        </div>

        {error ? <ErrorNote message={error} /> : null}
        {selection.options && !selection.available ? (
          <ErrorNote message={`IA indisponível: ${selection.options.auth.detail}`} />
        ) : null}

        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" variant="primary" loading={busy} disabled={!ready}>
            {busy ? null : <Sparkles aria-hidden className="size-4" />}
            {busy ? "Gerando rascunho" : "Gerar rascunho"}
          </Button>
          <p className="text-sm text-muted" aria-live="polite">
            {busy
              ? "Escrevendo os slides e gerando as imagens. Leva de 30 segundos a 1 minuto; não feche a página."
              : "Nada é publicado nesta etapa."}
          </p>
        </div>
      </form>
    </>
  );
}
