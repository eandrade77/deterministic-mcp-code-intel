from __future__ import annotations

import ast
import difflib
import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from app.config import display_rel_path, iter_python_files, resolve_target_path, scrub_secrets

_STDLIB_MODULES: frozenset[str] = getattr(sys, "stdlib_module_names", frozenset())

_ROUTE_DECORATOR_ATTRS = {"route", "get", "post", "put", "delete", "patch", "websocket", "head", "options"}
_MCP_DECORATOR_NAMES = {"tool", "_stdio_safe_tool", "mcp.tool"}
_EVENTLET_SENSITIVE_ROOTS: frozenset[str] = frozenset(
    {
        "flask",
        "flask_socketio",
        "flask_sqlalchemy",
        "sqlalchemy",
        "redis",
        "psycopg2",
        "psycopg",
        "requests",
        "urllib3",
        "httpx",
        "socket",
        "ssl",
        "threading",
        "socketio",
        "engineio",
    }
)


def inspect_eventlet_monkey_patch(tree: ast.Module) -> dict[str, Any]:
    """Detect `eventlet.monkey_patch()` placement and pre-patch stdlib/network/web imports."""
    eventlet_aliases: set[str] = {"eventlet"}
    patch_fn_aliases: set[str] = set()

    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "eventlet" and alias.asname:
                    eventlet_aliases.add(alias.asname)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "eventlet":
            for alias in node.names:
                if alias.name == "monkey_patch":
                    patch_fn_aliases.add(alias.asname or "monkey_patch")

    patch_line: int | None = None
    is_top_level = False

    for idx, stmt in enumerate(tree.body):
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            fn = stmt.value.func
            if (
                isinstance(fn, ast.Attribute)
                and isinstance(fn.value, ast.Name)
                and fn.value.id in eventlet_aliases
                and fn.attr == "monkey_patch"
            ) or (isinstance(fn, ast.Name) and fn.id in patch_fn_aliases):
                patch_line = stmt.lineno
                is_top_level = True
                _ = idx
                break

    if patch_line is None:
        for child in ast.walk(tree):
            if isinstance(child, ast.Call):
                fn = child.func
                if (
                    isinstance(fn, ast.Attribute)
                    and isinstance(fn.value, ast.Name)
                    and fn.value.id in eventlet_aliases
                    and fn.attr == "monkey_patch"
                ) or (isinstance(fn, ast.Name) and fn.id in patch_fn_aliases):
                    patch_line = child.lineno
                    is_top_level = False
                    break

    pre_patch_sensitive: list[tuple[int, str]] = []
    if patch_line is not None:
        for node in tree.body:
            if node.lineno >= patch_line:
                break
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in _EVENTLET_SENSITIVE_ROOTS:
                        pre_patch_sensitive.append((node.lineno, alias.name))
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                top = node.module.split(".")[0]
                if top in _EVENTLET_SENSITIVE_ROOTS:
                    pre_patch_sensitive.append((node.lineno, node.module))

    return {
        "monkey_patch_line": patch_line,
        "is_top_level": is_top_level,
        "pre_patch_sensitive_imports": pre_patch_sensitive,
    }


