"""Self-discovery metadata, handshake instructions, and universal AI documentation for `py-code-intel`."""

from __future__ import annotations

import json
from typing import Any

from app import service
from app.config import DEFAULT_WORKSPACE, SERVICE_VERSION, WIN_PATH_MAP, get_allowed_roots

HOST_PORT = 8788
BASE_HTTP_URL = f"http://127.0.0.1:{HOST_PORT}"

# Injected automatically into MCP `InitializeResult.instructions` for every connecting MCP client
MCP_INSTRUCTIONS = """\
`py-code-intel` is a local, deterministic Python Code Intelligence & Linux Test Sandbox running in Docker on this machine (CPU-only, zero external API calls).

WHY & WHEN TO USE (40-98% TOKEN SAVINGS):
1. `py_workspace_map(path=".", workspace=None)` -> Start here when exploring an unfamiliar Python repo/folder. Returns file count, LOC, external packages, entrypoints, HTTP route files, MCP tool files, largest files, and cyclomatic complexity hotspots in 1 call.
2. `py_outline(file_path, workspace=None)` -> ALWAYS call before reading a `.py` file >120 lines. Extracts imports, globals, classes, typed method/function signatures, decorators, complexity, and `Lstart-Lend` line ranges (~95% fewer tokens than full file reads).
3. `py_read_symbol(file_path, symbol, workspace=None)` -> Surgically read ONLY the numbered source lines of `func_name`, `ClassName`, `ClassName.method`, or a comma-separated list `"fn1,ClassA.fn2"`. Includes fuzzy name suggestions if not found.
4. `py_find_references(symbol, path=".", workspace=None)` -> AST-verified symbol search classifying `def`, `import`, `call`, and `ref` (zero false positives from comments or strings).
5. `py_impact_graph(file_path, workspace_path=".", workspace=None)` -> Check blast radius before modifying shared modules: direct/transitive reverse importers, consumed symbols, and circular imports.
6. `py_diagnose(path=".", select_tools="ruff,pyright,deadcode,security", autofix=False)` -> Unified static analysis (`ast.parse` + `ruff` + `basedpyright` + `vulture` + `bandit`) returning severity-ranked compact JSON. Pass `autofix=True` to auto-repair lint/imports without LLM edit tokens.
7. `py_run_tests(target=".", k_filter="", max_failures=5)` -> Run `pytest` inside pre-warmed Linux Python 3.12 (pre-installed: pytest, httpx, numpy, scipy, pillow, flask, sqlalchemy, psycopg2-binary, python-dotenv, tzdata) and receive compact JUnit JSON counts + failure-only tracebacks.
8. `py_refactor_rename(path, old_name, new_name, file_path="", line=None, dry_run=True)` -> Deterministic multi-file symbol rename via Rope (semantic scope when `file_path`+`line` given) or Python `tokenize+AST` (never touches comments/strings). Preview diff with `dry_run=True`, apply with `dry_run=False`.

PATH ACCEPTANCE (AUTOMATIC WINDOWS <-> LINUX TRANSLATION):
- Windows host paths (e.g. `C:\\Projects\\my-app\\foo.py`) are automatically translated to container bind-mounts when `WIN_PATH_MAP` is set.
- Relative paths (e.g. `app/api.py`) resolve against `workspace` (short project name like `"my-app"` or full path) or the default workspace.
- Container Linux paths (e.g. `/workspace/...`) are also accepted directly.
- Credential/secret files (`.env*`, `*.key`, `*.pem`, `.ssh`, `.infisical`, `mcp_config.json`) are strictly blocked by security policy.
"""

