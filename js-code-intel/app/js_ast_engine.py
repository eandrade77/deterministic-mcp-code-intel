from __future__ import annotations

import difflib
import json
import re
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

import tree_sitter_javascript as tsjs
import tree_sitter_typescript as tsts
from tree_sitter import Language, Node, Parser

from app.config import (
    HTML_EXTENSIONS,
    display_rel_path,
    iter_js_files,
    resolve_target_path,
    scrub_secrets,
)

JS_LANG = Language(tsjs.language())
TS_LANG = Language(tsts.language_typescript())
TSX_LANG = Language(tsts.language_tsx())

_SCRIPT_TAG_RE = re.compile(
    r"(<script\b[^>]*>)([\s\S]*?)(</script>)",
    re.IGNORECASE,
)
_SCRIPT_SRC_ATTR_RE = re.compile(r"\bsrc\s*=", re.IGNORECASE)
_GLSL_UNIFORM_RE = re.compile(r"\buniform\s+\w+\s+([A-Za-z_]\w*)")
_ROOT_NS_ASSIGN_RE = re.compile(r"\b(?:root|window|globalThis)\.([A-Z]\w+)\s*=")
_ROOT_NS_READ_RE = re.compile(r"\b(?:root|window|globalThis)\.([A-Z]\w+)\b")
_API_PATH_RE = re.compile(r"['\"`](/api/[a-zA-Z0-9_\-/:.*]+)['\"`]")
_WS_CASE_RE = re.compile(
    r"""(?:case\s+['"]([a-z][a-z0-9_]{2,40})['"]\s*:|(?:msg|data|payload|packet|ev)\.type\s*===\s*['"]([a-z][a-z0-9_]{2,40})['"])"""
)
_WS_SEND_TYPE_RE = re.compile(
    r"""(?:send\w*|broadcast\w*|postMessage|wsSend)\s*\([^;\n]{0,120}?\btype\s*:\s*['"]([a-z][a-z0-9_]{2,40})['"]"""
)

_BRANCH_NODE_TYPES: frozenset[str] = frozenset(
    {
        "if_statement",
        "for_statement",
        "for_in_statement",
        "while_statement",
        "do_statement",
        "switch_case",
        "catch_clause",
        "ternary_expression",
    }
)


def get_language_for_path(fpath: Path) -> Language:
    ext = fpath.suffix.lower()
    if ext == ".tsx":
        return TSX_LANG
    if ext == ".ts":
        return TS_LANG
    return JS_LANG


def extract_parsable_js(raw_text: str, fpath: Path) -> tuple[str, list[tuple[int, int]]]:
    """For HTML files, mask everything outside inline `<script>` tags into line-preserving newlines.
    Returns `(js_text, script_line_ranges_1based)`. For JS/TS files, returns `(raw_text, [(1, total_lines)])`.
    """
    total_lines = max(1, len(raw_text.splitlines()))
    if fpath.suffix.lower() not in HTML_EXTENSIONS:
        return raw_text, [(1, total_lines)]

    chars = list(raw_text)
    keep_spans: list[tuple[int, int]] = []
    line_ranges: list[tuple[int, int]] = []

    for match in _SCRIPT_TAG_RE.finditer(raw_text):
        open_tag, body, _ = match.group(1), match.group(2), match.group(3)
        if _SCRIPT_SRC_ATTR_RE.search(open_tag):
            continue
        stripped = body.strip()
        if not stripped or (stripped.startswith("/*INLINE_") and stripped.endswith("*/")):
            continue
        b_start, b_end = match.start(2), match.end(2)
        keep_spans.append((b_start, b_end))
        start_line = raw_text.count("\n", 0, b_start) + 1
        end_line = raw_text.count("\n", 0, b_end) + 1
        line_ranges.append((start_line, end_line))

    keep_mask = bytearray(len(raw_text))
    for s, e in keep_spans:
        for idx in range(s, e):
            keep_mask[idx] = 1

    for idx, ch in enumerate(chars):
        if not keep_mask[idx] and ch not in ("\n", "\r"):
            chars[idx] = " "

    return "".join(chars), line_ranges


def parse_file_ast(fpath: Path) -> tuple[str, bytes, Node, list[tuple[int, int]]]:
    raw_text = fpath.read_text(encoding="utf-8", errors="replace")
    js_text, script_ranges = extract_parsable_js(raw_text, fpath)
    src_bytes = js_text.encode("utf-8")
    parser = Parser(get_language_for_path(fpath))
    tree = parser.parse(src_bytes)
    return raw_text, src_bytes, tree.root_node, script_ranges


def _node_text(node: Node | None, src_bytes: bytes) -> str:
    if node is None:
        return ""
    return src_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _cyclomatic_complexity(node: Node, src_bytes: bytes) -> int:
    score = 1
    stack = [node]
    while stack:
        curr = stack.pop()
        ntype = curr.type
        if ntype in _BRANCH_NODE_TYPES:
            score += 1
        elif ntype == "binary_expression":
            op_node = curr.child_by_field_name("operator")
            if op_node is not None:
                op = _node_text(op_node, src_bytes)
                if op in ("&&", "||", "??"):
                    score += 1
        stack.extend(curr.children)
    return score


