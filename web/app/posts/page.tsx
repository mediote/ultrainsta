"use client";

import { ChevronRight, Plus } from "lucide-react";
import Link from "next/link";
import useSWR from "swr";

import { Badge, EmptyState, ErrorNote, PageHeader, SkeletonRows } from "@/components/ui";
import { fetcher, formatWhen, type Post } from "@/lib/api";

export default function PostsPage() {
  const { data, error, isLoading, mutate } = useSWR<Post[]>("/api/posts", fetcher);

  return (
    <>
      <PageHeader
        title="Posts"
        description="Rascunhos e posts publicados. Um rascunho só vai ao Instagram quando você o publica."
        actions={
          <Link
            href="/posts/new"
            className="inline-flex h-9 items-center gap-2 rounded-lg bg-accent px-3.5 text-sm font-medium text-accent-ink transition-colors duration-150 hover:bg-accent-hover"
          >
            <Plus aria-hidden className="size-4" />
            Novo post
          </Link>
        }
      />
      {error ? <ErrorNote message={error.message} onRetry={() => mutate()} /> : null}
      {isLoading ? (
        <SkeletonRows rows={3} />
      ) : data && data.length === 0 ? (
        <EmptyState title="Nenhum post preparado">
          Use &ldquo;Novo post&rdquo; para descrever um tema: a IA escreve os slides e a legenda, e o rascunho aparece aqui para você revisar.
        </EmptyState>
      ) : (
        <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-surface">
          {data?.map((post) => (
            <li key={post.name}>
              <Link href={`/posts/${post.name}`} className="flex items-center gap-4 px-4 py-3 transition-colors duration-150 hover:bg-panel">
                {post.slides[0] ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={`/api/posts/${post.name}/slides/${post.slides[0]}`}
                    alt=""
                    width={64}
                    height={80}
                    className="h-20 w-16 shrink-0 rounded-md border border-line object-cover"
                  />
                ) : (
                  <div className="h-20 w-16 shrink-0 rounded-md bg-panel" />
                )}
                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium">{post.name}</p>
                  <p className="line-clamp-1 text-sm text-muted">{post.caption.split("\n")[0] || "Sem legenda"}</p>
                  <p className="tnum mt-1 text-xs text-muted">
                    {post.slides.length === 0 ? "imagens ainda não geradas" : `${post.slides.length} slides`}
                    {post.published ? ` · publicado em ${formatWhen(post.published.published_at)}` : ""}
                  </p>
                </div>
                {post.published ? <Badge tone="ok">Publicado</Badge> : <Badge tone="warn">Rascunho</Badge>}
                <ChevronRight aria-hidden className="size-4 shrink-0 text-muted" />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