TOOL_CATALOG: list[dict[str, Any]] = [
    {
        "mcp_tool": "py_workspace_map",
        "rest_endpoint": "POST /api/v1/workspace-map",
        "purpose": "Architectural X-ray of a Python repository/folder (LOC, deps, entrypoints, HTTP routes, complexity hotspots).",
        "example_payload": {"path": ".", "workspace": "my-app", "max_files": 40},
    },
    {
        "mcp_tool": "py_outline",
        "rest_endpoint": "POST /api/v1/outline",
        "purpose": "AST structural skeleton of a .py file (~95% token reduction vs full file read).",
        "example_payload": {"file_path": "tools/py-code-intel/app/ast_engine.py"},
    },
    {
        "mcp_tool": "py_read_symbol",
        "rest_endpoint": "POST /api/v1/read-symbol",
        "purpose": "Surgical extraction of specific function, class, or Class.method lines (with decorators & fuzzy suggestions).",
        "example_payload": {"file_path": "tools/py-code-intel/app/ast_engine.py", "symbol": "file_outline,read_symbol"},
    },
    {
        "mcp_tool": "py_find_references",
        "rest_endpoint": "POST /api/v1/references",
        "purpose": "AST semantic reference search (def, import, call, ref), ignoring comments and string literals.",
        "example_payload": {"symbol": "resolve_target_path", "path": "tools/py-code-intel"},
    },
    {
        "mcp_tool": "py_impact_graph",
        "rest_endpoint": "POST /api/v1/impact-graph",
        "purpose": "Forward/reverse module dependency & blast-radius analyzer before refactoring.",
        "example_payload": {
            "file_path": "tools/py-code-intel/app/config.py",
            "workspace_path": "tools/py-code-intel",
        },
    },
    {
        "mcp_tool": "py_diagnose",
        "rest_endpoint": "POST /api/v1/diagnose",
        "purpose": "Unified Linux static checker (AST syntax + Ruff autofix + Basedpyright + Vulture deadcode + Bandit security).",
        "example_payload": {
            "path": "tools/py-code-intel/app",
            "select_tools": "ruff,pyright,deadcode,security",
            "autofix": False,
        },
    },
    {
        "mcp_tool": "py_run_tests",
        "rest_endpoint": "POST /api/v1/run-tests",
        "purpose": "Structured pytest JUnit runner in pre-warmed Linux sandbox (counts + failure-only tracebacks).",
        "example_payload": {"target": "/opt/py-code-intel/tests/test_py_code_intel.py", "k_filter": ""},
    },
    {
        "mcp_tool": "py_refactor_rename",
        "rest_endpoint": "POST /api/v1/refactor-rename",
        "purpose": "Deterministic multi-file Python symbol rename via Rope semantic engine or tokenize+AST.",
        "example_payload": {
            "path": "tools/py-code-intel",
            "old_name": "example_old",
            "new_name": "example_new",
            "dry_run": True,
        },
    },
]


def build_client_configs() -> dict[str, Any]:
    return {
        "mcp_stdio_universal": {
            "description": "Works in Claude Desktop, Cursor, Windsurf, Cline, Roo Code, Continue, Zed, Goose, Antigravity",
            "mcpServers": {
                "py-code-intel": {
                    "command": "docker",
                    "args": ["exec", "-i", "py-code-intel", "python", "-m", "app.mcp_server"],
                }
            },
        },
        "mcp_streamable_http": {
            "description": "Works in any MCP client supporting Streamable HTTP (MCP 2025-03-26+)",
            "mcpServers": {
                "py-code-intel": {
                    "url": f"{BASE_HTTP_URL}/mcp",
                }
            },
        },
        "github_copilot_cli_and_ide": {
            "description": "~/.copilot/mcp-config.json",
            "mcpServers": {
                "py-code-intel": {
                    "type": "local",
                    "command": "docker",
                    "args": ["exec", "-i", "py-code-intel", "python", "-m", "app.mcp_server"],
                    "tools": ["*"],
                }
            },
        },
        "openai_codex_toml": (
            '[mcp_servers.py-code-intel]\n'
            'command = "docker"\n'
            'args = ["exec", "-i", "py-code-intel", "python", "-m", "app.mcp_server"]'
        ),
        "rest_curl_example": (
            f'curl -sS -X POST {BASE_HTTP_URL}/api/v1/outline '
            '-H "Content-Type: application/json" '
            '-d \'{"file_path": "tools/py-code-intel/app/service.py"}\''
        ),
    }