def _unwrap_parens(node: Node | None) -> Node | None:
    curr = node
    while curr is not None and curr.type == "parenthesized_expression":
        named = curr.named_children
        curr = named[0] if named else None
    return curr


def _extract_iife_body(stmt: Node) -> Node | None:
    """If `stmt` is a top-level IIFE `(function(root){ ... })(window)`, return its `statement_block`."""
    if stmt.type != "expression_statement" or not stmt.named_children:
        return None
    expr = _unwrap_parens(stmt.named_children[0])
    if expr is None:
        return None
    if expr.type == "unary_expression":
        arg = expr.child_by_field_name("argument")
        expr = _unwrap_parens(arg)
    if expr is None or expr.type != "call_expression":
        return None
    fn = _unwrap_parens(expr.child_by_field_name("function"))
    if fn is not None and fn.type in {"function_expression", "arrow_function"}:
        body = fn.child_by_field_name("body")
        if body is not None and body.type == "statement_block":
            return body
    return None


def _format_params(fn_node: Node, src_bytes: bytes) -> str:
    params = fn_node.child_by_field_name("parameters")
    if params is None:
        single = fn_node.child_by_field_name("parameter")
        if single is not None:
            return f"({_node_text(single, src_bytes).strip()})"
        return "()"
    txt = " ".join(_node_text(params, src_bytes).split())
    if len(txt) > 90:
        txt = txt[:87] + "...)"
    return txt


def _is_async_fn(fn_node: Node, src_bytes: bytes) -> bool:
    head = _node_text(fn_node, src_bytes)[:24].lstrip()
    return head.startswith("async ")


def _preceding_jsdoc_line(raw_lines: list[str], start_line_1based: int) -> str:
    idx = start_line_1based - 2
    while idx >= 0 and not raw_lines[idx].strip():
        idx -= 1
    if idx < 0:
        return ""
    line = raw_lines[idx].strip()
    if line.startswith("//"):
        cleaned = line.lstrip("/").strip()
        return cleaned[:110]
    if line.endswith("*/"):
        for back in range(idx, max(-1, idx - 12), -1):
            bline = raw_lines[back].strip().lstrip("/*").rstrip("*/").strip()
            if bline and not bline.startswith("@"):
                return bline[:110]
    return ""


