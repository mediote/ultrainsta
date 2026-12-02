"use client";

import { ArrowLeft, ExternalLink, Send, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import useSWR, { useSWRConfig } from "swr";

import { AiAssist } from "@/components/ai-assist";
import { SlideEditor } from "@/components/slide-editor";
import { Badge, Button, ErrorNote, PageHeader, Skeleton } from "@/components/ui";
import { ApiError, fetcher, formatWhen, post as postJson, put, type Post } from "@/lib/api";

const HOOK_LIMIT = 125;
const CAPTION_LIMIT = 2200;

function Slides({ post, version }: { post: Post; version: number }) {
  if (post.slides.length === 0) {
    return (
      <p className="rounded-xl border border-dashed border-line-strong p-6 text-sm text-muted">
        As imagens deste post ainda não foram geradas. {post.content ? "Use o botão “Gerar imagens” abaixo." : "Rode o build.py do post."}
      </p>
    );
  }
  return (
    <ol aria-label="Slides, na ordem de publicação" className="flex snap-x gap-3 overflow-x-auto pb-3">
      {post.slides.map((slide, index) => (
        <li key={slide} className="shrink-0 snap-start">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={`/api/posts/${post.name}/slides/${slide}?v=${version}`}
            alt={`Slide ${index + 1} de ${post.slides.length}`}
            width={1080}
            height={1350}
            loading={index > 1 ? "lazy" : undefined}
            className="h-auto w-64 rounded-xl border border-line"
          />
        </li>
      ))}
    </ol>
  );
}

function Editor({ post, onSaved }: { post: Post; onSaved: (post: Post) => void }) {
  const [text, setText] = useState(post.caption);
  const [saving, setSaving] = useState(false);
  const [confirm, setConfirm] = useState<string | null>(null);
  const [publishing, setPublishing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const trimmed = text.trim();
  const dirty = trimmed !== post.caption;
  const hook = trimmed.split("\n")[0] ?? "";
  const over = trimmed.length > CAPTION_LIMIT;

  async function save() {
    setSaving(true);
    setError(null);
    try {
      onSaved(await put<Post>(`/api/posts/${post.name}/caption`, { text: trimmed }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Não consegui salvar a legenda.");
    } finally {
      setSaving(false);
    }
  }

  async function publish() {
    setPublishing(true);
    setError(null);
    try {
      onSaved(await postJson<Post>(`/api/posts/${post.name}/publish`, { confirm: post.name }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "A publicação falhou.");
    } finally {
      setPublishing(false);
      setConfirm(null);
    }
  }

  return (
    <div className="space-y-3">
      <AiAssist kind="caption" post={post.name} hasText={trimmed.length > 0} onText={setText} />

      <div>
        <label htmlFor="caption" className="mb-1.5 block text-sm font-medium">
          Legenda
        </label>
        <textarea
          id="caption"
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={14}
          className="block w-full resize-y rounded-xl border border-line-strong bg-surface px-3.5 py-3 leading-relaxed"
        />
        <div className="tnum mt-1 flex flex-wrap justify-between gap-x-4 text-xs">
          <span className={hook.length > HOOK_LIMIT ? "font-medium text-warn" : "text-muted"}>
            Primeira linha: {hook.length} de {HOOK_LIMIT} antes do &ldquo;mais&rdquo;
          </span>
          <span className={over ? "font-medium text-danger" : "text-muted"}>
            {trimmed.length} de {CAPTION_LIMIT} caracteres
          </span>
        </div>
      </div>

      {error ? <ErrorNote message={error} /> : null}

      {confirm === null ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={save} loading={saving} disabled={!dirty || over}>
            Salvar legenda
          </Button>
          <Button variant="primary" disabled={dirty || over || !trimmed || post.slides.length < 2} onClick={() => setConfirm("")}>
            Publicar no Instagram
          </Button>
          {dirty ? <span className="text-sm text-muted">Salve a legenda antes de publicar.</span> : null}
        </div>
      ) : (
        <form
          aria-label="Confirmar publicação"
          className="rounded-xl bg-warn-soft p-3.5"
          onSubmit={(e) => {
            e.preventDefault();
            if (confirm === post.name) void publish();
          }}
        >
          <p className="text-sm font-medium text-warn">
            Isto publica o carrossel de {post.slides.length} slides em @ultra_intelligence, visível para todos. Uma legenda publicada só muda pelo aplicativo.
          </p>
          <label htmlFor="confirm" className="mt-3 block text-sm">
            Para confirmar, digite o nome do post: <span className="font-mono text-xs">{post.name}</span>
          </label>
          <input
            id="confirm"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            autoComplete="off"
            autoFocus
            disabled={publishing}
            className="mt-1.5 h-9 w-full max-w-md rounded-lg border border-line-strong bg-surface px-2.5 font-mono text-sm"
          />
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Button type="submit" variant="primary" loading={publishing} disabled={confirm !== post.name}>
              <Send aria-hidden className="size-4" />
              Publicar agora
            </Button>
            <Button variant="ghost" disabled={publishing} onClick={() => setConfirm(null)}>
              Cancelar
            </Button>
            {publishing ? <span className="text-sm text-warn">Enviando imagens à Meta. Leva cerca de um minuto; não feche a página.</span> : null}
          </div>
        </form>
      )}
    </div>
  );
}

function FactCheck({ items }: { items: string[] }) {
  if (items.length === 0) return null;
  return (
    <section aria-labelledby="fact-check" className="max-w-3xl rounded-xl bg-warn-soft p-4">
      <h2 id="fact-check" className="text-sm font-semibold text-warn">
        Confira antes de publicar
      </h2>
      <p className="mt-1 text-sm text-warn">
        A IA escreveu este post sem consultar a internet. Ela mesma marcou estes pontos como passíveis de erro ou de estarem desatualizados:
      </p>
      <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </section>
  );
}

function DeleteDraft({ post }: { post: Post }) {
  const router = useRouter();
  const { mutate } = useSWRConfig();
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function remove() {
    setBusy(true);
    setError(null);
    try {
      await postJson(`/api/posts/${post.name}/delete`, { confirm: post.name });
      await mutate("/api/posts");
      router.push("/posts");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Não consegui apagar o rascunho.");
      setBusy(false);
    }
  }

  return (
    <section className="max-w-3xl border-t border-line pt-5">
      {error ? <ErrorNote message={error} /> : null}
      {confirming ? (
        <div role="group" aria-label="Confirmar exclusão" className="flex flex-wrap items-center gap-2">
          <p className="text-sm">Apagar este rascunho, com slides e legenda? Não dá para desfazer.</p>
          <Button variant="danger" loading={busy} onClick={remove}>
            Apagar rascunho
          </Button>
          <Button variant="ghost" disabled={busy} onClick={() => setConfirming(false)}>
            Manter
          </Button>
        </div>
      ) : (
        <Button variant="ghost" onClick={() => setConfirming(true)}>
          <Trash2 aria-hidden className="size-4" />
          Apagar rascunho
        </Button>
      )}
    </section>
  );
}

export default function PostPage() {
  const { name } = useParams<{ name: string }>();
  const { data: post, error, mutate } = useSWR<Post>(`/api/posts/${name}`, fetcher, { revalidateOnFocus: false });
  // Muda a cada regeneração para o navegador não mostrar as imagens antigas do cache.
  const [version, setVersion] = useState(0);

  return (
    <>
      <Link href="/posts" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted hover:text-ink">
        <ArrowLeft aria-hidden className="size-4" />
        Todos os posts
      </Link>
      <PageHeader
        title={name}
        actions={post ? post.published ? <Badge tone="ok">Publicado</Badge> : <Badge tone="warn">Rascunho</Badge> : null}
      />

      {error ? <ErrorNote message={error.message} onRetry={() => mutate()} /> : null}

      {post ? (
        <div className="space-y-6">
          <Slides post={post} version={version} />
          {post.published ? (
            <section className="max-w-[72ch] space-y-3">
              <p className="text-sm text-muted">
                Publicado em <span className="tnum">{formatWhen(post.published.published_at)}</span>.{" "}
                {post.published.permalink ? (
                  <a href={post.published.permalink} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium text-accent underline">
                    Ver no Instagram
                    <ExternalLink aria-hidden className="size-3.5" />
                  </a>
                ) : null}
              </p>
              <h2 className="text-sm font-semibold">Legenda publicada</h2>
              <p className="whitespace-pre-wrap rounded-xl border border-line bg-surface px-4 py-3.5 leading-relaxed">{post.caption}</p>
            </section>
          ) : (
            <>
              <FactCheck items={post.fact_check} />
              {post.content ? (
                <section aria-labelledby="slide-text" className="max-w-3xl">
                  <h2 id="slide-text" className="mb-3 text-sm font-semibold">
                    Texto dos slides
                  </h2>
                  <SlideEditor
                    key={`${post.name}-${version}`}
                    post={post}
                    onSaved={(next) => {
                      setVersion((v) => v + 1);
                      void mutate(next, { revalidate: false });
                    }}
                  />
                </section>
              ) : null}
              <section aria-labelledby="caption-title" className="max-w-3xl">
                <h2 id="caption-title" className="mb-3 text-sm font-semibold">
                  Legenda e publicação
                </h2>
                <Editor key={`${post.name}-${version}`} post={post} onSaved={(next) => mutate(next, { revalidate: false })} />
              </section>
              <DeleteDraft post={post} />
            </>
          )}
        </div>
      ) : error ? null : (
        <div className="space-y-4">
          <Skeleton className="h-80 w-full" />
          <Skeleton className="h-48 w-full max-w-3xl" />
        </div>
      )}
    </>
  );
}
