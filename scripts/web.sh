#!/bin/sh
# Painel web (Next.js) em http://127.0.0.1:3000. Precisa de scripts/admin.sh rodando.
set -eu
cd "$(dirname "$0")/../apps/web"
[ -d node_modules ] || npm install
exec npm run dev