def workspace_map(
    path: str = ".",
    workspace: str | None = None,
    max_files: int = 60,
) -> dict[str, Any]:
    """High-level structural X-ray of a JavaScript / Node.js / HTML / WebGL2 repository."""
    root = resolve_target_path(path, workspace=workspace, must_exist=True)
    base = root if root.is_dir() else root.parent
    files, skipped_bundles = iter_js_files(root, include_html=True, max_files=1500)

    ext_counts: dict[str, int] = defaultdict(int)
    total_loc = 0
    global_namespaces: list[dict[str, str]] = []
    glsl_shaders: list[dict[str, Any]] = []
    hotspots: list[dict[str, Any]] = []
    file_summaries: list[dict[str, Any]] = []
    api_routes_count = 0
    ws_types: set[str] = set()

    pkg_info: dict[str, Any] = {}
    pkg_json = base / "package.json"
    if pkg_json.exists():
        try:
            pdata = json.loads(pkg_json.read_text(encoding="utf-8"))
            pkg_info = {
                "name": pdata.get("name", ""),
                "engines": pdata.get("engines", {}),
                "scripts": list((pdata.get("scripts") or {}).keys()),
                "dependencies": list((pdata.get("dependencies") or {}).keys()),
                "devDependencies": list((pdata.get("devDependencies") or {}).keys()),
            }
        except Exception:
            pass

    for fpath in files:
        rel = display_rel_path(fpath, base)
        ext = fpath.suffix.lower()
        ext_counts[ext] += 1

        raw_text, src_bytes, root_node, script_ranges = parse_file_ast(fpath)
        if ext in HTML_EXTENSIONS and not script_ranges:
            continue

        loc = raw_text.count("\n") + (1 if raw_text and not raw_text.endswith("\n") else 0)
        total_loc += loc

        for ns_match in _ROOT_NS_ASSIGN_RE.finditer(raw_text):
            global_namespaces.append({"namespace": ns_match.group(1), "file": rel})

        api_routes_count += len(set(_API_PATH_RE.findall(raw_text)))
        for m in _WS_CASE_RE.finditer(raw_text):
            ws_types.add(m.group(1) or m.group(2))

        funcs_cnt = 0
        classes_cnt = 0
        shaders_in_file = 0

        # Collect function complexity & shader counts
        stack = [root_node]
        while stack:
            curr = stack.pop()
            ctype = curr.type
            if ctype in {"function_declaration", "generator_function_declaration", "method_definition"}:
                funcs_cnt += 1
                name_node = curr.child_by_field_name("name")
                fname = _node_text(name_node, src_bytes) or "<anon>"
                cc = _cyclomatic_complexity(curr, src_bytes)
                if cc >= 18:
                    hotspots.append(
                        {
                            "file": rel,
                            "symbol": fname,
                            "line": curr.start_point[0] + 1,
                            "complexity": cc,
                        }
                    )
            elif ctype == "class_declaration":
                classes_cnt += 1
            elif ctype == "variable_declarator":
                name_node = curr.child_by_field_name("name")
                val_node = curr.child_by_field_name("value")
                if name_node is not None and val_node is not None:
                    vname = _node_text(name_node, src_bytes)
                    if val_node.type in {"arrow_function", "function_expression"}:
                        funcs_cnt += 1
                        cc = _cyclomatic_complexity(val_node, src_bytes)
                        if cc >= 18:
                            hotspots.append(
                                {
                                    "file": rel,
                                    "symbol": vname,
                                    "line": curr.start_point[0] + 1,
                                    "complexity": cc,
                                }
                            )
                    elif val_node.type == "template_string":
                        vtxt = _node_text(val_node, src_bytes)
                        if "#version 300 es" in vtxt or "gl_Position" in vtxt or "precision highp" in vtxt:
                            shaders_in_file += 1
                            glsl_shaders.append(
                                {
                                    "name": vname,
                                    "file": rel,
                                    "lines": f"L{curr.start_point[0] + 1}-L{curr.end_point[0] + 1}",
                                }
                            )
            stack.extend(curr.children)

        file_summaries.append(
            {
                "file": rel,
                "loc": loc,
                "kb": round(len(src_bytes) / 1024, 1),
                "funcs": funcs_cnt,
                "classes": classes_cnt,
                "shaders": shaders_in_file,
            }
        )

    file_summaries.sort(key=lambda x: x["kb"], reverse=True)
    hotspots.sort(key=lambda x: x["complexity"], reverse=True)

    # Deduplicate global namespaces preserving order
    seen_ns: set[tuple[str, str]] = set()
    unique_ns: list[dict[str, str]] = []
    for item in global_namespaces:
        key = (item["namespace"], item["file"])
        if key not in seen_ns:
            seen_ns.add(key)
            unique_ns.append(item)

    return {
        "root": root.as_posix(),
        "source_files": len(file_summaries),
        "files_by_extension": dict(sorted(ext_counts.items())),
        "total_loc": total_loc,
        "skipped_generated_bundles": skipped_bundles,
        "package_json": pkg_info,
        "global_namespaces": unique_ns[:40],
        "glsl_shaders_count": len(glsl_shaders),
        "glsl_shaders": glsl_shaders[:25],
        "detected_ws_message_types_count": len(ws_types),
        "complexity_hotspots": hotspots[:15],
        "largest_files": file_summaries[: max(1, min(max_files, 120))],
    }