def _read_source(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _cyclomatic_complexity(node: ast.AST) -> int:
    score = 1
    for child in ast.walk(node):
        if isinstance(
            child,
            (
                ast.If,
                ast.For,
                ast.AsyncFor,
                ast.While,
                ast.IfExp,
                ast.ExceptHandler,
                ast.With,
                ast.AsyncWith,
                ast.comprehension,
            ),
        ):
            score += 1
        elif isinstance(child, ast.BoolOp):
            score += max(0, len(child.values) - 1)
        elif hasattr(ast, "MatchCase") and isinstance(child, ast.MatchCase):
            score += 1
    return score


def _unparse_short(node: ast.AST | None, max_len: int = 80) -> str:
    if node is None:
        return ""
    try:
        text = ast.unparse(node)
    except Exception:
        return ""
    text = " ".join(text.split())
    if len(text) > max_len:
        return text[: max_len - 3] + "..."
    return text


def _format_signature(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    args = fn.args
    parts: list[str] = []

    posonly = getattr(args, "posonlyargs", [])
    normal = list(posonly) + list(args.args)
    defaults_offset = len(normal) - len(args.defaults)

    for idx, arg in enumerate(normal):
        piece = arg.arg
        if arg.annotation is not None:
            ann = _unparse_short(arg.annotation, 40)
            if ann:
                piece += f": {ann}"
        if idx >= defaults_offset:
            dval = _unparse_short(args.defaults[idx - defaults_offset], 24)
            piece += f"={dval}" if dval else "=..."
        parts.append(piece)
        if posonly and idx == len(posonly) - 1:
            parts.append("/")

    if args.vararg is not None:
        va = f"*{args.vararg.arg}"
        if args.vararg.annotation:
            va += f": {_unparse_short(args.vararg.annotation, 32)}"
        parts.append(va)
    elif args.kwonlyargs:
        parts.append("*")

    for kw_arg, kw_def in zip(args.kwonlyargs, args.kw_defaults):
        piece = kw_arg.arg
        if kw_arg.annotation is not None:
            piece += f": {_unparse_short(kw_arg.annotation, 32)}"
        if kw_def is not None:
            piece += f"={_unparse_short(kw_def, 24)}"
        parts.append(piece)

    if args.kwarg is not None:
        kwa = f"**{args.kwarg.arg}"
        if args.kwarg.annotation:
            kwa += f": {_unparse_short(args.kwarg.annotation, 32)}"
        parts.append(kwa)

    sig = f"({', '.join(parts)})"
    if fn.returns is not None:
        ret = _unparse_short(fn.returns, 40)
        if ret:
            sig += f" -> {ret}"
    return sig


def _first_doc_line(node: ast.AST, max_len: int = 110) -> str:
    if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
        return ""
    doc = ast.get_docstring(node, clean=True)
    if not doc:
        return ""
    first = doc.strip().splitlines()[0].strip()
    if len(first) > max_len:
        return first[: max_len - 3] + "..."
    return first


def _node_start_line(node: ast.AST) -> int:
    decorators = getattr(node, "decorator_list", None) or []
    lines = [getattr(node, "lineno", 1)]
    for dec in decorators:
        dline = getattr(dec, "lineno", None)
        if dline is not None:
            lines.append(dline)
    return min(lines)


def _is_main_guard(node: ast.If) -> bool:
    test = node.test
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq):
        left_s = _unparse_short(test.left, 30)
        right_s = _unparse_short(test.comparators[0], 30).strip("'\"")
        return left_s == "__name__" and right_s == "__main__"
    return False


def _classify_decorators(decorators: list[ast.expr]) -> tuple[list[str], bool, bool]:
    rendered: list[str] = []
    is_route = False
    is_mcp = False
    for dec in decorators:
        s = _unparse_short(dec, 70)
        if s:
            rendered.append(f"@{s}")
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Attribute) and target.attr in _ROUTE_DECORATOR_ATTRS:
            is_route = True
        if isinstance(target, ast.Name) and target.id in _MCP_DECORATOR_NAMES:
            is_mcp = True
        elif isinstance(target, ast.Attribute) and f"{_unparse_short(target.value)}.{target.attr}" in _MCP_DECORATOR_NAMES:
            is_mcp = True
    return rendered, is_route, is_mcp


