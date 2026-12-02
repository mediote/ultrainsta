"use client";

import { useState } from "react";

import { ApiError, put, type Post, type PostContent } from "@/lib/api";
import { Button, ErrorNote } from "./ui";

function Field({
  label,
  value,
  max,
  rows,
  onChange,
}: {
  label: string;
  value: string;
  max: number;
  rows?: number;
  onChange: (value: string) => void;
}) {
  const over = value.length > max;
  const shared = `block w-full rounded-lg border bg-surface px-2.5 text-sm ${over ? "border-danger" : "border-line-strong"}`;
  return (
    <label className="block">
      <span className="mb-1 flex items-baseline justify-between gap-2 text-xs">
        <span className="font-medium text-muted">{label}</span>
        <span className={`tnum ${over ? "font-medium text-danger" : "text-muted"}`}>
          {value.length}/{max}
        </span>
      </span>
      {rows ? (
        <textarea value={value} rows={rows} onChange={(e) => onChange(e.target.value)} className={`${shared} resize-y py-2 leading-relaxed`} />
      ) : (
        <input value={value} onChange={(e) => onChange(e.target.value)} className={`${shared} h-9`} />
      )}
    </label>
  );
}

function withinLimits(content: PostContent): boolean {
  const { cover, points, closing } = content;
  return (
    content.tag.trim().length >= 2 &&
    content.tag.length <= 30 &&
    cover.title.trim().length >= 3 &&
    cover.title.length <= 100 &&
    cover.subtitle.length <= 90 &&
    cover.teaser.length <= 90 &&
    points.every((p) => p.title.trim().length >= 2 && p.title.length <= 60 && p.text.trim().length >= 2 && p.text.length <= 240) &&
    closing.title.trim().length >= 2 &&
    closing.title.length <= 50 &&
    closing.cta.length <= 70 &&
    closing.items.every((item) => item.trim().length >= 1 && item.length <= 48)
  );
}

/** Edita o texto dos slides de um rascunho e pede ao servidor para gerar as imagens de novo. */
export function SlideEditor({ post, onSaved }: { post: Post; onSaved: (post: Post) => void }) {
  const [content, setContent] = useState<PostContent>(post.content as PostContent);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const dirty = JSON.stringify(content) !== JSON.stringify(post.content);
  const valid = withinLimits(content);
  const missingImages = post.slides.length === 0;

  function setPoint(index: number, patch: Partial<PostContent["points"][number]>) {
    setContent((c) => ({ ...c, points: c.points.map((p, i) => (i === index ? { ...p, ...patch } : p)) }));
  }

  async function save() {
    setBusy(true);
    setError(null);
    try {
      onSaved(await put<Post>(`/api/posts/${post.name}/content`, content));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Não consegui salvar os slides.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2">
        <fieldset className="space-y-3 rounded-xl border border-line bg-surface p-3.5 sm:col-span-2">
          <legend className="px-1 text-sm font-semibold">Capa</legend>
          <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_14rem]">
            <Field label="Título" value={content.cover.title} max={100} rows={2} onChange={(title) => setContent((c) => ({ ...c, cover: { ...c.cover, title } }))} />
            <Field label="Rótulo do topo" value={content.tag} max={30} onChange={(tag) => setContent((c) => ({ ...c, tag }))} />
          </div>
          <Field label="Subtítulo" value={content.cover.subtitle} max={90} onChange={(subtitle) => setContent((c) => ({ ...c, cover: { ...c.cover, subtitle } }))} />
          <Field label="Gancho" value={content.cover.teaser} max={90} onChange={(teaser) => setContent((c) => ({ ...c, cover: { ...c.cover, teaser } }))} />
        </fieldset>

        {content.points.map((point, index) => (
          <fieldset key={index} className="space-y-3 rounded-xl border border-line bg-surface p-3.5">
            <legend className="px-1 text-sm font-semibold">
              Ponto {index + 1} <span className="font-normal text-muted">(slide {index + 2})</span>
            </legend>
            <Field label="Título" value={point.title} max={60} onChange={(title) => setPoint(index, { title })} />
            <Field label="Texto" value={point.text} max={240} rows={4} onChange={(text) => setPoint(index, { text })} />
          </fieldset>
        ))}

        <fieldset className="space-y-3 rounded-xl border border-line bg-surface p-3.5 sm:col-span-2">
          <legend className="px-1 text-sm font-semibold">Fechamento</legend>
          <Field label="Título" value={content.closing.title} max={50} onChange={(title) => setContent((c) => ({ ...c, closing: { ...c.closing, title } }))} />
          <div className="grid gap-3 sm:grid-cols-2">
            {content.closing.items.map((item, index) => (
              <Field
                key={index}
                label={`Item ${index + 1}`}
                value={item}
                max={48}
                onChange={(value) =>
                  setContent((c) => ({ ...c, closing: { ...c.closing, items: c.closing.items.map((it, i) => (i === index ? value : it)) } }))
                }
              />
            ))}
          </div>
          <Field label="Pedido final" value={content.closing.cta} max={70} onChange={(cta) => setContent((c) => ({ ...c, closing: { ...c.closing, cta } }))} />
        </fieldset>
      </div>

      {error ? <ErrorNote message={error} /> : null}

      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={save} loading={busy} disabled={!valid || (!dirty && !missingImages)}>
          {busy ? "Gerando imagens" : missingImages && !dirty ? "Gerar imagens" : "Salvar e gerar imagens de novo"}
        </Button>
        <p className="text-sm text-muted" aria-live="polite">
          {busy
            ? "Leva alguns segundos por slide."
            : !valid
              ? "Há campos vazios ou acima do limite; texto maior quebra o layout do slide."
              : dirty
                ? "Alterações ainda não salvas."
                : "As imagens correspondem a este texto."}
        </p>
      </div>
    </div>
  );
}