def file_outline(
    file_path: str,
    workspace: str | None = None,
    max_depth: int = 2,
    include_private: bool = False,
) -> dict[str, Any]:
    """Extract an IIFE-unwrapping AST skeleton of a JS/MJS/CJS/TS or inline-script HTML file."""
    fpath = resolve_target_path(file_path, workspace=workspace, must_exist=True)
    if not fpath.is_file():
        raise ValueError(f"Expected a file, got directory: '{file_path}'")

    raw_text, src_bytes, root_node, script_ranges = parse_file_ast(fpath)
    raw_lines = raw_text.splitlines()
    rel = display_rel_path(fpath, fpath.parent)

    imports: list[str] = []
    exports: list[str] = []
    global_exports: list[dict[str, Any]] = []
    constants: list[str] = []
    shaders: list[dict[str, Any]] = []
    classes: list[dict[str, Any]] = []
    functions: list[dict[str, Any]] = []
    unwrapped_iife = False

    depth_cap = max(1, min(max_depth, 4))

    def _scan_statements(stmts: list[Node], depth: int, prefix: str = "") -> None:
        nonlocal unwrapped_iife
        for stmt in stmts:
            # Unwrap top-level IIFE `(function(root){ ... })(window)` transparently
            if depth == 0:
                iife_body = _extract_iife_body(stmt)
                if iife_body is not None:
                    unwrapped_iife = True
                    _scan_statements(iife_body.named_children, depth=0, prefix="")
                    continue

            stype = stmt.type

            if stype == "import_statement":
                imp_txt = " ".join(_node_text(stmt, src_bytes).split()).rstrip(";")
                imports.append(imp_txt[:110])

            elif stype == "export_statement":
                decl = stmt.child_by_field_name("declaration")
                if decl is not None:
                    _handle_declaration(decl, depth, prefix, is_exported=True)
                else:
                    exp_txt = " ".join(_node_text(stmt, src_bytes).split()).rstrip(";")
                    exports.append(exp_txt[:110])

            else:
                _handle_declaration(stmt, depth, prefix, is_exported=False)

    def _handle_declaration(node: Node, depth: int, prefix: str, is_exported: bool) -> None:
        ntype = node.type

        if ntype in {"function_declaration", "generator_function_declaration"}:
            name_node = node.child_by_field_name("name")
            fname = _node_text(name_node, src_bytes)
            if not fname or (not include_private and fname.startswith("_")):
                return
            qual = f"{prefix}.{fname}" if prefix else fname
            if is_exported:
                exports.append(qual)
            s_line = node.start_point[0] + 1
            e_line = node.end_point[0] + 1
            entry: dict[str, Any] = {
                "name": qual,
                "sig": _format_params(node, src_bytes),
                "lines": f"L{s_line}-L{e_line}",
            }
            if _is_async_fn(node, src_bytes):
                entry["async"] = True
            cc = _cyclomatic_complexity(node, src_bytes)
            if cc >= 8:
                entry["complexity"] = cc
            doc = _preceding_jsdoc_line(raw_lines, s_line)
            if doc:
                entry["doc"] = doc

            # Recurse into nested helper functions up to `depth_cap` (crucial for 50_main.js `boot()`)
            body = node.child_by_field_name("body")
            if body is not None and depth + 1 < depth_cap:
                before_len = len(functions)
                _scan_statements(body.named_children, depth=depth + 1, prefix=qual)
                nested_added = len(functions) - before_len
                if nested_added:
                    entry["nested_functions"] = nested_added

            functions.append(entry)

        elif ntype == "class_declaration":
            name_node = node.child_by_field_name("name")
            cname = _node_text(name_node, src_bytes)
            if not cname or (not include_private and cname.startswith("_")):
                return
            if is_exported:
                exports.append(cname)
            methods: list[dict[str, Any]] = []
            body = node.child_by_field_name("body")
            if body is not None:
                for member in body.named_children:
                    if member.type == "method_definition":
                        mname_node = member.child_by_field_name("name")
                        mname = _node_text(mname_node, src_bytes)
                        if not include_private and mname.startswith("_"):
                            continue
                        m_entry: dict[str, Any] = {
                            "name": mname,
                            "sig": _format_params(member, src_bytes),
                            "lines": f"L{member.start_point[0] + 1}-L{member.end_point[0] + 1}",
                        }
                        cc = _cyclomatic_complexity(member, src_bytes)
                        if cc >= 8:
                            m_entry["complexity"] = cc
                        methods.append(m_entry)
            classes.append(
                {
                    "name": f"{prefix}.{cname}" if prefix else cname,
                    "lines": f"L{node.start_point[0] + 1}-L{node.end_point[0] + 1}",
                    "methods": methods,
                }
            )

        elif ntype in {"lexical_declaration", "variable_declaration"}:
            for decl in node.named_children:
                if decl.type != "variable_declarator":
                    continue
                id_node = decl.child_by_field_name("name")
                val_node = decl.child_by_field_name("value")
                vname = _node_text(id_node, src_bytes).strip()
                if not vname:
                    continue
                s_line = node.start_point[0] + 1
                e_line = decl.end_point[0] + 1
                qual = f"{prefix}.{vname}" if prefix else vname
                if is_exported:
                    exports.append(qual)

                if val_node is not None and val_node.type in {"arrow_function", "function_expression"}:
                    if not include_private and vname.startswith("_"):
                        continue
                    fn_entry: dict[str, Any] = {
                        "name": qual,
                        "sig": _format_params(val_node, src_bytes),
                        "lines": f"L{s_line}-L{e_line}",
                    }
                    if _is_async_fn(val_node, src_bytes):
                        fn_entry["async"] = True
                    cc = _cyclomatic_complexity(val_node, src_bytes)
                    if cc >= 8:
                        fn_entry["complexity"] = cc
                    functions.append(fn_entry)
                elif val_node is not None and val_node.type == "call_expression":
                    fn_called = _node_text(val_node.child_by_field_name("function"), src_bytes)
                    if fn_called == "require":
                        req_txt = " ".join(_node_text(node, src_bytes).split()).rstrip(";")
                        imports.append(req_txt[:110])
                    elif depth == 0:
                        constants.append(f"{vname} (L{s_line})")
                elif val_node is not None and val_node.type == "template_string":
                    vtxt = _node_text(val_node, src_bytes)
                    if "#version 300 es" in vtxt or "gl_Position" in vtxt or "precision highp" in vtxt:
                        uniforms = sorted(set(_GLSL_UNIFORM_RE.findall(vtxt)))
                        shaders.append(
                            {
                                "name": qual,
                                "lines": f"L{s_line}-L{e_line}",
                                "uniforms": uniforms[:20],
                            }
                        )
                    elif depth == 0 and (vname.isupper() or len(constants) < 35):
                        constants.append(f"{vname} (L{s_line})")
                elif depth == 0 and id_node is not None and id_node.type == "identifier":
                    if vname.isupper() or len(constants) < 35:
                        constants.append(f"{vname} (L{s_line}-L{e_line})" if e_line > s_line else f"{vname} (L{s_line})")

        elif ntype == "expression_statement" and node.named_children:
            expr = node.named_children[0]
            if expr.type == "assignment_expression":
                left = _node_text(expr.child_by_field_name("left"), src_bytes).strip()
                right = expr.child_by_field_name("right")
                if left.startswith(("root.", "window.", "globalThis.", "module.exports", "exports.")):
                    keys: list[str] = []
                    if right is not None and right.type == "object":
                        for prop in right.named_children:
                            if prop.type in {"pair", "method_definition"}:
                                k = _node_text(prop.child_by_field_name("key") or prop.child_by_field_name("name"), src_bytes)
                                if k:
                                    keys.append(k)
                            elif prop.type == "shorthand_property_identifier":
                                keys.append(_node_text(prop, src_bytes))
                    global_exports.append(
                        {
                            "target": left,
                            "lines": f"L{expr.start_point[0] + 1}-L{expr.end_point[0] + 1}",
                            "members": keys[:40],
                        }
                    )

    _scan_statements(root_node.named_children, depth=0)

    # Sort functions by start line for natural top-to-bottom reading
    functions.sort(key=lambda item: int(item["lines"].split("-")[0].lstrip("L")))

    result: dict[str, Any] = {
        "file": rel,
        "lines": len(raw_lines),
        "unwrapped_iife": unwrapped_iife,
        "imports_count": len(imports),
        "imports": imports[:30],
        "exports": exports[:40],
        "global_exports": global_exports[:20],
        "constants": constants[:35],
        "glsl_shaders": shaders[:30],
        "classes": classes,
        "functions_count": len(functions),
        "functions": functions[:120],
    }
    if fpath.suffix.lower() in HTML_EXTENSIONS:
        result["html_script_ranges"] = [f"L{s}-L{e}" for s, e in script_ranges]
    return result