def workspace_map(
    path: str = ".",
    workspace: str | None = None,
    max_files: int = 60,
) -> dict[str, Any]:
    """High-level structural X-ray of a Python repository or folder in a single compact response."""
    root = resolve_target_path(path, workspace=workspace, must_exist=True)
    base = root if root.is_dir() else root.parent
    py_files = iter_python_files(root, max_files=1500)

    total_loc = 0
    syntax_errors: list[dict[str, Any]] = []
    external_imports: dict[str, int] = defaultdict(int)
    entrypoints: list[str] = []
    route_files: list[dict[str, Any]] = []
    mcp_tool_files: list[dict[str, Any]] = []
    file_summaries: list[dict[str, Any]] = []
    hotspots: list[dict[str, Any]] = []

    local_top_names = {f.stem for f in py_files}
    if root.is_dir():
        for child in root.iterdir():
            if child.is_dir() and (child / "__init__.py").exists():
                local_top_names.add(child.name)

    for fpath in py_files:
        rel = display_rel_path(fpath, base)
        src = _read_source(fpath)
        loc = src.count("\n") + (1 if src and not src.endswith("\n") else 0)
        total_loc += loc

        try:
            tree = ast.parse(src, filename=rel)
        except SyntaxError as exc:
            syntax_errors.append({"file": rel, "line": exc.lineno or 1, "msg": exc.msg})
            continue

        classes_cnt = 0
        funcs_cnt = 0
        routes_cnt = 0
        mcp_cnt = 0
        has_main = False

        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                classes_cnt += 1
                for sub in node.body:
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        cc = _cyclomatic_complexity(sub)
                        if cc >= 12:
                            hotspots.append(
                                {
                                    "file": rel,
                                    "symbol": f"{node.name}.{sub.name}",
                                    "line": sub.lineno,
                                    "complexity": cc,
                                }
                            )
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                funcs_cnt += 1
                _, is_route, is_mcp = _classify_decorators(node.decorator_list)
                if is_route:
                    routes_cnt += 1
                if is_mcp:
                    mcp_cnt += 1
                cc = _cyclomatic_complexity(node)
                if cc >= 12:
                    hotspots.append(
                        {"file": rel, "symbol": node.name, "line": node.lineno, "complexity": cc}
                    )
            elif isinstance(node, ast.If) and _is_main_guard(node):
                has_main = True

        for subnode in ast.walk(tree):
            if isinstance(subnode, ast.Import):
                for alias in subnode.names:
                    top = alias.name.split(".")[0]
                    if top and top not in _STDLIB_MODULES and top not in local_top_names:
                        external_imports[top] += 1
            elif isinstance(subnode, ast.ImportFrom) and subnode.level == 0 and subnode.module:
                top = subnode.module.split(".")[0]
                if top and top not in _STDLIB_MODULES and top not in local_top_names:
                    external_imports[top] += 1

        if has_main:
            entrypoints.append(rel)
        if routes_cnt:
            route_files.append({"file": rel, "routes": routes_cnt})
        if mcp_cnt:
            mcp_tool_files.append({"file": rel, "tools": mcp_cnt})

        file_summaries.append(
            {
                "file": rel,
                "loc": loc,
                "classes": classes_cnt,
                "funcs": funcs_cnt,
            }
        )

    file_summaries.sort(key=lambda x: x["loc"], reverse=True)
    hotspots.sort(key=lambda x: x["complexity"], reverse=True)
    top_deps = sorted(external_imports.items(), key=lambda kv: kv[1], reverse=True)[:20]

    return {
        "root": root.as_posix(),
        "python_files": len(py_files),
        "total_loc": total_loc,
        "top_external_deps": [f"{pkg}({cnt})" for pkg, cnt in top_deps],
        "entrypoints": entrypoints[:25],
        "http_route_files": route_files[:20],
        "mcp_tool_files": mcp_tool_files[:20],
        "complexity_hotspots": hotspots[:15],
        "largest_files": file_summaries[: max(1, min(max_files, 120))],
        "syntax_errors": syntax_errors[:10],
    }


