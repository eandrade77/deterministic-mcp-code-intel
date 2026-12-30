from __future__ import annotations

import contextlib
import functools
import inspect
import json
import sys
from typing import Annotated

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from app import discovery, service, telemetry

_ACTIVE_MCP_TRANSPORT = "mcp_http"

mcp = FastMCP(
    "js-code-intel",
    instructions=discovery.MCP_INSTRUCTIONS,
    website_url=f"{discovery.BASE_HTTP_URL}/dashboard",
    streamable_http_path="/",
)


def _stdio_safe_tool(fn):
    """Redirect any stray library stdout prints to stderr and record zero-content telemetry."""
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    def _wrapped(*args, **kwargs):
        bound = sig.bind_partial(*args, **kwargs)
        bound.apply_defaults()
        with contextlib.redirect_stdout(sys.stderr):
            return telemetry.execute_with_telemetry(
                _ACTIVE_MCP_TRANSPORT,
                fn.__name__,
                fn,
                **bound.arguments,
            )

    return mcp.tool()(_wrapped)


@mcp.resource(
    "js-code-intel://docs/guide",
    name="JavaScript / Node.js / WebGL2 Code Intel — Complete AI Usage Guide",
    description="Self-contained Markdown documentation explaining transports (Stdio, HTTP, REST), Windows/Linux path mapping, bundle safety, and token-saving workflows.",
    mime_type="text/markdown",
)
def resource_ai_guide() -> str:
    return discovery.build_markdown_guide()


@mcp.resource(
    "js-code-intel://docs/client-configs",
    name="Ready-to-Use MCP & HTTP Config Snippets for Any AI Tool",
    description="Copy-paste configurations for Claude Desktop, Cursor, Windsurf, Cline, VS Code / GitHub Copilot, OpenAI Codex, Antigravity, and curl/REST.",
    mime_type="application/json",
)
def resource_client_configs() -> str:
    return json.dumps(discovery.build_client_configs(), indent=2, ensure_ascii=False)


@mcp.resource(
    "js-code-intel://status/manifest",
    name="Live Container Discovery Manifest & Mounted Workspaces",
    description="Machine-readable JSON manifest with live Node/Python/Biome/Tree-sitter versions, mounted Windows-to-Linux directories, and all MCP/REST endpoints.",
    mime_type="application/json",
)
def resource_discovery_manifest() -> str:
    return json.dumps(discovery.build_discovery_manifest(), indent=2, ensure_ascii=False)


@mcp.prompt(
    name="javascript_token_saving_workflow",
    description="Instructs any AI coding assistant on how to analyze, test, and refactor JavaScript/Node.js/HTML/WebGL2 code using js-code-intel while saving 50-99% tokens.",
)
def prompt_js_workflow(
    task_goal: Annotated[
        str,
        Field(description="Optional summary of the JavaScript/Node.js/WebGL2 coding task to solve."),
    ] = "",
) -> str:
    header = f"Task Goal: {task_goal}\n\n" if task_goal.strip() else ""
    return header + discovery.MCP_INSTRUCTIONS


_PATH_HINT = (
    "Accepts Windows host path (e.g. 'C:\\Projects\\my-app\\source\\server\\ws.mjs' when WIN_PATH_MAP is configured), "
    "container path ('/workspace/...'), or workspace-relative path ('source/client/js/50_main.js')."
)
_WORKSPACE_HINT = (
    "Optional project folder name (e.g. 'my-app') or directory path used as base for relative paths."
)


@_stdio_safe_tool
def js_workspace_map(
    path: Annotated[str, Field(description=f"Target repository or folder. {_PATH_HINT}")] = ".",
    workspace: Annotated[str | None, Field(description=_WORKSPACE_HINT)] = None,
    max_files: Annotated[int, Field(description="Max largest files to list (1..120).")] = 60,
) -> dict:
    """Architectural X-ray of a JavaScript / Node.js / TypeScript / HTML `<script>` / WebGL2 repository in 1 call: file counts, LOC, skipped generated bundles, package.json scripts, global `root.*` namespaces, GLSL shaders, largest files, and complexity hotspots."""
    return service.workspace_map(path=path, workspace=workspace, max_files=max_files)