def _build_symbol_index(root_node: Node, src_bytes: bytes) -> dict[str, tuple[int, int, str]]:
    """Index functions (top-level & nested), classes, methods, constants, shaders, and object/namespace assignments."""
    index: dict[str, tuple[int, int, str]] = {}

    def _walk(node: Node, scope_prefix: str = "") -> None:
        ntype = node.type

        if ntype in {"function_declaration", "generator_function_declaration"}:
            fname = _node_text(node.child_by_field_name("name"), src_bytes).strip()
            if fname:
                qual = f"{scope_prefix}.{fname}" if scope_prefix else fname
                span = (node.start_point[0] + 1, node.end_point[0] + 1, "function")
                index.setdefault(qual, span)
                index.setdefault(fname, span)
                body = node.child_by_field_name("body")
                if body is not None:
                    for ch in body.named_children:
                        _walk(ch, qual)
                return

        elif ntype == "class_declaration":
            cname = _node_text(node.child_by_field_name("name"), src_bytes).strip()
            if cname:
                qual = f"{scope_prefix}.{cname}" if scope_prefix else cname
                index[qual] = (node.start_point[0] + 1, node.end_point[0] + 1, "class")
                index.setdefault(cname, index[qual])
                body = node.child_by_field_name("body")
                if body is not None:
                    for member in body.named_children:
                        if member.type == "method_definition":
                            mname = _node_text(member.child_by_field_name("name"), src_bytes).strip()
                            if mname:
                                mspan = (member.start_point[0] + 1, member.end_point[0] + 1, "method")
                                index[f"{cname}.{mname}"] = mspan
                                index.setdefault(mname, mspan)
                return

        elif ntype in {"lexical_declaration", "variable_declaration"}:
            for decl in node.named_children:
                if decl.type != "variable_declarator":
                    continue
                vname = _node_text(decl.child_by_field_name("name"), src_bytes).strip()
                val = decl.child_by_field_name("value")
                if vname and vname.isidentifier():
                    kind = "function" if (val and val.type in {"arrow_function", "function_expression"}) else "variable"
                    if val and val.type == "template_string" and "#version 300 es" in _node_text(val, src_bytes):
                        kind = "glsl_shader"
                    span = (node.start_point[0] + 1, decl.end_point[0] + 1, kind)
                    qual = f"{scope_prefix}.{vname}" if scope_prefix else vname
                    index.setdefault(qual, span)
                    index.setdefault(vname, span)
                    if val and val.type in {"arrow_function", "function_expression"}:
                        body = val.child_by_field_name("body")
                        if body is not None:
                            for ch in body.named_children:
                                _walk(ch, qual)
                    elif val and val.type == "object":
                        _index_object_members(val, vname)
            return

        elif ntype == "assignment_expression":
            left = _node_text(node.child_by_field_name("left"), src_bytes).strip()
            right = node.child_by_field_name("right")
            if left.startswith(("root.", "window.", "globalThis.", "module.exports")):
                short_ns = left.split(".")[-1]
                span = (node.start_point[0] + 1, node.end_point[0] + 1, "global_export")
                index[left] = span
                index.setdefault(short_ns, span)
                if right is not None and right.type == "object":
                    _index_object_members(right, short_ns)

        for ch in node.named_children:
            _walk(ch, scope_prefix)

    def _index_object_members(obj_node: Node, owner: str) -> None:
        for prop in obj_node.named_children:
            if prop.type == "method_definition":
                mname = _node_text(prop.child_by_field_name("name"), src_bytes).strip()
                if mname:
                    mspan = (prop.start_point[0] + 1, prop.end_point[0] + 1, "object_method")
                    index[f"{owner}.{mname}"] = mspan
                    index.setdefault(mname, mspan)
            elif prop.type == "pair":
                kname = _node_text(prop.child_by_field_name("key"), src_bytes).strip().strip("'\"")
                if kname:
                    pspan = (prop.start_point[0] + 1, prop.end_point[0] + 1, "object_property")
                    index[f"{owner}.{kname}"] = pspan

    _walk(root_node)
    return index


