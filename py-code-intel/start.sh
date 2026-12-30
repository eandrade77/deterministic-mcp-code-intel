#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "[py-code-intel] Building and starting container on 127.0.0.1:8788..."
docker compose up -d --build

for _ in $(seq 1 20); do
  sleep 1
  if curl -fsS "http://127.0.0.1:8788/health" >/dev/null 2>&1; then
    echo "[py-code-intel] Healthy on http://127.0.0.1:8788/health"
    if [[ "${1:-}" == "--register-mcp" ]]; then
      python3 ./register_agents.py
    fi
    exit 0
  fi
done

echo "[py-code-intel] ERROR: Container failed /health check within 20s." >&2
exit 1