@_stdio_safe_tool
def js_outline(
    file_path: Annotated[
        str,
        Field(description=f"Target .js, .mjs, .cjs, .ts, .tsx, or inline-script .html file. {_PATH_HINT}"),
    ],
    workspace: Annotated[str | None, Field(description=_WORKSPACE_HINT)] = None,
    max_depth: Annotated[
        int,
        Field(description="Function nesting depth to outline (default 2 unwraps IIFE + nested helpers inside `boot()`)."),
    ] = 2,
    include_private: Annotated[
        bool, Field(description="Include leading-underscore `_private` functions/methods.")
    ] = False,
) -> dict:
    """Extract an IIFE-unwrapping Tree-sitter AST skeleton of a JS/MJS/CJS/TS or inline-script HTML file (imports, ESM/CJS/`root.*` exports, constants, GLSL `#version 300 es` shaders, classes, functions, complexity, and true Lstart-Lend line ranges) saving ~95-99% tokens."""
    return service.file_outline(
        file_path=file_path,
        workspace=workspace,
        max_depth=max_depth,
        include_private=include_private,
    )


@_stdio_safe_tool
def js_read_symbol(
    file_path: Annotated[str, Field(description=f"File containing the symbol. {_PATH_HINT}")],
    symbol: Annotated[
        str,
        Field(
            description="Function ('boot' or 'boot.helper'), Class ('NpcBrain'), Method ('NpcBrain.tick'), Constant/GLSL shader ('CLUB_FRAG'), or comma-separated list."
        ),
    ],
    workspace: Annotated[str | None, Field(description=_WORKSPACE_HINT)] = None,
    include_context_lines: Annotated[
        int, Field(description="Extra surrounding context lines above/below symbol (0..25).")
    ] = 0,
) -> dict:
    """Surgically read ONLY the line-numbered source code of specific JS/TS/HTML/GLSL symbol(s). Returns fuzzy close-match suggestions if misspelled."""
    return service.read_symbol(
        file_path=file_path,
        symbol=symbol,
        workspace=workspace,
        include_context_lines=include_context_lines,
    )


@_stdio_safe_tool
def js_find_references(
    symbol: Annotated[str, Field(description="Exact JavaScript/TypeScript identifier to locate.")],
    path: Annotated[str, Field(description=f"Directory or file scope to scan. {_PATH_HINT}")] = ".",
    workspace: Annotated[str | None, Field(description=_WORKSPACE_HINT)] = None,
    include_definitions: Annotated[bool, Field(description="Include declaration sites (`def`).")] = True,
    max_results: Annotated[int, Field(description="Max detailed hits returned (1..200).")] = 60,
) -> dict:
    """Tree-sitter AST reference search across JS/MJS/CJS/TS and HTML `<script>` blocks. Classifies hits into `def`, `import`, `export`, `call`, and `ref` while skipping comments, strings, and generated bundles."""
    return service.find_references(
        symbol=symbol,
        path=path,
        workspace=workspace,
        include_definitions=include_definitions,
        max_results=max_results,
    )


@_stdio_safe_tool
def js_impact_graph(
    file_path: Annotated[str, Field(description=f"Target JS/MJS/CJS/TS/HTML module being modified. {_PATH_HINT}")],
    workspace_path: Annotated[
        str, Field(description=f"Project root to scan for reverse dependents. {_PATH_HINT}")
    ] = ".",
    workspace: Annotated[str | None, Field(description=_WORKSPACE_HINT)] = None,
) -> dict:
    """Compute blast radius across BOTH ESM/CommonJS (`import`/`require`) AND concatenated browser globals (`root.*` / `window.*`), including whether `npm run build` (`build.mjs`) is required after editing."""
    return service.impact_graph(
        file_path=file_path,
        workspace_path=workspace_path,
        workspace=workspace,
    )


@_stdio_safe_tool
def js_protocol_map(
    path: Annotated[str, Field(description=f"Directory scope to scan (e.g. 'source'). {_PATH_HINT}")] = ".",
    workspace: Annotated[str | None, Field(description=_WORKSPACE_HINT)] = None,
    filter_query: Annotated[
        str,
        Field(description="Optional substring filter on HTTP route or WebSocket message type (e.g. 'formation', 'dj', 'admin')."),
    ] = "",
) -> dict:
    """Full-stack map cross-referencing HTTP `/api/*` endpoints (server handlers vs client `fetch`) and WebSocket message types (`case '...'` / `msg.type === '...'` handlers vs outbound senders) in 1 call."""
    return service.protocol_map(path=path, workspace=workspace, filter_query=filter_query)


