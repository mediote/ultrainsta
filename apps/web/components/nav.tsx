"use client";

import { Activity, Bot, ChartLine, ChartNoAxesColumn, Images, Inbox, ListTree, LogOut, Settings } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import useSWR from "swr";

import { fetcher, post, ROLE_LABELS, type Session, type Status } from "@/lib/api";

const LINKS = [
  { href: "/", label: "Status", icon: Activity },
  { href: "/dashboard", label: "Painel", icon: ChartLine },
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
  const { data: session } = useSWR<Session>("/api/auth/me", fetcher, { revalidateOnFocus: false });
  const canAdminister = session?.role === "admin" || session?.role === "owner";
  const links = canAdminister ? [...LINKS, { href: "/settings", label: "Administração", icon: Settings }] : LINKS;

  async function switchAccount(accountId: number) {
    await post("/api/accounts/select", { account_id: accountId });
    // Recarga completa: caixa de entrada, agentes e posts em memória são da conta anterior.
    window.location.reload();
  }

  async function logout() {
    await post("/api/auth/logout").catch(() => undefined);
    // Recarga completa de propósito: zera os dados em memória da sessão que acabou.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign("/login");
  }

  return (
    <aside className="border-b border-line bg-panel md:sticky md:top-0 md:h-dvh md:w-60 md:shrink-0 md:border-b-0 md:border-r">
      <div className="flex items-center gap-3 px-4 py-3 md:block md:px-5 md:py-6">
        <p className="shrink-0 text-sm font-semibold tracking-[-0.01em]">
          {session?.organization.name ?? "Painel do Instagram"}
          <span className="hidden text-xs font-normal text-muted md:block">Gestão de conteúdo</span>
        </p>
        {session && session.accounts.length > 0 ? (
          <div className="hidden min-w-0 md:mt-4 md:block">
            <label htmlFor="account-switcher" className="mb-1 block text-xs text-muted">
              Conta do Instagram
            </label>
            {session.accounts.length > 1 ? (
              <select
                id="account-switcher"
                value={session.account?.id ?? ""}
                onChange={(e) => void switchAccount(Number(e.target.value))}
                className="h-9 w-full rounded-lg border border-line-strong bg-surface px-2 text-sm"
              >
                {session.accounts.map((account) => (
                  <option key={account.id} value={account.id}>
                    {account.username ? `@${account.username}` : account.ig_user_id}
                  </option>
                ))}
              </select>
            ) : (
              <p id="account-switcher" className="truncate text-sm font-medium">
                {session.account?.username ? `@${session.account.username}` : session.account?.ig_user_id}
              </p>
            )}
          </div>
        ) : null}
        <nav aria-label="Seções" className="relative flex min-w-0 flex-1 gap-1 overflow-x-auto md:mt-6 md:flex-col">
          {links.map(({ href, label, icon: Icon }) => {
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
        {session ? (
          <div className="shrink-0 md:mt-6 md:border-t md:border-line md:pt-4">
            <Link href="/account" className="hidden truncate text-sm font-medium hover:underline md:block" title={`${session.user.email} · sua conta`}>
              {session.user.name}
            </Link>
            <p className="hidden text-xs text-muted md:block">{ROLE_LABELS[session.role]}</p>
            <button
              type="button"
              onClick={logout}
              className="flex items-center gap-2 rounded-lg px-3 py-2 text-sm text-muted transition-colors duration-150 hover:bg-surface/60 hover:text-ink md:-ml-3 md:mt-1"
            >
              <LogOut aria-hidden className="size-4" strokeWidth={1.75} />
              <span className="hidden sm:inline">Sair</span>
              <span className="sr-only sm:hidden">Sair</span>
            </button>
          </div>
        ) : null}
      </div>
    </aside>
  );
}
