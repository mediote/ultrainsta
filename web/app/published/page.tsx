"use client";

import { ExternalLink } from "lucide-react";
import useSWR from "swr";

import { EmptyState, ErrorNote, PageHeader, SkeletonRows } from "@/components/ui";
import { fetcher, formatWhen, type Media } from "@/lib/api";

const COLUMNS: { key: string; label: string; from: (m: Media) => number | undefined }[] = [
  { key: "views", label: "Visualizações", from: (m) => m.insights.views },
  { key: "reach", label: "Alcance", from: (m) => m.insights.reach },
  { key: "likes", label: "Curtidas", from: (m) => m.likes },
  { key: "comments", label: "Comentários", from: (m) => m.comments },
  { key: "saved", label: "Salvamentos", from: (m) => m.insights.saved },
  { key: "shares", label: "Envios", from: (m) => m.insights.shares },
];

const number = new Intl.NumberFormat("pt-BR");

export default function PublishedPage() {
  const { data, error, isLoading, mutate } = useSWR<Media[]>("/api/media", fetcher, { revalidateOnFocus: false });

  return (
    <>
      <PageHeader
        title="Publicados"
        description="Os posts mais recentes da conta, com as métricas que a Meta informa. Posts novos levam algumas horas para acumular números."
      />
      {error ? <ErrorNote message={error.message} onRetry={() => mutate()} /> : null}
      {isLoading ? (
        <SkeletonRows />
      ) : data && data.length === 0 ? (
        <EmptyState title="A conta ainda não tem posts">Publique o primeiro carrossel pela seção Posts e ele aparece aqui com as métricas.</EmptyState>
      ) : data ? (
        <div className="overflow-x-auto rounded-xl border border-line bg-surface">
          <table className="w-full min-w-[46rem] text-sm">
            <thead>
              <tr className="border-b border-line text-left text-xs text-muted">
                <th scope="col" className="px-4 py-2.5 font-medium">
                  Post
                </th>
                {COLUMNS.map((c) => (
                  <th key={c.key} scope="col" className="px-3 py-2.5 text-right font-medium">
                    {c.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {data.map((media) => (
                <tr key={media.id}>
                  <th scope="row" className="px-4 py-3 text-left font-normal">
                    <a href={media.permalink} target="_blank" rel="noreferrer" className="group flex items-center gap-3">
                      {media.image_url ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img src={media.image_url} alt="" width={40} height={50} loading="lazy" className="h-12.5 w-10 shrink-0 rounded-md border border-line object-cover" />
                      ) : (
                        <span className="h-12.5 w-10 shrink-0 rounded-md bg-panel" />
                      )}
                      <span className="min-w-0">
                        <span className="line-clamp-1 max-w-[38ch] font-medium group-hover:underline">
                          {media.caption.split("\n")[0] || "Sem legenda"}
                        </span>
                        <span className="tnum flex items-center gap-1 text-xs text-muted">
                          {formatWhen(media.timestamp)}
                          <ExternalLink aria-hidden className="size-3" />
                        </span>
                      </span>
                    </a>
                  </th>
                  {COLUMNS.map((c) => {
                    const value = c.from(media);
                    return (
                      <td key={c.key} className="tnum px-3 py-3 text-right">
                        {value === undefined ? <span className="text-muted" title="A Meta não informou">–</span> : number.format(value)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </>
  );
}
