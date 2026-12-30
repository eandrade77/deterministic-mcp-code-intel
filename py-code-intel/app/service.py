from __future__ import annotations

import importlib.metadata
import sys
from typing import Any

from app import ast_engine, diagnostics_engine, refactor_engine
from app.config import DEFAULT_WORKSPACE, SERVICE_VERSION, get_allowed_roots


def _pkg_ver(pkg: str) -> str:
    try:
        return importlib.metadata.version(pkg)
    except importlib.metadata.PackageNotFoundError:
        return "not-installed"


def health_info() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "py-code-intel",
        "version": SERVICE_VERSION,
        "python": sys.version.split()[0],
        "default_workspace": DEFAULT_WORKSPACE.as_posix(),
        "allowed_roots": [r.as_posix() for r in get_allowed_roots()],
        "engines": {
            "ruff": _pkg_ver("ruff"),
            "basedpyright": _pkg_ver("basedpyright"),
            "vulture": _pkg_ver("vulture"),
            "bandit": _pkg_ver("bandit"),
            "rope": _pkg_ver("rope"),
            "libcst": _pkg_ver("libcst"),
            "pytest": _pkg_ver("pytest"),
        },
    }


workspace_map = ast_engine.workspace_map
file_outline = ast_engine.file_outline
read_symbol = ast_engine.read_symbol
find_references = ast_engine.find_references
impact_graph = ast_engine.impact_graph
diagnose = diagnostics_engine.diagnose
run_tests = diagnostics_engine.run_tests
refactor_rename = refactor_engine.refactor_rename
