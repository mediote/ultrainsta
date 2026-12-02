"use client";

import { usePathname } from "next/navigation";

import { Nav } from "./nav";

const BARE = new Set(["/login", "/signup"]);

/** Moldura do painel. As telas de login e cadastro aparecem sem navegação. */
export function Shell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  if (BARE.has(pathname)) {
    return <main className="flex min-h-dvh flex-1 items-center justify-center px-4 py-10">{children}</main>;
  }
  return (
    <>
      <Nav />
      <main className="min-w-0 flex-1 px-4 py-6 md:px-8 md:py-8">
        <div className="mx-auto max-w-6xl">{children}</div>
      </main>
    </>
  );
}