def read_symbol(
    file_path: str,
    symbol: str,
    workspace: str | None = None,
    include_context_lines: int = 0,
) -> dict[str, Any]:
    """Surgically extract only the exact line-numbered source of one or more JS/TS/HTML/GLSL symbols."""
    fpath = resolve_target_path(file_path, workspace=workspace, must_exist=True)
    raw_text, src_bytes, root_node, _ = parse_file_ast(fpath)
    lines = raw_text.splitlines()
    sym_index = _build_symbol_index(root_node, src_bytes)

    requested = [s.strip() for s in symbol.split(",") if s.strip()]
    matches: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    ctx = max(0, min(include_context_lines, 25))

    for req in requested:
        target_key = req
        if target_key not in sym_index:
            suffix_hits = [k for k in sym_index if k.endswith(f".{req}")]
            if len(suffix_hits) == 1:
                target_key = suffix_hits[0]

        if target_key in sym_index:
            start_l, end_l, kind = sym_index[target_key]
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
                    "line_count": e_idx - s_idx + 1,
                    "code": numbered,
                }
            )
        else:
            suggestions = difflib.get_close_matches(req, list(sym_index.keys()), n=5, cutoff=0.55)
            missing.append({"requested": req, "suggestions": suggestions})

    return {
        "file": fpath.name,
        "total_file_lines": len(lines),
        "matches": matches,
        "missing": missing,
    }


_IDENT_NODE_TYPES: frozenset[str] = frozenset(
    {
        "identifier",
        "property_identifier",
        "shorthand_property_identifier",
        "shorthand_property_identifier_pattern",
        "type_identifier",
    }
)


def _classify_identifier_role(node: Node, src_bytes: bytes) -> str:
    parent = node.parent
    if parent is None:
        return "ref"
    ptype = parent.type

    if ptype in {"import_specifier", "import_clause", "namespace_import"}:
        return "import"
    if ptype == "export_specifier":
        return "export"
    if ptype in {"function_declaration", "generator_function_declaration", "class_declaration", "method_definition"}:
        if parent.child_by_field_name("name") == node:
            return "def"
    if ptype == "variable_declarator" and parent.child_by_field_name("name") == node:
        val = parent.child_by_field_name("value")
        if val is not None and val.type == "call_expression":
            if _node_text(val.child_by_field_name("function"), src_bytes) == "require":
                return "import"
        return "def"
    if ptype == "pair" and parent.child_by_field_name("key") == node:
        return "def"
    if ptype == "call_expression":
        fn = parent.child_by_field_name("function")
        if fn == node:
            return "call"
    if ptype == "member_expression" and parent.child_by_field_name("property") == node:
        gp = parent.parent
        if gp is not None:
            if gp.type == "call_expression" and gp.child_by_field_name("function") == parent:
                return "call"
            if gp.type == "assignment_expression" and gp.child_by_field_name("left") == parent:
                obj_txt = _node_text(parent.child_by_field_name("object"), src_bytes)
                if obj_txt in {"root", "window", "globalThis", "exports", "module"}:
                    return "export"
                return "def"
    return "ref"