def file_outline(
    file_path: str,
    workspace: str | None = None,
    include_private: bool = False,
    include_docstrings: bool = True,
) -> dict[str, Any]:
    """Return an AST skeleton of a Python file (~90-96% fewer tokens than reading the full file)."""
    fpath = resolve_target_path(file_path, workspace=workspace, must_exist=True)
    if not fpath.is_file():
        raise ValueError(f"Expected a Python file, got directory: '{file_path}'")

    src = _read_source(fpath)
    total_lines = len(src.splitlines())
    rel = display_rel_path(fpath, fpath.parent)

    try:
        tree = ast.parse(src, filename=fpath.name)
    except SyntaxError as exc:
        return {
            "file": fpath.as_posix(),
            "lines": total_lines,
            "syntax_error": {"line": exc.lineno or 1, "col": exc.offset or 0, "msg": exc.msg},
        }

    imports: list[str] = []
    constants: list[str] = []
    classes: list[dict[str, Any]] = []
    functions: list[dict[str, Any]] = []
    has_main = False

    for node in tree.body:
        if isinstance(node, ast.Import):
            names = ", ".join(
                f"{a.name} as {a.asname}" if a.asname else a.name for a in node.names
            )
            imports.append(names)
        elif isinstance(node, ast.ImportFrom):
            prefix = "." * node.level + (node.module or "")
            names = ", ".join(a.name for a in node.names[:8])
            if len(node.names) > 8:
                names += f", ...(+{len(node.names) - 8})"
            imports.append(f"{prefix}: {names}")
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name):
                    if not include_private and t.id.startswith("_") and not t.id.isupper():
                        continue
                    constants.append(f"{t.id} (L{node.lineno})")
        elif isinstance(node, ast.ClassDef):
            if not include_private and node.name.startswith("_"):
                continue
            bases = [_unparse_short(b, 36) for b in node.bases if _unparse_short(b, 36)]
            methods: list[dict[str, Any]] = []
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if (
                        not include_private
                        and item.name.startswith("_")
                        and not (item.name.startswith("__") and item.name.endswith("__"))
                    ):
                        continue
                    decs, _, _ = _classify_decorators(item.decorator_list)
                    m_entry: dict[str, Any] = {
                        "name": item.name,
                        "sig": _format_signature(item),
                        "lines": f"L{_node_start_line(item)}-L{item.end_lineno or item.lineno}",
                    }
                    if isinstance(item, ast.AsyncFunctionDef):
                        m_entry["async"] = True
                    if decs:
                        m_entry["decorators"] = decs
                    cc = _cyclomatic_complexity(item)
                    if cc >= 6:
                        m_entry["complexity"] = cc
                    if include_docstrings:
                        doc = _first_doc_line(item)
                        if doc:
                            m_entry["doc"] = doc
                    methods.append(m_entry)

            cls_entry: dict[str, Any] = {
                "name": node.name,
                "bases": bases,
                "lines": f"L{_node_start_line(node)}-L{node.end_lineno or node.lineno}",
                "methods": methods,
            }
            if include_docstrings:
                cdoc = _first_doc_line(node)
                if cdoc:
                    cls_entry["doc"] = cdoc
            classes.append(cls_entry)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not include_private and node.name.startswith("_"):
                continue
            decs, _, _ = _classify_decorators(node.decorator_list)
            fn_entry: dict[str, Any] = {
                "name": node.name,
                "sig": _format_signature(node),
                "lines": f"L{_node_start_line(node)}-L{node.end_lineno or node.lineno}",
            }
            if isinstance(node, ast.AsyncFunctionDef):
                fn_entry["async"] = True
            if decs:
                fn_entry["decorators"] = decs
            cc = _cyclomatic_complexity(node)
            if cc >= 6:
                fn_entry["complexity"] = cc
            if include_docstrings:
                fdoc = _first_doc_line(node)
                if fdoc:
                    fn_entry["doc"] = fdoc
            functions.append(fn_entry)
        elif isinstance(node, ast.If) and _is_main_guard(node):
            has_main = True

    result: dict[str, Any] = {
        "file": rel,
        "lines": total_lines,
        "imports_count": len(imports),
        "imports": imports[:30],
        "globals": constants[:25],
        "classes": classes,
        "functions": functions,
        "has_main": has_main,
    }
    patch_info = inspect_eventlet_monkey_patch(tree)
    if patch_info["monkey_patch_line"] is not None:
        result["eventlet_monkey_patch_line"] = patch_info["monkey_patch_line"]
    if include_docstrings:
        mdoc = _first_doc_line(tree)
        if mdoc:
            result["module_doc"] = mdoc
    return result


