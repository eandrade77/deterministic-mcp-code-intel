"""Self-discovery metadata, handshake instructions, and universal AI documentation for `js-code-intel`."""

from __future__ import annotations

import json
from typing import Any

from app import service
from app.config import DEFAULT_WORKSPACE, HOST_PORT, SERVICE_VERSION, WIN_PATH_MAP, get_allowed_roots

BASE_HTTP_URL = f"http://127.0.0.1:{HOST_PORT}"

MCP_INSTRUCTIONS = """\
`js-code-intel` is a local, deterministic JavaScript / Node.js / TypeScript / HTML `<script>` / WebGL2 Code Intelligence & Test Sandbox running in Docker on this machine (CPU-only, zero external API calls).

WHY & WHEN TO USE (50-99% TOKEN SAVINGS):
1. `js_workspace_map(path=".", workspace=None)` -> Start here when exploring a JS/Node/WebGL2 repository. Maps `.js`/`.mjs`/`.cjs`/`.ts` and inline HTML `<script>` sources (auto-skipping generated root bundles like `index.html` and `admin.html` while reporting `skipped_generated_bundles`), `package.json` scripts, global `root.*` namespaces, GLSL shaders, largest files, and complexity hotspots.
2. `js_outline(file_path, max_depth=2)` -> ALWAYS call before reading any `.js`/`.mjs`/`.cjs`/`.ts`/`.html` file >120 lines! Automatically unwraps IIFEs `(function(root){...})()`, extracts ESM/CJS imports & exports, `root.*` global exports, GLSL `#version 300 es` shaders, classes, functions (including nested functions inside `boot()`), and true `Lstart-Lend` line ranges (even inside `.html` `<script>` tags!) saving ~95-99% tokens.
3. `js_read_symbol(file_path, symbol)` -> Surgically read ONLY the numbered lines of a function, nested function, class, method, constant, or GLSL shader constant (`"boot"`, `"MAIN_FRAG"`, `"Class.method"`, or comma-separated `"fn1,fn2"`), with fuzzy suggestions if misspelled.
4. `js_find_references(symbol, path=".")` -> Tree-sitter AST reference search across JS/MJS/CJS/TS/HTML classifying `def`, `import`, `export`, `call`, and `ref` (ignores comments, strings, and generated bundles).
5. `js_impact_graph(file_path, workspace_path=".")` -> Evaluates blast radius across BOTH ESM/CommonJS (`import`/`require`) AND concatenated browser globals (`root.*` / `window.*` load order in `source/client/js/00_*.js..50_*.js`).
6. `js_protocol_map(path=".", filter_query="")` -> Full-stack cross-reference of HTTP routes (`/api/...` server handlers vs client `fetch`) AND WebSocket message types (`ws.mjs` handlers/rate-limits vs client senders) in 1 call.
7. `js_diagnose(path=".", select_tools="syntax,biome,globals,build", autofix=False)` -> Runs Node 22 `node --check` + Tree-sitter HTML/JS syntax check + `@biomejs/biome` Rust linter (with `autofix=True`) + browser global namespace & GLSL brace checks + bundle freshness check.
8. `js_run_tests(target="trabalho", name_filter="", run_build_first=False)` -> Runs Node 22 `node --test` suites (with optional `build.mjs` pre-step) using a compact JSON reporter that strips console/TAP noise and returns only counts + failing assertions.
9. `js_refactor_rename(path, old_name, new_name, dry_run=True, rebuild_bundle=False)` -> Tree-sitter AST identifier-only rename across JS/MJS/CJS/TS/HTML (never modifies strings, GLSL shader text, comments, or generated bundles; optionally runs `build.mjs` after applying).

PATH ACCEPTANCE (AUTOMATIC WINDOWS <-> LINUX TRANSLATION):
- Accepts Windows paths (`C:\\Projects\\my-app\\source\\server\\ws.mjs` when `WIN_PATH_MAP` is set), container paths (`/workspace/...`), or workspace-relative paths (`source/client/js/50_main.js`) with optional `workspace="<project>"`.
- Never edit generated root HTML bundles (`index.html` / `admin.html`) directly when `source/client/build.mjs` exists; edit source modules and rebuild (or use `js_run_tests(..., run_build_first=True)`).
- Credential/secret/cert files (`.env*`, `*.key`, `*.crt`, `*.pem`, `.ssh`, `.infisical`, `mcp_config.json`) are blocked by security policy.
"""