def find_references(
    symbol: str,
    path: str = ".",
    workspace: str | None = None,
    include_definitions: bool = True,
    max_results: int = 60,
) -> dict[str, Any]:
    """Tree-sitter AST reference finder across JS/MJS/CJS/TS/HTML (ignores comments, strings, and bundles)."""
    target = symbol.strip()
    if not target:
        raise ValueError("symbol must not be empty")

    root = resolve_target_path(path, workspace=workspace, must_exist=True)
    base = root if root.is_dir() else root.parent
    files, skipped_bundles = iter_js_files(root, include_html=True, max_files=1500)

    hits: list[dict[str, Any]] = []
    counts = {"def": 0, "import": 0, "export": 0, "call": 0, "ref": 0}
    total_hits = 0

    for fpath in files:
        raw_text = fpath.read_text(encoding="utf-8", errors="replace")
        if target not in raw_text:
            continue

        _, src_bytes, root_node, script_ranges = parse_file_ast(fpath)
        if fpath.suffix.lower() in HTML_EXTENSIONS and not script_ranges:
            continue

        raw_lines = raw_text.splitlines()
        rel = display_rel_path(fpath, base)
        seen_line_roles: set[tuple[int, str]] = set()

        stack = [root_node]
        # Traverse in source order
        while stack:
            curr = stack.pop()
            if curr.type in _IDENT_NODE_TYPES and _node_text(curr, src_bytes) == target:
                role = _classify_identifier_role(curr, src_bytes)
                if role == "def" and not include_definitions:
                    continue
                lineno = curr.start_point[0] + 1
                key = (lineno, role)
                if key not in seen_line_roles:
                    seen_line_roles.add(key)
                    counts[role] = counts.get(role, 0) + 1
                    total_hits += 1
                    if len(hits) < max_results:
                        snippet = raw_lines[lineno - 1].strip() if 1 <= lineno <= len(raw_lines) else ""
                        if len(snippet) > 125:
                            snippet = snippet[:122] + "..."
                        hits.append(
                            {
                                "file": rel,
                                "line": lineno,
                                "role": role,
                                "code": scrub_secrets(snippet),
                            }
                        )
            # Push children in reverse so pop() visits top-to-bottom
            for ch in reversed(curr.children):
                stack.append(ch)

    return {
        "symbol": target,
        "scanned_files": len(files),
        "skipped_generated_bundles": skipped_bundles,
        "total_hits": total_hits,
        "truncated": total_hits > len(hits),
        "counts": counts,
        "hits": hits,
    }


_IMPORT_SPEC_RE = re.compile(
    r"""(?:import\s+(?:[\s\S]*?\s+from\s+)?['"]([^'"]+)['"]|require\s*\(\s*['"]([^'"]+)['"]\s*\))"""
)