def read_symbol(
    file_path: str,
    symbol: str,
    workspace: str | None = None,
    include_context_lines: int = 0,
) -> dict[str, Any]:
    """Surgically extract only the exact lines of one or more symbols (e.g. 'my_fn' or 'MyClass.method')."""
    fpath = resolve_target_path(file_path, workspace=workspace, must_exist=True)
    src = _read_source(fpath)
    lines = src.splitlines()
    tree = ast.parse(src, filename=fpath.name)

    symbol_index: dict[str, tuple[int, int, str]] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbol_index[node.name] = (_node_start_line(node), node.end_lineno or node.lineno, "function")
        elif isinstance(node, ast.ClassDef):
            symbol_index[node.name] = (_node_start_line(node), node.end_lineno or node.lineno, "class")
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    qual = f"{node.name}.{sub.name}"
                    symbol_index[qual] = (_node_start_line(sub), sub.end_lineno or sub.lineno, "method")
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name):
                    symbol_index[t.id] = (node.lineno, node.end_lineno or node.lineno, "global")

    requested = [s.strip() for s in symbol.split(",") if s.strip()]
    matches: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    ctx = max(0, min(include_context_lines, 20))

    for req in requested:
        target_key = req
        if target_key not in symbol_index:
            # Allow unqualified method lookup if unique across classes
            method_candidates = [k for k in symbol_index if k.endswith(f".{req}")]
            if len(method_candidates) == 1:
                target_key = method_candidates[0]

        if target_key in symbol_index:
            start_l, end_l, kind = symbol_index[target_key]
            s_idx = max(1, start_l - ctx)
            e_idx = min(len(lines), end_l + ctx)
            numbered = "\n".join(
                f"{ln:4d}: {scrub_secrets(lines[ln - 1])}" for ln in range(s_idx, e_idx + 1)
            )
            matches.append(
                {
                    "symbol": target_key,
                    "kind": kind,
                    "start_line": s_idx,
                    "end_line": e_idx,
                    "code": numbered,
                }
            )
        else:
            suggestions = difflib.get_close_matches(req, list(symbol_index.keys()), n=5, cutoff=0.6)
            missing.append({"requested": req, "suggestions": suggestions})

    return {
        "file": fpath.name,
        "total_file_lines": len(lines),
        "matches": matches,
        "missing": missing,
    }


def find_references(
    symbol: str,
    path: str = ".",
    workspace: str | None = None,
    include_definitions: bool = True,
    max_results: int = 60,
) -> dict[str, Any]:
    """AST-verified symbol search across Python files (ignores comments and string literals)."""
    target = symbol.strip()
    if not target:
        raise ValueError("symbol must not be empty")

    root = resolve_target_path(path, workspace=workspace, must_exist=True)
    base = root if root.is_dir() else root.parent
    py_files = iter_python_files(root, max_files=1500)

    hits: list[dict[str, Any]] = []
    counts = {"def": 0, "import": 0, "call": 0, "ref": 0}
    total_hits = 0

    for fpath in py_files:
        src = _read_source(fpath)
        # Fast pre-filter before parsing AST
        if target not in src:
            continue

        try:
            tree = ast.parse(src, filename=fpath.name)
        except SyntaxError:
            continue

        src_lines = src.splitlines()
        rel = display_rel_path(fpath, base)
        call_node_ids: set[int] = set()
        recorded_lines_roles: set[tuple[int, str]] = set()

        def _record(lineno: int, role: str) -> None:
            nonlocal total_hits
            if role == "def" and not include_definitions:
                return
            key = (lineno, role)
            if key in recorded_lines_roles:
                return
            recorded_lines_roles.add(key)
            counts[role] = counts.get(role, 0) + 1
            total_hits += 1
            if len(hits) < max_results:
                snippet = src_lines[lineno - 1].strip() if 1 <= lineno <= len(src_lines) else ""
                if len(snippet) > 120:
                    snippet = snippet[:117] + "..."
                hits.append(
                    {
                        "file": rel,
                        "line": lineno,
                        "role": role,
                        "code": scrub_secrets(snippet),
                    }
                )

        # First pass: definitions, imports, and calls
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name == target:
                    _record(node.lineno, "def")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[-1] == target or alias.asname == target:
                        _record(node.lineno, "import")
            elif isinstance(node, ast.ImportFrom):
                if node.module and node.module.split(".")[-1] == target:
                    _record(node.lineno, "import")
                for alias in node.names:
                    if alias.name == target or alias.asname == target:
                        _record(node.lineno, "import")
            elif isinstance(node, ast.Call):
                fn = node.func
                if isinstance(fn, ast.Name) and fn.id == target:
                    call_node_ids.add(id(fn))
                    _record(fn.lineno, "call")
                elif isinstance(fn, ast.Attribute) and fn.attr == target:
                    call_node_ids.add(id(fn))
                    _record(fn.lineno, "call")

        # Second pass: other name/attribute references
        for node in ast.walk(tree):
            if id(node) in call_node_ids:
                continue
            if isinstance(node, ast.Name) and node.id == target:
                if (node.lineno, "def") not in recorded_lines_roles and (
                    node.lineno,
                    "import",
                ) not in recorded_lines_roles:
                    _record(node.lineno, "ref")
            elif isinstance(node, ast.Attribute) and node.attr == target:
                _record(node.lineno, "ref")

    return {
        "symbol": target,
        "scanned_files": len(py_files),
        "total_hits": total_hits,
        "truncated": total_hits > len(hits),
        "counts": counts,
        "hits": hits,
    }


