#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "[js-code-intel] Building and starting container on 127.0.0.1:8789..."
docker compose up -d --build

for _ in $(seq 1 20); do
  sleep 1
  if curl -fsS "http://127.0.0.1:8789/health" >/dev/null 2>&1; then
    echo "[js-code-intel] Healthy on http://127.0.0.1:8789/health"
    if [[ "${1:-}" == "--register-mcp" ]]; then
      python3 ./register_agents.py
    fi
    exit 0
  fi
done

echo "[js-code-intel] ERROR: Container failed /health check within 20s." >&2
exit 1
