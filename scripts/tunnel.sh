#!/bin/sh
# Expõe o receptor em HTTPS no domínio fixo do ngrok desta conta.
# O domínio é o mesmo a cada reinício; troque com NGROK_DOMAIN se precisar.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="${INSTAGRAM_ENV_FILE:-$ROOT/.env}"
[ -f "$ENV_FILE" ] || ENV_FILE="$HOME/.claude/channels/instagram/.env"
PORT="${INSTAGRAM_PORT:-$(sed -n 's/^INSTAGRAM_PORT=//p' "$ENV_FILE" 2>/dev/null | head -1)}"
DOMAIN="${NGROK_DOMAIN:-capriciously-lawless-shae.ngrok-free.dev}"
exec ngrok http "${PORT:-3790}" --url "https://$DOMAIN" --inspect=false --log stdout --log-level warn