def _module_candidates_for_file(fpath: Path, ws_root: Path) -> set[str]:
    """Compute dotted module names by which `fpath` may be imported inside `ws_root`."""
    rel = fpath.resolve().relative_to(ws_root.resolve())
    parts = list(rel.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    if not parts:
        return set()

    names: set[str] = {".".join(parts), parts[-1]}
    # Also handle common subfolder pythonpaths (like trabalho/ or tools/*/app/)
    for idx in range(1, len(parts)):
        names.add(".".join(parts[idx:]))
    return names


def impact_graph(
    file_path: str,
    workspace_path: str = ".",
    workspace: str | None = None,
) -> dict[str, Any]:
    """Compute forward and reverse module dependencies + imported symbols to assess blast radius before editing."""
    target_file = resolve_target_path(file_path, workspace=workspace, must_exist=True)
    ws_root = resolve_target_path(workspace_path, workspace=workspace, must_exist=True)
    if ws_root.is_file():
        ws_root = ws_root.parent

    py_files = iter_python_files(ws_root, max_files=1500)
    module_map: dict[str, Path] = {}
    file_to_rel: dict[Path, str] = {}

    for pf in py_files:
        p_res = pf.resolve()
        rel = display_rel_path(p_res, ws_root)
        file_to_rel[p_res] = rel
        rel_parts = list(p_res.relative_to(ws_root.resolve()).with_suffix("").parts)
        if rel_parts and rel_parts[-1] == "__init__":
            rel_parts = rel_parts[:-1]
        if rel_parts:
            full_mod = ".".join(rel_parts)
            module_map[full_mod] = p_res
            # Index uniquely named leaf modules too (for scripts in flat folders like trabalho/)
            leaf = rel_parts[-1]
            if leaf not in module_map:
                module_map[leaf] = p_res

    forward_edges: dict[Path, set[Path]] = defaultdict(set)
    reverse_edges: dict[Path, set[Path]] = defaultdict(set)
    external_of_target: set[str] = set()
    symbols_imported_from_target: dict[str, list[str]] = defaultdict(list)

    target_res = target_file.resolve()
    target_mod_names = _module_candidates_for_file(target_res, ws_root)

    for pf in py_files:
        p_res = pf.resolve()
        src = _read_source(p_res)
        try:
            tree = ast.parse(src, filename=pf.name)
        except SyntaxError:
            continue

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    mod_name = alias.name
                    dep = _resolve_internal_module(mod_name, module_map)
                    if dep is not None and dep != p_res:
                        forward_edges[p_res].add(dep)
                        reverse_edges[dep].add(p_res)
                    elif p_res == target_res:
                        top = mod_name.split(".")[0]
                        if top not in _STDLIB_MODULES:
                            external_of_target.add(top)
            elif isinstance(node, ast.ImportFrom):
                mod_name = node.module or ""
                if node.level > 0:
                    base_dir = p_res.parent
                    for _ in range(node.level - 1):
                        base_dir = base_dir.parent
                    candidate_rel = (
                        (base_dir / mod_name.replace(".", "/")) if mod_name else base_dir
                    )
                    try:
                        rel_parts = list(candidate_rel.resolve().relative_to(ws_root.resolve()).parts)
                        mod_name = ".".join(rel_parts)
                    except ValueError:
                        pass

                # Always check `from pkg import submodule` first (even when pkg/__init__.py exists!)
                matched_submodules = False
                if mod_name:
                    for alias in node.names:
                        sub_key = f"{mod_name}.{alias.name}"
                        if sub_key in module_map:
                            sub_dep = module_map[sub_key]
                            matched_submodules = True
                            if sub_dep != p_res:
                                forward_edges[p_res].add(sub_dep)
                                reverse_edges[sub_dep].add(p_res)
                                if sub_dep == target_res:
                                    caller_rel = file_to_rel.get(p_res, p_res.name)
                                    symbols_imported_from_target[alias.name].append(caller_rel)

                dep = _resolve_internal_module(mod_name, module_map)
                if dep is not None and dep != p_res:
                    forward_edges[p_res].add(dep)
                    reverse_edges[dep].add(p_res)
                    if dep == target_res and not matched_submodules:
                        caller_rel = file_to_rel.get(p_res, p_res.name)
                        for alias in node.names:
                            symbols_imported_from_target[alias.name].append(caller_rel)
                elif not matched_submodules and p_res == target_res and mod_name:
                    top = mod_name.split(".")[0]
                    if top not in _STDLIB_MODULES and top not in target_mod_names:
                        external_of_target.add(top)

    direct_importers = sorted(file_to_rel[p] for p in reverse_edges.get(target_res, set()))
    direct_local_deps = sorted(file_to_rel[p] for p in forward_edges.get(target_res, set()))

    # BFS for transitive blast radius
    visited: set[Path] = {target_res}
    queue: deque[Path] = deque(reverse_edges.get(target_res, set()))
    transitive: list[str] = []
    while queue:
        curr = queue.popleft()
        if curr in visited:
            continue
        visited.add(curr)
        rel_c = file_to_rel.get(curr, curr.name)
        if rel_c not in direct_importers:
            transitive.append(rel_c)
        for nxt in reverse_edges.get(curr, set()):
            if nxt not in visited:
                queue.append(nxt)

    # Detect immediate mutual cycles involving target_res
    cycles = sorted(
        file_to_rel[p]
        for p in forward_edges.get(target_res, set())
        if target_res in forward_edges.get(p, set())
    )

    return {
        "target_file": file_to_rel.get(target_res, display_rel_path(target_res, ws_root)),
        "imports_local": direct_local_deps,
        "imports_external": sorted(external_of_target),
        "imported_by_direct": direct_importers,
        "imported_by_transitive": sorted(transitive)[:50],
        "used_symbols_by_importers": {
            sym: sorted(set(callers))[:10]
            for sym, callers in sorted(symbols_imported_from_target.items())
        },
        "circular_dependencies": cycles,
        "blast_radius_files": len(direct_importers) + len(transitive),
    }


def _resolve_internal_module(mod_name: str, module_map: dict[str, Path]) -> Path | None:
    if not mod_name:
        return None
    if mod_name in module_map:
        return module_map[mod_name]
    parts = mod_name.split(".")
    for end in range(len(parts) - 1, 0, -1):
        prefix = ".".join(parts[:end])
        if prefix in module_map:
            return module_map[prefix]
    return None