def build_discovery_manifest() -> dict[str, Any]:
    health = service.health_info()
    return {
        "name": "py-code-intel",
        "version": SERVICE_VERSION,
        "kind": "mcp+rest-ai-service",
        "summary": (
            "Local Docker Python Code Intelligence, Static Analysis, Refactoring & Pytest Sandbox "
            "(saves 40-98% LLM tokens on Python tasks)."
        ),
        "container_name": "py-code-intel",
        "transports": {
            "mcp_stdio": {
                "command": "docker",
                "args": ["exec", "-i", "py-code-intel", "python", "-m", "app.mcp_server"],
                "cli_oneliner": "docker exec -i py-code-intel python -m app.mcp_server",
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
            "note": (
                "Pass Windows host paths (C:\\...), container paths (/mnt/...), or relative paths "
                "+ optional `workspace` project name."
            ),
        },
        "security_policy": {
            "network": "Bound strictly to localhost 127.0.0.1:8788; zero external cloud calls.",
            "blocked_patterns": [".env*", "*.pem", "*.key", "*.pfx", "id_rsa*", ".ssh/*", ".infisical/*", "mcp_config.json"],
            "output_scrubbing": "Automatic regex redaction of token/key/password assignments in snippets and tracebacks.",
        },
        "runtime": health,
        "mcp_resources": [
            "py-code-intel://docs/guide",
            "py-code-intel://docs/client-configs",
            "py-code-intel://status/manifest",
        ],
        "mcp_prompts": [
            "python_token_saving_workflow",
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

    return f"""# py-code-intel — Self-Discovery Guide for AI Agents & Tools (v{SERVICE_VERSION})

This Docker container (`py-code-intel`) runs locally on `127.0.0.1:{HOST_PORT}` and provides **deterministic Python AST intelligence, unified static analysis, pytest execution, and multi-file refactoring** to ANY AI agent or IDE via **MCP Stdio**, **MCP Streamable HTTP**, or **REST/OpenAPI**.

## 1. How Any AI Tool Can Connect

### Option A — MCP Stdio (Recommended for Local Desktop/CLI Agents)
Command:
```bash
docker exec -i py-code-intel python -m app.mcp_server
```
Universal `mcpServers` JSON (Claude Desktop, Cursor, Windsurf, Cline, Continue, Zed, Goose, Antigravity):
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

### Option D — Direct HTTP REST / OpenAPI (No MCP Client Needed)
- Discovery JSON Manifest: `GET {BASE_HTTP_URL}/` or `GET {BASE_HTTP_URL}/.well-known/mcp.json`
- OpenAPI 3.1 Schema: `GET {BASE_HTTP_URL}/openapi.json`
- Interactive Swagger UI: `GET {BASE_HTTP_URL}/docs`
- Quick `curl` test:
```bash
{manifest["client_configs"]["rest_curl_example"]}
```

## 2. Mounted Host Directories & Automatic Path Translation

 Default workspace: `{manifest["workspace_mounts"]["default_workspace"]}`

| Windows Host Path Prefix (case-insensitive) | Container Mount |
| :--- | :--- |
{win_rows}

You may pass:
1. **Windows paths** (when `WIN_PATH_MAP` is set, e.g. `C:\\Projects\\<project>\\file.py`)
2. **Container paths** (`/workspace/<project>/file.py`)
3. **Relative paths** (`app/main.py`) with optional `workspace="<project_folder_name>"`

## 3. Available Tools (MCP & REST)

| MCP Tool | REST Endpoint | Purpose |
| :--- | :--- | :--- |
{tool_rows}

## 4. Optimal Token-Saving Workflow for AI Agents

{MCP_INSTRUCTIONS}
"""
