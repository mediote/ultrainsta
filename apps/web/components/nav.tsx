"use client";

import { Activity, Bot, ChartNoAxesColumn, Images, Inbox, ListTree } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import useSWR from "swr";

import { fetcher, type Status } from "@/lib/api";

const LINKS = [
  { href: "/", label: "Status", icon: Activity },
  { href: "/inbox", label: "Caixa de entrada", icon: Inbox },
  { href: "/agents", label: "Agentes", icon: Bot },
  { href: "/activity", label: "Atividade", icon: ListTree },
  { href: "/posts", label: "Posts", icon: Images },
  { href: "/published", label: "Publicados", icon: ChartNoAxesColumn },
];

export function Nav() {
  const pathname = usePathname();
  const { data } = useSWR<Status>("/api/status", fetcher, { refreshInterval: 30_000 });
  const pending = data?.pending ?? 0;

  return (
    <aside className="border-b border-line bg-panel md:sticky md:top-0 md:h-dvh md:w-60 md:shrink-0 md:border-b-0 md:border-r">
      <div className="flex items-center gap-3 px-4 py-3 md:block md:px-5 md:py-6">
        <p className="shrink-0 text-sm font-semibold tracking-[-0.01em]">
          ultra_intelligence
          <span className="hidden text-xs font-normal text-muted md:block">Painel do Instagram</span>
        </p>
        <nav aria-label="Seções" className="flex min-w-0 flex-1 gap-1 overflow-x-auto md:mt-6 md:flex-col">
          {LINKS.map(({ href, label, icon: Icon }) => {
            const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={`flex shrink-0 items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors duration-150 ${
                  active ? "bg-surface font-medium text-ink shadow-[0_1px_2px_rgb(0_0_0/0.06)]" : "text-muted hover:bg-surface/60 hover:text-ink"
                }`}
              >
                <Icon aria-hidden className="size-4" strokeWidth={1.75} />
                <span className="hidden sm:inline md:inline">{label}</span>
                <span className="sr-only sm:hidden">{label}</span>
                {href === "/inbox" && pending > 0 ? (
                  <span className="tnum ml-auto rounded-full bg-accent px-1.5 text-xs font-semibold text-accent-ink" aria-label={`${pending} pendentes`}>
                    {pending}
                  </span>
                ) : null}
              </Link>
            );
          })}
        </nav>
      </div>
    </aside>
  );
}