@_stdio_safe_tool
def js_diagnose(
    path: Annotated[str, Field(description=f"File or directory to inspect. {_PATH_HINT}")] = ".",
    workspace: Annotated[str | None, Field(description=_WORKSPACE_HINT)] = None,
    select_tools: Annotated[
        str,
        Field(description="Comma-separated checks: 'syntax,biome,globals,build'."),
    ] = "syntax,biome,globals,build",
    autofix: Annotated[
        bool,
        Field(description="If True, runs `biome lint --write` for safe automatic lint fixes before reporting remaining issues."),
    ] = False,
    max_issues: Annotated[int, Field(description="Max issues returned (errors prioritized first).")] = 50,
) -> dict:
    """Run unified JS/Node/HTML static diagnostics (`node --check` + Tree-sitter HTML/JS syntax + `@biomejs/biome` Rust linter + global namespace/GLSL shader delimiter check + client bundle freshness check)."""
    return service.diagnose(
        path=path,
        workspace=workspace,
        select_tools=select_tools,
        autofix=autofix,
        max_issues=max_issues,
    )


@_stdio_safe_tool
def js_run_tests(
    target: Annotated[
        str,
        Field(description=f"Single test file ('trabalho/test_dance.mjs'), comma-separated list, or folder/repo root. {_PATH_HINT}"),
    ] = ".",
    workspace: Annotated[str | None, Field(description=_WORKSPACE_HINT)] = None,
    name_filter: Annotated[
        str, Field(description="Optional `node --test-name-pattern` regex filter.")
    ] = "",
    run_build_first: Annotated[
        bool,
        Field(description="If True, executes `node source/client/build.mjs` to refresh `index.html`/`admin.html` before running tests."),
    ] = False,
    max_failures: Annotated[int, Field(description="Max failure stack traces returned (1..20).")] = 5,
    timeout_sec: Annotated[int, Field(description="Timeout in seconds (5..300).")] = 90,
) -> dict:
    """Execute Node 22 `node --test` suites using a custom JSON event reporter that strips 100% of passing console/TAP log flood and returns only `{ok, passed, failed, duration_s, failures}`."""
    return service.run_tests(
        target=target,
        workspace=workspace,
        name_filter=name_filter,
        run_build_first=run_build_first,
        max_failures=max_failures,
        timeout_sec=timeout_sec,
    )


@_stdio_safe_tool
def js_refactor_rename(
    path: Annotated[str, Field(description=f"Project folder or file scope for renaming. {_PATH_HINT}")],
    old_name: Annotated[str, Field(description="Existing valid JavaScript/TypeScript identifier.")],
    new_name: Annotated[str, Field(description="New valid JavaScript/TypeScript identifier.")],
    workspace: Annotated[str | None, Field(description=_WORKSPACE_HINT)] = None,
    dry_run: Annotated[
        bool,
        Field(description="Default True: preview affected files and unified diff without writing. Set False to apply."),
    ] = True,
    rebuild_bundle: Annotated[
        bool,
        Field(description="When `dry_run=False`, automatically run `node source/client/build.mjs` after renaming."),
    ] = False,
) -> dict:
    """Deterministically rename a JavaScript/TypeScript identifier across `.js`, `.mjs`, `.cjs`, `.ts`, and `<script>` blocks in `.html` using Tree-sitter AST (never modifies strings, GLSL shader source, comments, or generated bundles)."""
    return service.refactor_rename(
        path=path,
        old_name=old_name,
        new_name=new_name,
        workspace=workspace,
        dry_run=dry_run,
        rebuild_bundle=rebuild_bundle,
    )


def _cli_main() -> None:
    global _ACTIVE_MCP_TRANSPORT
    args = sys.argv[1:]
    if "--help" in args or "-h" in args:
        sys.stdout.write(discovery.build_markdown_guide())
        return
    if "--manifest" in args:
        sys.stdout.write(json.dumps(discovery.build_discovery_manifest(), indent=2, ensure_ascii=False) + "\n")
        return
    _ACTIVE_MCP_TRANSPORT = "mcp_stdio"
    mcp.run(transport="stdio")


if __name__ == "__main__":
    _cli_main()