def _resolve_js_import(importer: Path, spec: str) -> Path | None:
    if not spec.startswith("."):
        return None
    base_candidate = (importer.parent / spec).resolve()
    candidates = [
        base_candidate,
        base_candidate.with_suffix(".js"),
        base_candidate.with_suffix(".mjs"),
        base_candidate.with_suffix(".cjs"),
        base_candidate.with_suffix(".ts"),
        base_candidate / "index.js",
        base_candidate / "index.mjs",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand.resolve()
    return None


def impact_graph(
    file_path: str,
    workspace_path: str = ".",
    workspace: str | None = None,
) -> dict[str, Any]:
    """Compute blast radius across BOTH ESM/CommonJS imports AND concatenated `root.<Namespace>` browser globals."""
    target_file = resolve_target_path(file_path, workspace=workspace, must_exist=True).resolve()
    ws_root = resolve_target_path(workspace_path, workspace=workspace, must_exist=True).resolve()
    if ws_root.is_file():
        ws_root = ws_root.parent

    files, _ = iter_js_files(ws_root, include_html=True, max_files=1500)
    file_to_rel: dict[Path, str] = {}

    forward_edges: dict[Path, set[Path]] = defaultdict(set)
    reverse_edges: dict[Path, set[Path]] = defaultdict(set)
    external_pkgs_of_target: set[str] = set()

    # Track `root.<PascalCase>` global definitions & readers for concatenated client bundles
    ns_providers: dict[str, set[Path]] = defaultdict(set)
    ns_consumers: dict[str, set[Path]] = defaultdict(set)

    for pf in files:
        p_res = pf.resolve()
        file_to_rel[p_res] = display_rel_path(p_res, ws_root)
        raw_text = p_res.read_text(encoding="utf-8", errors="replace")
        js_only, _ = extract_parsable_js(raw_text, p_res)

        for m in _IMPORT_SPEC_RE.finditer(js_only):
            spec = m.group(1) or m.group(2)
            if not spec:
                continue
            dep = _resolve_js_import(p_res, spec)
            if dep is not None and dep != p_res:
                forward_edges[p_res].add(dep)
                reverse_edges[dep].add(p_res)
            elif p_res == target_file and not spec.startswith("."):
                external_pkgs_of_target.add(spec)

        defined_here = {m.group(1) for m in _ROOT_NS_ASSIGN_RE.finditer(js_only)}
        read_here = {m.group(1) for m in _ROOT_NS_READ_RE.finditer(js_only)} - defined_here
        for ns in defined_here:
            ns_providers[ns].add(p_res)
        for ns in read_here:
            ns_consumers[ns].add(p_res)

    # Link global namespace dependencies as graph edges too
    globals_exported_by_target: list[str] = []
    globals_consumed_by_target: list[str] = []
    global_dependents: set[Path] = set()

    for ns, providers in ns_providers.items():
        if target_file in providers:
            globals_exported_by_target.append(ns)
            for consumer in ns_consumers.get(ns, set()):
                if consumer != target_file:
                    global_dependents.add(consumer)
                    reverse_edges[target_file].add(consumer)
                    forward_edges[consumer].add(target_file)
        if target_file in ns_consumers.get(ns, set()):
            globals_consumed_by_target.append(ns)
            for prov in providers:
                if prov != target_file:
                    forward_edges[target_file].add(prov)

    direct_importers = sorted(file_to_rel.get(p, p.name) for p in reverse_edges.get(target_file, set()))
    direct_deps = sorted(file_to_rel.get(p, p.name) for p in forward_edges.get(target_file, set()))

    visited: set[Path] = {target_file}
    queue: deque[Path] = deque(reverse_edges.get(target_file, set()))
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

    # Check if editing this file requires rebuilding root HTML bundles (index.html / admin.html)
    rel_target = file_to_rel.get(target_file, display_rel_path(target_file, ws_root))
    requires_client_build = rel_target.startswith(("source/client/", "source/shared/")) and (
        ws_root / "source" / "client" / "build.mjs"
    ).exists()

    return {
        "target_file": rel_target,
        "imports_local_and_globals": direct_deps,
        "imports_external": sorted(external_pkgs_of_target),
        "globals_exported": sorted(globals_exported_by_target),
        "globals_consumed": sorted(globals_consumed_by_target),
        "depended_on_by_direct": direct_importers,
        "depended_on_by_transitive": sorted(transitive)[:50],
        "global_namespace_consumers": sorted(file_to_rel.get(p, p.name) for p in global_dependents),
        "requires_client_bundle_rebuild": requires_client_build,
        "blast_radius_files": len(direct_importers) + len(transitive),
    }


def protocol_map(
    path: str = ".",
    workspace: str | None = None,
    filter_query: str = "",
) -> dict[str, Any]:
    """Cross-reference HTTP `/api/*` endpoints and WebSocket message types between server and client."""
    root = resolve_target_path(path, workspace=workspace, must_exist=True)
    base = root if root.is_dir() else root.parent
    files, _ = iter_js_files(root, include_html=True, max_files=1000)

    q = filter_query.strip().lower()
    http_routes: dict[str, dict[str, list[str]]] = defaultdict(lambda: {"server": [], "client": []})
    ws_messages: dict[str, dict[str, list[str]]] = defaultdict(lambda: {"handlers": [], "senders": []})

    for fpath in files:
        rel = display_rel_path(fpath, base)
        is_server = "/server/" in f"/{rel}" or rel.startswith("server/")
        raw_text = fpath.read_text(encoding="utf-8", errors="replace")
        js_only, _ = extract_parsable_js(raw_text, fpath)

        for idx, line in enumerate(js_only.splitlines(), start=1):
            # HTTP `/api/...` routes
            for api_match in _API_PATH_RE.finditer(line):
                route = api_match.group(1)
                if q and q not in route.lower():
                    continue
                bucket = "server" if is_server else "client"
                loc = f"{rel}:L{idx}"
                if loc not in http_routes[route][bucket] and len(http_routes[route][bucket]) < 8:
                    http_routes[route][bucket].append(loc)

            # WebSocket case / msg.type handlers
            for ws_h in _WS_CASE_RE.finditer(line):
                mtype = ws_h.group(1) or ws_h.group(2)
                if q and q not in mtype.lower():
                    continue
                loc = f"{rel}:L{idx}"
                if loc not in ws_messages[mtype]["handlers"] and len(ws_messages[mtype]["handlers"]) < 8:
                    ws_messages[mtype]["handlers"].append(loc)

            # WebSocket outbound senders
            for ws_s in _WS_SEND_TYPE_RE.finditer(line):
                mtype = ws_s.group(1)
                if q and q not in mtype.lower():
                    continue
                loc = f"{rel}:L{idx}"
                if loc not in ws_messages[mtype]["senders"] and len(ws_messages[mtype]["senders"]) < 8:
                    ws_messages[mtype]["senders"].append(loc)

    sorted_http = [
        {"route": r, "server": locs["server"], "client": locs["client"]}
        for r, locs in sorted(http_routes.items())
    ]
    sorted_ws = [
        {"type": t, "handlers": locs["handlers"], "senders": locs["senders"]}
        for t, locs in sorted(ws_messages.items())
    ]

    return {
        "filter": filter_query,
        "http_api_routes_count": len(sorted_http),
        "http_api_routes": sorted_http[:80],
        "ws_message_types_count": len(sorted_ws),
        "ws_message_types": sorted_ws[:100],
    }
