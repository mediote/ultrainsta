import type { NextConfig } from "next";

// A API do painel roda só em 127.0.0.1 (scripts/admin.sh), fora do túnel público.
const ADMIN_API = process.env.INSTA_ADMIN_API ?? "http://127.0.0.1:3791";

const nextConfig: NextConfig = {
  devIndicators: false,
  output: "standalone",
  // Publicar e gerar um post levam mais que os 30 s padrão do proxy de rewrites.
  experimental: { proxyTimeout: 300_000 },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${ADMIN_API}/api/:path*` }];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