TOOL_CATALOG: list[dict[str, Any]] = [
    {
        "mcp_tool": "js_workspace_map",
        "rest_endpoint": "POST /api/v1/workspace-map",
        "purpose": "Architectural X-ray of JS/MJS/CJS/TS/HTML sources, package.json scripts, global namespaces, GLSL shaders, and hotspots.",
        "example_payload": {"path": ".", "workspace": "my-app", "max_files": 40},
    },
    {
        "mcp_tool": "js_outline",
        "rest_endpoint": "POST /api/v1/outline",
        "purpose": "IIFE-aware Tree-sitter AST skeleton of .js/.mjs/.cjs/.ts/.html files (~95-99% token savings).",
        "example_payload": {"file_path": "source/client/js/50_main.js", "max_depth": 2},
    },
    {
        "mcp_tool": "js_read_symbol",
        "rest_endpoint": "POST /api/v1/read-symbol",
        "purpose": "Surgical extraction of specific functions (top-level or nested), classes, methods, constants, or GLSL shaders.",
        "example_payload": {"file_path": "source/server/ws.mjs", "symbol": "validPlayerLimit,formatBotName"},
    },
    {
        "mcp_tool": "js_find_references",
        "rest_endpoint": "POST /api/v1/references",
        "purpose": "Tree-sitter AST reference search (def, import, export, call, ref) skipping comments, strings, and bundles.",
        "example_payload": {"symbol": "AppRenderer", "path": "source"},
    },
    {
        "mcp_tool": "js_impact_graph",
        "rest_endpoint": "POST /api/v1/impact-graph",
        "purpose": "Module & global-namespace blast-radius analyzer (ESM import + CommonJS require + concatenated `root.*` globals).",
        "example_payload": {"file_path": "source/client/js/27_pbr_avatars.js", "workspace_path": "."},
    },
    {
        "mcp_tool": "js_protocol_map",
        "rest_endpoint": "POST /api/v1/protocol-map",
        "purpose": "Full-stack map of HTTP `/api/*` routes and WebSocket message types across server and client.",
        "example_payload": {"path": "source", "filter_query": "formation"},
    },
    {
        "mcp_tool": "js_diagnose",
        "rest_endpoint": "POST /api/v1/diagnose",
        "purpose": "Unified static analyzer (`node --check` + Tree-sitter HTML/JS + `@biomejs/biome` Rust linter + globals/GLSL/bundle checks).",
        "example_payload": {"path": "source/server", "select_tools": "syntax,biome", "autofix": False},
    },
    {
        "mcp_tool": "js_run_tests",
        "rest_endpoint": "POST /api/v1/run-tests",
        "purpose": "Compact JSON `node --test` runner in Linux Node 22 (zero TAP/console flood, optional `build.mjs` pre-step).",
        "example_payload": {"target": "trabalho/test_dance.mjs", "run_build_first": False},
    },
    {
        "mcp_tool": "js_refactor_rename",
        "rest_endpoint": "POST /api/v1/refactor-rename",
        "purpose": "Deterministic AST identifier rename across JS/MJS/CJS/TS/HTML without touching strings, shaders, or comments.",
        "example_payload": {
            "path": "source",
            "old_name": "oldHelperName",
            "new_name": "newHelperName",
            "dry_run": True,
        },
    },
]


def build_client_configs() -> dict[str, Any]:
    return {
        "mcp_stdio_universal": {
            "description": "Works in Claude Desktop, Cursor, Windsurf, Cline, Roo Code, Continue, Zed, Goose, Antigravity",
            "mcpServers": {
                "js-code-intel": {
                    "command": "docker",
                    "args": ["exec", "-i", "js-code-intel", "python", "-m", "app.mcp_server"],
                }
            },
        },
        "mcp_streamable_http": {
            "description": "Works in any MCP client supporting Streamable HTTP (MCP 2025-03-26+)",
            "mcpServers": {
                "js-code-intel": {
                    "url": f"{BASE_HTTP_URL}/mcp",
                }
            },
        },
        "github_copilot_cli_and_ide": {
            "description": "~/.copilot/mcp-config.json",
            "mcpServers": {
                "js-code-intel": {
                    "type": "local",
                    "command": "docker",
                    "args": ["exec", "-i", "js-code-intel", "python", "-m", "app.mcp_server"],
                    "tools": ["*"],
                }
            },
        },
        "openai_codex_toml": (
            '[mcp_servers.js-code-intel]\n'
            'command = "docker"\n'
            'args = ["exec", "-i", "js-code-intel", "python", "-m", "app.mcp_server"]'
        ),
        "rest_curl_example": (
            f'curl -sS -X POST {BASE_HTTP_URL}/api/v1/outline '
            '-H "Content-Type: application/json" '
            '-d \'{"file_path": "source/client/js/50_main.js"}\''
        ),
    }


