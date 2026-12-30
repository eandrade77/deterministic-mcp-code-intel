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
    "py-code-intel",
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


# ---------------------------------------------------------------------------
# Self-Documenting MCP Resources (discoverable via `resources/list`)
# ---------------------------------------------------------------------------


@mcp.resource(
    "py-code-intel://docs/guide",
    name="Python Code Intel — Complete AI Usage & Connection Guide",
    description="Self-contained Markdown documentation explaining transports (Stdio, HTTP, REST), Windows/Linux path mapping, security rules, and token-saving workflows.",
    mime_type="text/markdown",
)
def resource_ai_guide() -> str:
    return discovery.build_markdown_guide()


@mcp.resource(
    "py-code-intel://docs/client-configs",
    name="Ready-to-Use MCP & HTTP Config Snippets for Any AI Tool",
    description="Copy-paste configurations for Claude Desktop, Cursor, Windsurf, Cline, VS Code / GitHub Copilot, OpenAI Codex, Antigravity, and curl/REST.",
    mime_type="application/json",
)
def resource_client_configs() -> str:
    return json.dumps(discovery.build_client_configs(), indent=2, ensure_ascii=False)


@mcp.resource(
    "py-code-intel://status/manifest",
    name="Live Container Discovery Manifest & Mounted Workspaces",
    description="Machine-readable JSON manifest with live Python/linter engine versions, mounted Windows-to-Linux directories, and all MCP/REST endpoints.",
    mime_type="application/json",
)
def resource_discovery_manifest() -> str:
    return json.dumps(discovery.build_discovery_manifest(), indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Reusable MCP Prompt (discoverable via `prompts/list`)
# ---------------------------------------------------------------------------


@mcp.prompt(
    name="python_token_saving_workflow",
    description="Instructs any AI coding assistant on how to analyze, test, and refactor Python code using py-code-intel while saving 40-98% tokens.",
)
def prompt_python_workflow(
    task_goal: Annotated[
        str,
        Field(description="Optional summary of the Python coding or debugging task to solve."),
    ] = "",
) -> str:
    header = f"Task Goal: {task_goal}\n\n" if task_goal.strip() else ""
    return header + discovery.MCP_INSTRUCTIONS


# ---------------------------------------------------------------------------
# MCP Tools (discoverable via `tools/list` with full parameter descriptions)
# ---------------------------------------------------------------------------

_PATH_HINT = (
    "Accepts Windows host path (e.g. 'C:\\Projects\\my-app\\file.py' when WIN_PATH_MAP is configured), "
    "container path ('/workspace/...'), or workspace-relative path ('app/api.py')."
)
_WORKSPACE_HINT = (
    "Optional project folder name (e.g. 'my-app', 'billing-api') or directory path used as base for relative paths."
)


@_stdio_safe_tool
def py_workspace_map(
    path: Annotated[str, Field(description=f"Target repository or folder. {_PATH_HINT}")] = ".",
    workspace: Annotated[str | None, Field(description=_WORKSPACE_HINT)] = None,
    max_files: Annotated[int, Field(description="Max largest files to list (1..120).")] = 60,
) -> dict:
    """Architectural X-ray of a Python project or folder in 1 call: file/LOC count, external dependencies, entrypoints, Flask/FastAPI route files, MCP tool files, largest modules, and cyclomatic complexity hotspots."""
    return service.workspace_map(path=path, workspace=workspace, max_files=max_files)


@_stdio_safe_tool
def py_outline(
    file_path: Annotated[str, Field(description=f"Python (.py) file to outline. {_PATH_HINT}")],
    workspace: Annotated[str | None, Field(description=_WORKSPACE_HINT)] = None,
    include_private: Annotated[
        bool, Field(description="Include leading-underscore `_private` classes/functions/methods.")
    ] = False,
    include_docstrings: Annotated[
        bool, Field(description="Include 1-line docstring summaries per class/function.")
    ] = True,
) -> dict:
    """Extract the AST structural skeleton of a .py file (imports, globals, classes, typed method/function signatures, decorators, complexity, and Lstart-Lend ranges), saving ~90-97% tokens compared to reading the entire file."""
    return service.file_outline(
        file_path=file_path,
        workspace=workspace,
        include_private=include_private,
        include_docstrings=include_docstrings,
    )


@_stdio_safe_tool
def py_read_symbol(
    file_path: Annotated[str, Field(description=f"Python (.py) file containing the symbol. {_PATH_HINT}")],
    symbol: Annotated[
        str,
        Field(
            description="Function name ('my_fn'), Class name ('MyClass'), qualified method ('MyClass.method'), or comma-separated list ('fn1,MyClass.method')."
        ),
    ],
    workspace: Annotated[str | None, Field(description=_WORKSPACE_HINT)] = None,
    include_context_lines: Annotated[
        int, Field(description="Extra surrounding context lines above/below symbol (0..20).")
    ] = 0,
) -> dict:
    """Surgically read ONLY the line-numbered source code of specific Python function(s), class(es), or method(s) including decorators. Returns fuzzy close-match suggestions if a symbol name is misspelled."""
    return service.read_symbol(
        file_path=file_path,
        symbol=symbol,
        workspace=workspace,
        include_context_lines=include_context_lines,
    )


@_stdio_safe_tool
def py_find_references(
    symbol: Annotated[str, Field(description="Exact Python identifier (function, class, method, or variable name) to search.")],
    path: Annotated[str, Field(description=f"Directory or file scope to scan. {_PATH_HINT}")] = ".",
    workspace: Annotated[str | None, Field(description=_WORKSPACE_HINT)] = None,
    include_definitions: Annotated[bool, Field(description="Include `def`/`class` declaration sites.")] = True,
    max_results: Annotated[int, Field(description="Maximum hits returned in detail (1..200).")] = 60,
) -> dict:
    """AST-verified semantic reference search across Python files. Classifies hits into `def`, `import`, `call`, and `ref` while ignoring false positives inside comments and string literals."""
    return service.find_references(
        symbol=symbol,
        path=path,
        workspace=workspace,
        include_definitions=include_definitions,
        max_results=max_results,
    )


@_stdio_safe_tool
def py_impact_graph(
    file_path: Annotated[str, Field(description=f"Target .py module being modified. {_PATH_HINT}")],
    workspace_path: Annotated[
        str, Field(description=f"Project root to scan for reverse importers. {_PATH_HINT}")
    ] = ".",
    workspace: Annotated[str | None, Field(description=_WORKSPACE_HINT)] = None,
) -> dict:
    """Compute blast radius of editing a Python module: local/external imports, direct & transitive reverse importers, specific symbols consumed by callers, and circular dependency warnings."""
    return service.impact_graph(
        file_path=file_path,
        workspace_path=workspace_path,
        workspace=workspace,
    )


@_stdio_safe_tool
def py_diagnose(
    path: Annotated[str, Field(description=f"File or directory to check. {_PATH_HINT}")] = ".",
    workspace: Annotated[str | None, Field(description=_WORKSPACE_HINT)] = None,
    select_tools: Annotated[
        str,
        Field(description="Comma-separated analyzers to run: 'ruff,pyright,deadcode,security'."),
    ] = "ruff,pyright,deadcode,security",
    autofix: Annotated[
        bool,
        Field(description="If True, runs `ruff check --fix` to auto-repair safe lint/import issues before reporting remaining diagnostics."),
    ] = False,
    max_issues: Annotated[int, Field(description="Max issues to return (errors prioritized first).")] = 50,
) -> dict:
    """Run unified static diagnostics in Linux (AST syntax + Ruff lint/bugbear + Basedpyright typecheck + Vulture dead code + Bandit security) in 1 call, returning severity-ranked compact JSON."""
    return service.diagnose(
        path=path,
        workspace=workspace,
        select_tools=select_tools,
        autofix=autofix,
        max_issues=max_issues,
    )


@_stdio_safe_tool
def py_run_tests(
    target: Annotated[str, Field(description=f"Test file or directory to run with pytest. {_PATH_HINT}")] = ".",
    workspace: Annotated[str | None, Field(description=_WORKSPACE_HINT)] = None,
    k_filter: Annotated[str, Field(description="Optional pytest `-k` expression filter (e.g. 'test_login and not slow').")] = "",
    max_failures: Annotated[int, Field(description="Max failure tracebacks to include in JSON output (1..20).")] = 5,
    timeout_sec: Annotated[int, Field(description="Execution timeout in seconds (5..300).")] = 60,
) -> dict:
    """Execute pytest inside the pre-warmed Linux Python 3.12 sandbox (Flask, SQLAlchemy, psycopg2-binary, tzdata, NumPy, SciPy, httpx pre-installed) and return compact JUnit XML counts + failure-only short tracebacks."""
    return service.run_tests(
        target=target,
        workspace=workspace,
        k_filter=k_filter,
        max_failures=max_failures,
        timeout_sec=timeout_sec,
    )


@_stdio_safe_tool
def py_refactor_rename(
    path: Annotated[str, Field(description=f"Project folder or file scope for renaming. {_PATH_HINT}")],
    old_name: Annotated[str, Field(description="Existing valid Python identifier to rename.")],
    new_name: Annotated[str, Field(description="New valid Python identifier.")],
    workspace: Annotated[str | None, Field(description=_WORKSPACE_HINT)] = None,
    file_path: Annotated[
        str,
        Field(description="Optional focus file for semantic Rope rename (pair with `line`)."),
    ] = "",
    line: Annotated[
        int | None,
        Field(description="Optional 1-based line number of `old_name` in `file_path` to trigger scope-aware Rope semantic refactoring."),
    ] = None,
    dry_run: Annotated[
        bool,
        Field(description="Default True: preview affected files and unified diff without writing. Set False to apply atomically."),
    ] = True,
) -> dict:
    """Deterministically rename a Python symbol across one or many files using Rope (semantic scope when `file_path`+`line` provided) or Python `tokenize+AST` (never modifies comments or string literals, verifies `ast.parse` before saving)."""
    return service.refactor_rename(
        path=path,
        old_name=old_name,
        new_name=new_name,
        workspace=workspace,
        file_path=file_path,
        line=line,
        dry_run=dry_run,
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
