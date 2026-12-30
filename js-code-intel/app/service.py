from __future__ import annotations

import importlib.metadata
import shutil
import subprocess
import sys
from typing import Any

from app import diagnostics_engine, js_ast_engine, refactor_engine
from app.config import DEFAULT_WORKSPACE, SERVICE_VERSION, get_allowed_roots


def _pkg_ver(pkg: str) -> str:
    try:
        return importlib.metadata.version(pkg)
    except importlib.metadata.PackageNotFoundError:
        return "not-installed"


def _cli_ver(cmd: list[str]) -> str:
    if not shutil.which(cmd[0]):
        return "not-installed"
    try:
        out = subprocess.check_output(cmd, text=True, timeout=5).strip()
        return out.splitlines()[0].strip()
    except Exception:
        return "unknown"


def health_info() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "js-code-intel",
        "version": SERVICE_VERSION,
        "python": sys.version.split()[0],
        "node": _cli_ver(["node", "--version"]),
        "default_workspace": DEFAULT_WORKSPACE.as_posix(),
        "allowed_roots": [r.as_posix() for r in get_allowed_roots()],
        "engines": {
            "tree_sitter": _pkg_ver("tree-sitter"),
            "tree_sitter_javascript": _pkg_ver("tree-sitter-javascript"),
            "tree_sitter_typescript": _pkg_ver("tree-sitter-typescript"),
            "biome": _cli_ver(["biome", "--version"]),
        },
    }


workspace_map = js_ast_engine.workspace_map
file_outline = js_ast_engine.file_outline
read_symbol = js_ast_engine.read_symbol
find_references = js_ast_engine.find_references
impact_graph = js_ast_engine.impact_graph
protocol_map = js_ast_engine.protocol_map
diagnose = diagnostics_engine.diagnose
run_tests = diagnostics_engine.run_tests
refactor_rename = refactor_engine.refactor_rename
