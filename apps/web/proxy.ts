import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

// O painel publica posts e envia mensagens, e não tem login. Estas duas checagens
// impedem que outro site aberto no navegador o use por baixo dos panos:
// 1. só atende quando o navegador pediu localhost (bloqueia DNS rebinding);
// 2. em ações (POST/PUT/...), a origem tem de ser o próprio painel (bloqueia CSRF).
const ALLOWED_HOSTS = new Set(
  (process.env.INSTA_PANEL_HOSTS ?? "127.0.0.1,localhost").split(",").map((host) => host.trim().toLowerCase()),
);

function hostname(value: string | null): string {
  if (!value) return "";
  try {
    return new URL(value.includes("://") ? value : `http://${value}`).hostname.toLowerCase();
  } catch {
    return "";
  }
}

export function proxy(request: NextRequest) {
  const host = hostname(request.headers.get("host"));
  if (!ALLOWED_HOSTS.has(host)) {
    return new NextResponse("host não permitido", { status: 400 });
  }
  if (!["GET", "HEAD", "OPTIONS"].includes(request.method)) {
    const origin = request.headers.get("origin");
    const site = request.headers.get("sec-fetch-site");
    const sameOrigin = origin ? hostname(origin) === host : site === "same-origin" || site === "none";
    if (!sameOrigin) {
      return new NextResponse("origem não permitida", { status: 403 });
    }
  }
  const path = request.nextUrl.pathname;
  const open = path === "/login" || path === "/signup" || path.startsWith("/api/");
  if (!open && !request.cookies.has("insta_session")) {
    const login = new URL("/login", request.url);
    if (path !== "/") login.searchParams.set("next", path);
    return NextResponse.redirect(login);
  }
  return NextResponse.next();
}

export const config = {
  matcher: "/((?!_next/static|_next/image|favicon.ico).*)",
};
