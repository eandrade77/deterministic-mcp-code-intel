from __future__ import annotations

import contextlib
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel, Field

from app import dashboard_ui, discovery, service, telemetry
from app.config import SERVICE_VERSION
from app.mcp_server import mcp


class WorkspaceMapRequest(BaseModel):
    path: str = Field(".", description="Target repository or folder (Windows, Linux mount, or relative path).")
    workspace: str | None = Field(None, description="Optional workspace folder name or path.")
    max_files: int = Field(60, description="Max largest files to return (1..120).")


class OutlineRequest(BaseModel):
    file_path: str = Field(..., description="Windows, container, or workspace-relative .py path.")
    workspace: str | None = Field(None, description="Optional workspace folder name or path.")
    include_private: bool = False
    include_docstrings: bool = True


class ReadSymbolRequest(BaseModel):
    file_path: str = Field(..., description="Python file containing the target symbol(s).")
    symbol: str = Field(..., description="Function, Class, Class.method, or comma-separated list.")
    workspace: str | None = None
    include_context_lines: int = 0


class FindReferencesRequest(BaseModel):
    symbol: str = Field(..., description="Exact Python identifier to search via AST.")
    path: str = "."
    workspace: str | None = None
    include_definitions: bool = True
    max_results: int = 60


class ImpactGraphRequest(BaseModel):
    file_path: str = Field(..., description="Target .py module being analyzed.")
    workspace_path: str = Field(".", description="Project root to scan for reverse importers.")
    workspace: str | None = None


class DiagnoseRequest(BaseModel):
    path: str = "."
    workspace: str | None = None
    select_tools: str = Field("ruff,pyright,deadcode,security", description="Comma-separated analyzers.")
    autofix: bool = Field(False, description="Run `ruff check --fix` before reporting remaining issues.")
    max_issues: int = 50


class RunTestsRequest(BaseModel):
    target: str = "."
    workspace: str | None = None
    k_filter: str = ""
    max_failures: int = 5
    timeout_sec: int = 60


class RefactorRenameRequest(BaseModel):
    path: str = Field(..., description="Project directory or file scope.")
    old_name: str = Field(..., description="Existing Python identifier.")
    new_name: str = Field(..., description="New Python identifier.")
    workspace: str | None = None
    file_path: str = Field("", description="Optional focus file for Rope semantic rename (with `line`).")
    line: int | None = Field(None, description="Optional 1-based line number of symbol in `file_path`.")
    dry_run: bool = Field(True, description="Preview unified diff without writing files when True.")


@contextlib.asynccontextmanager
async def _lifespan(_app: FastAPI):
    sm = getattr(mcp, "session_manager", None)
    if sm is not None and not getattr(sm, "_has_started", False):
        async with sm.run():
            yield
    else:
        yield


app = FastAPI(
    title="py-code-intel — Local Python Code Intelligence MCP & REST Server",
    version=SERVICE_VERSION,
    description=discovery.MCP_INSTRUCTIONS,
    lifespan=_lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:8788",
        "http://127.0.0.1:8789",
        "http://localhost:8788",
        "http://localhost:8789",
    ],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


def _call(tool_name: str, fn, **kwargs) -> Any:
    try:
        return telemetry.execute_with_telemetry("rest_api", tool_name, fn, **kwargs)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/", tags=["discovery"], summary="Universal AI & MCP Service Discovery Manifest")
@app.get("/.well-known/mcp.json", tags=["discovery"], summary="Well-Known MCP Discovery Manifest")
def get_discovery_manifest() -> dict[str, Any]:
    return discovery.build_discovery_manifest()


@app.get(
    "/dashboard",
    tags=["telemetry"],
    response_class=HTMLResponse,
    summary="Operational Zero-Content Telemetry Dashboard (UI)",
)
def get_dashboard() -> HTMLResponse:
    return HTMLResponse(
        content=dashboard_ui.render_dashboard_html(default_service="py-code-intel", current_port=8788),
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@app.get(
    "/api/v1/stats",
    tags=["telemetry"],
    summary="Aggregated Zero-Content Operational Statistics (JSON)",
)
def get_stats(
    window_hours: int = Query(72, ge=0, le=8760, description="Time window in hours (0 = all time)."),
) -> dict[str, Any]:
    return telemetry.query_stats(service_name="py-code-intel", window_hours=window_hours)


@app.get(
    "/ai-docs",
    tags=["discovery"],
    response_class=PlainTextResponse,
    summary="Self-Contained Markdown Usage & Connection Guide for Any AI Agent",
)
def get_ai_docs() -> PlainTextResponse:
    return PlainTextResponse(
        content=discovery.build_markdown_guide(),
        media_type="text/markdown; charset=utf-8",
    )


@app.get("/health", tags=["discovery"], summary="Container Health & Discovery Pointers")
def get_health() -> dict[str, Any]:
    info = service.health_info()
    info["discovery"] = {
        "dashboard_ui": f"{discovery.BASE_HTTP_URL}/dashboard",
        "telemetry_stats_json": f"{discovery.BASE_HTTP_URL}/api/v1/stats",
        "manifest": f"{discovery.BASE_HTTP_URL}/.well-known/mcp.json",
        "ai_docs_markdown": f"{discovery.BASE_HTTP_URL}/ai-docs",
        "openapi_json": f"{discovery.BASE_HTTP_URL}/openapi.json",
        "mcp_streamable_http": f"{discovery.BASE_HTTP_URL}/mcp",
        "mcp_stdio": "docker exec -i py-code-intel python -m app.mcp_server",
    }
    return info


@app.post("/api/v1/workspace-map", tags=["code-intel"])
def post_workspace_map(req: WorkspaceMapRequest) -> dict[str, Any]:
    return _call("py_workspace_map", service.workspace_map, **req.model_dump())


@app.post("/api/v1/outline", tags=["code-intel"])
def post_outline(req: OutlineRequest) -> dict[str, Any]:
    return _call("py_outline", service.file_outline, **req.model_dump())


@app.post("/api/v1/read-symbol", tags=["code-intel"])
def post_read_symbol(req: ReadSymbolRequest) -> dict[str, Any]:
    return _call("py_read_symbol", service.read_symbol, **req.model_dump())


@app.post("/api/v1/references", tags=["code-intel"])
def post_references(req: FindReferencesRequest) -> dict[str, Any]:
    return _call("py_find_references", service.find_references, **req.model_dump())


@app.post("/api/v1/impact-graph", tags=["code-intel"])
def post_impact_graph(req: ImpactGraphRequest) -> dict[str, Any]:
    return _call("py_impact_graph", service.impact_graph, **req.model_dump())


@app.post("/api/v1/diagnose", tags=["diagnostics"])
def post_diagnose(req: DiagnoseRequest) -> dict[str, Any]:
    return _call("py_diagnose", service.diagnose, **req.model_dump())


@app.post("/api/v1/run-tests", tags=["diagnostics"])
def post_run_tests(req: RunTestsRequest) -> dict[str, Any]:
    return _call("py_run_tests", service.run_tests, **req.model_dump())


@app.post("/api/v1/refactor-rename", tags=["refactoring"])
def post_refactor_rename(req: RefactorRenameRequest) -> dict[str, Any]:
    return _call("py_refactor_rename", service.refactor_rename, **req.model_dump())


app.mount("/mcp", mcp.streamable_http_app())
