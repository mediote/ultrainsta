#!/bin/sh
# Worker dos agentes fora do Docker (usa o login do Claude Code desta máquina e a fila em SQLite).
set -eu
cd "$(dirname "$0")/.."
exec uv run python -m insta_agent.worker
