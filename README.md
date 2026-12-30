# Deterministic MCP Code Intelligence (`py-code-intel` + `js-code-intel` + `uv` Sandbox)

[![CI](https://github.com/eandrade77/deterministic-mcp-code-intel/actions/workflows/ci.yml/badge.svg)](https://github.com/eandrade77/deterministic-mcp-code-intel/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-blue.svg)](./py-code-intel)
[![Node 22](https://img.shields.io/badge/Node.js-22%20LTS-339933.svg)](./js-code-intel)
[![CPU Only](https://img.shields.io/badge/Compute-CPU--Only%20124MB-orange.svg)](#measured-benchmarks)

**Stop burning LLM input tokens on brute-force `read_file` loops and noisy terminal logs — and stop spawning tiny local 7B coder models that fail invariants and overload your laptop RAM.**

This repository provides **two deterministic, CPU-only Docker MCP + FastAPI coprocessors** built to serve **Antigravity, OpenAI Codex, GitHub Copilot, Cursor, Claude Desktop, and REST agents** simultaneously over STDIO, Streamable HTTP (`/mcp`), and REST:

1. **`py-code-intel` (Port `8788`)** — CPython AST + `LibCST` + `Ruff` + `Basedpyright` + `Vulture` + `Bandit` + `Rope` + **`uv` 326 ms Self-Healing Test Sandbox** + **Eventlet `monkey_patch()` AST guardrails (`EVT001`/`EVT002`)**.
2. **`js-code-intel` (Port `8789`)** — `Tree-sitter` (JS/TS/JSX/TSX + inline `<script>` inside HTML) + IIFE `(function(root){...})()` unwrapping + WebGL2 `#version 300 es` GLSL shader extraction + HTTP/WebSocket cross-stack Protocol Mapper + **`@biomejs/biome`** (Rust linter) + **Node 22 JSON test runner**.

---

## Architecture Overview

```mermaid
flowchart LR
    IDE["AI Agents<br/>Antigravity · Codex · Copilot · Cursor"] -->|"MCP stdio / HTTP / REST"| PY["py-code-intel :8788<br/>Python AST · Ruff · Basedpyright · Rope<br/>uv Self-Healing Sandbox"]
    IDE -->|"MCP stdio / HTTP / REST"| JS["js-code-intel :8789<br/>Tree-sitter · Biome · Node 22 JSON Runner<br/>IIFE · GLSL · Protocol Map"]
    PY -->|"Strict Guardrail"| ZT["Zero-Trust Layer<br/>SECRET_BLOCKED · Scrubbing · Clean Env"]
    JS -->|"Strict Guardrail"| ZT
    PY -->|"Zero-Content Telemetry"| DB[("SQLite WAL<br/>/dashboard")]
    JS -->|"Zero-Content Telemetry"| DB
```

---

## Measured Benchmarks (95,000+ LOC Multi-Stack Codebase)

| Operation / Benchmark | Naive Raw File / CLI | Deterministic MCP | Token Reduction |
| :--- | :--- | :--- | :--- |
| Outline `4,718`-LOC WebGL2/JS main module (`js_outline`) | `~59,450` tokens | `1,842` tokens | **`-96.9%`** (`269 ms`) |
| Outline `5,047`-LOC GLSL shader module (`js_outline`) | `~66,154` tokens | `1,090` tokens | **`-98.4%`** (`68 ms`) |
| Run `38` Node 22 integration tests (`js_run_tests`) | Thousands of TAP/log tokens | `28` JSON tokens | **`-99.0%`** |
| Broad root directory recovery (`workspace_map`) | `427.9 s` recursive hang | `606 ms` Level-1 scan | **`705x` faster** |
| Missing test lib recovery via `uv` (`py_run_tests`) | Multi-turn failure loop | `326 ms` resolve + `2.99 s` retry | **1-turn self-heal** |
| Telemetry total (real production logs) | `6.68M` equivalent input tokens | `484K` tokens returned | **`-92.7%` (`6.20M` saved)** |

---

## Key Capabilities & Safety Guardrails

### 1. `uv` Self-Healing Pytest Sandbox (4 Anti-Slopsquatting Locks)
When `py_run_tests` hits a `ModuleNotFoundError`, `app/dep_installer.py` repairs the isolated `/data/runtime-venv` inside the same MCP call **without blindly running `pip install <arbitrary_name>`**:
1. **Local Module Guard:** Never tries to install repo-local modules/packages from PyPI.
2. **Heavy GPU Framework Denylist:** Blocks multi-GB GPU libraries (`torch`, `tensorflow`, `jax`, `vllm`, etc.) to protect the `768 MB` container memory ceiling.
3. **Manifest-First Resolution:** Checks the project's own `requirements*.txt` / `pyproject.toml` before trusting an unverified import name.
4. **Binary-Only Wheel Enforcement:** Outside explicit manifests, passes `--only-binary :all:` to `uv pip install` so `setup.py` install hooks cannot execute.

### 2. Eventlet-Aware AST & Linter Suppression (`EVT001` / `EVT002`)
In `Flask-SocketIO + eventlet` applications, `eventlet.monkey_patch()` **must** execute before importing Flask, SQLAlchemy, Redis, or sockets. Standard linters flag subsequent imports as `E402`, tempting LLMs to hoist imports and cause silent production deadlocks. `py_diagnose` tracks `monkey_patch_line` on the AST, suppresses false `E402` warnings below the patch, emits real `EVT001` / `EVT002` deadlock alerts, and runs `pytest` with `EVENTLET_NO_GREENDNS=yes`.

### 3. Zero-Trust Guardrails & Zero-Content Telemetry
* **`SECRET_BLOCKED`:** Rejects access to `.env*`, `*.pem`, `*.key`, `*.pfx`, `*.age`, `.ssh/`, `.infisical/`, and credential configs regardless of prompt instructions.
* **Subprocess Scrubbing & Clean Env:** Strips host environment variables before running test suites and masks secret patterns (`[REDACTED]`) in returned tracebacks.
* **Zero-Content `/dashboard`:** Built-in SQLite WAL dashboard (`http://127.0.0.1:8788/dashboard` and `:8789/dashboard`) aggregates calls, P95 latency, and token savings **without ever storing source code, paths, or symbol names**.

---

## Quickstart (Docker Compose)

```bash
# 1. Clone and configure workspace mount (defaults to ./examples/demo-workspace)
git clone https://github.com/eandrade77/deterministic-mcp-code-intel.git
cd deterministic-mcp-code-intel
cp .env.example .env

# 2. Build & start both MCP servers in background (ports 8788 and 8789)
docker compose up -d --build

# 3. Verify health & open Zero-Content Telemetry Dashboard
curl -s http://127.0.0.1:8788/health
curl -s http://127.0.0.1:8789/health
```

### Register Across Local AI Coding Agents
Each sub-package includes a zero-secret registration helper (`register_agents.py`) and cross-platform launchers (`start.ps1` for Windows, `start.sh` for Linux/macOS):

```powershell
# Windows (starts & registers MCP + rules in Antigravity, Codex, and Copilot)
powershell -ExecutionPolicy Bypass -File .\py-code-intel\start.ps1 -RegisterMcp
powershell -ExecutionPolicy Bypass -File .\js-code-intel\start.ps1 -RegisterMcp
```

```json
{
  "mcpServers": {
    "py-code-intel": {
      "command": "docker",
      "args": ["exec", "-i", "py-code-intel", "python", "-m", "app.mcp_server"]
    },
    "js-code-intel": {
      "command": "docker",
      "args": ["exec", "-i", "js-code-intel", "python", "-m", "app.mcp_server"]
    }
  }
}
```

*(Streamable HTTP endpoints are also exposed at `http://127.0.0.1:8788/mcp` and `http://127.0.0.1:8789/mcp`, alongside self-discovery manifests at `/.well-known/mcp.json` and `/ai-docs`.)*

---

## Companion Engineering Series (Dev.to & TabNews)

Deep architectural breakdowns and telemetry case studies behind this repository:

* **Part 1 — 124 MB AST Coprocessors vs. Local 7B LLM Coders:**
  * [Read on Dev.to (EN)](https://dev.to/edilton_andradeclarck_/dont-run-a-small-local-llm-coder-how-124-mb-of-ast-mcp-containers-cut-input-tokens-by-60-98-2lpf) · [Leia no TabNews (PT-BR)](https://www.tabnews.com.br/andradee/nao-rode-um-llm-coder-7b-local-como-124-mb-de-containers-mcp-deterministicos-cortaram-de-60-por-cento-a-98-por-cento-de-tokens)
* **Part 2 — Zero-Trust for AI Agents with Terminal Access:**
  * [Read on Dev.to (EN)](https://dev.to/edilton_andradeclarck_/zero-trust-for-ai-agents-with-terminal-access-operating-docker-databases-and-deploys-without-f76) · [Leia no TabNews (PT-BR)](https://www.tabnews.com.br/andradee/zero-trust-para-agentes-de-ia-com-terminal-operando-docker-bancos-e-deploys-sem-expor-uma-unica-credencial)
* **Part 3 — Day-2 MCP Engineering (`uv` 326 ms Self-Healing & Eventlet AST):**
  * [Read on Dev.to (EN)](https://dev.to/edilton_andradeclarck_/day-2-engineering-for-local-mcp-servers-326ms-self-healing-sandboxes-with-uv-linter-induced-1ni7) · [Leia no TabNews (PT-BR)](https://www.tabnews.com.br/andradee/dia-2-de-mcps-em-producao-sandboxes-self-healing-de-326-ms-com-uv-deadlocks-induzidos-por-linter-e-auto-cura-de-paths)
* **Business Edition — From Code to P&L (ROI of Deterministic Agent Ops):**
  * [Read on Dev.to (EN)](https://dev.to/edilton_andradeclarck_/from-code-to-pl-the-real-business-roi-of-deterministic-ai-agent-infrastructure-221c) · [Leia no TabNews (PT-BR)](https://www.tabnews.com.br/andradee/do-codigo-ao-caixa-o-retorno-de-negocio-da-engenharia-agentica-deterministica)

---

## Author & License

Created by **Edilton Andrade** ([officestudio.com.br](https://officestudio.com.br)) · MIT License.