def build_discovery_manifest() -> dict[str, Any]:
    health = service.health_info()
    return {
        "name": "js-code-intel",
        "version": SERVICE_VERSION,
        "kind": "mcp+rest-ai-service",
        "summary": (
            "Local Docker JavaScript / Node.js / TypeScript / HTML / WebGL2 Code Intelligence, "
            "Biome Static Analyzer, Protocol Mapper & Node Test Sandbox (saves 50-99% LLM tokens)."
        ),
        "container_name": "js-code-intel",
        "transports": {
            "mcp_stdio": {
                "command": "docker",
                "args": ["exec", "-i", "js-code-intel", "python", "-m", "app.mcp_server"],
                "cli_oneliner": "docker exec -i js-code-intel python -m app.mcp_server",
            },
            "mcp_streamable_http": f"{BASE_HTTP_URL}/mcp",
            "dashboard_ui": f"{BASE_HTTP_URL}/dashboard",
            "telemetry_stats_json": f"{BASE_HTTP_URL}/api/v1/stats",
            "rest_api_base": f"{BASE_HTTP_URL}/api/v1",
            "openapi_spec": f"{BASE_HTTP_URL}/openapi.json",
            "swagger_ui": f"{BASE_HTTP_URL}/docs",
            "ai_markdown_guide": f"{BASE_HTTP_URL}/ai-docs",
            "well_known_manifest": f"{BASE_HTTP_URL}/.well-known/mcp.json",
            "healthcheck": f"{BASE_HTTP_URL}/health",
        },
        "workspace_mounts": {
            "default_workspace": DEFAULT_WORKSPACE.as_posix(),
            "allowed_container_roots": [r.as_posix() for r in get_allowed_roots()],
            "windows_to_container_map": [
                {"windows_prefix": w, "container_mount": c} for w, c in WIN_PATH_MAP
            ],
        },
        "security_policy": {
            "network": f"Bound strictly to localhost 127.0.0.1:{HOST_PORT}; zero external cloud calls.",
            "blocked_patterns": [".env*", "*.pem", "*.key", "*.crt", "*.pfx", "id_rsa*", ".ssh/*", ".infisical/*", "mcp_config.json"],
            "output_scrubbing": "Automatic regex redaction of token/key/password assignments in code snippets and tracebacks.",
        },
        "runtime": health,
        "mcp_resources": [
            "js-code-intel://docs/guide",
            "js-code-intel://docs/client-configs",
            "js-code-intel://status/manifest",
        ],
        "mcp_prompts": [
            "javascript_token_saving_workflow",
        ],
        "tools": TOOL_CATALOG,
        "client_configs": build_client_configs(),
        "instructions": MCP_INSTRUCTIONS,
    }


def build_markdown_guide() -> str:
    manifest = build_discovery_manifest()
    win_rows = "\n".join(
        f"| `{m['windows_prefix']}` | `{m['container_mount']}` |"
        for m in manifest["workspace_mounts"]["windows_to_container_map"]
    )
    tool_rows = "\n".join(
        f"| `{t['mcp_tool']}` | `{t['rest_endpoint']}` | {t['purpose']} |"
        for t in TOOL_CATALOG
    )
    stdio_cfg = json.dumps(manifest["client_configs"]["mcp_stdio_universal"], indent=2)
    http_cfg = json.dumps(manifest["client_configs"]["mcp_streamable_http"], indent=2)

    return f"""# js-code-intel — Self-Discovery Guide for AI Agents & Tools (v{SERVICE_VERSION})

This Docker container (`js-code-intel`) runs locally on `127.0.0.1:{HOST_PORT}` and provides **deterministic JavaScript / Node.js / TypeScript / HTML `<script>` / WebGL2 AST intelligence, full-stack HTTP+WebSocket protocol mapping, Biome static linting, `node --test` execution, and AST refactoring** to ANY AI agent or IDE.

## 1. How Any AI Tool Can Connect

### Option A — MCP Stdio (Recommended for Local Desktop/CLI Agents)
```bash
docker exec -i js-code-intel python -m app.mcp_server
```
```json
{stdio_cfg}
```

### Option B — MCP Streamable HTTP (MCP 2025-03-26+)
Endpoint: `{BASE_HTTP_URL}/mcp`
```json
{http_cfg}
```

### Option C — OpenAI Codex (`~/.codex/config.toml`)
```toml
{manifest["client_configs"]["openai_codex_toml"]}
```

### Option D — Direct HTTP REST / OpenAPI
- Discovery Manifest: `GET {BASE_HTTP_URL}/` or `GET {BASE_HTTP_URL}/.well-known/mcp.json`
- OpenAPI 3.1 Schema: `GET {BASE_HTTP_URL}/openapi.json`
- Swagger UI: `GET {BASE_HTTP_URL}/docs`
```bash
{manifest["client_configs"]["rest_curl_example"]}
```

## 2. Mounted Host Directories & Automatic Path Translation

Default workspace: `{manifest["workspace_mounts"]["default_workspace"]}`

| Windows Host Path Prefix | Container Mount |
| :--- | :--- |
{win_rows}

## 3. Available Tools (MCP & REST)

| MCP Tool | REST Endpoint | Purpose |
| :--- | :--- | :--- |
{tool_rows}

## 4. Optimal Token-Saving Workflow for AI Agents

{MCP_INSTRUCTIONS}
"""
