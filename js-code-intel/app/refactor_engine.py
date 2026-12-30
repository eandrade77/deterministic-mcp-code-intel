from __future__ import annotations

import difflib
import re
import subprocess
from pathlib import Path
from typing import Any

from tree_sitter import Node, Parser

from app.config import (
    HTML_EXTENSIONS,
    display_rel_path,
    iter_js_files,
    resolve_target_path,
    scrub_secrets,
)
from app.js_ast_engine import extract_parsable_js, get_language_for_path

_JS_IDENT_RE = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
_JS_KEYWORDS: frozenset[str] = frozenset(
    {
        "break", "case", "catch", "class", "const", "continue", "debugger", "default",
        "delete", "do", "else", "enum", "export", "extends", "false", "finally", "for",
        "function", "if", "import", "in", "instanceof", "let", "new", "null", "return",
        "super", "switch", "this", "throw", "true", "try", "typeof", "var", "void",
        "while", "with", "yield", "await",
    }
)
_RENAMEABLE_NODE_TYPES: frozenset[str] = frozenset(
    {
        "identifier",
        "property_identifier",
        "shorthand_property_identifier",
        "shorthand_property_identifier_pattern",
        "type_identifier",
    }
)


def _validate_js_identifier(name: str, label: str) -> str:
    cleaned = name.strip()
    if not _JS_IDENT_RE.match(cleaned) or cleaned in _JS_KEYWORDS:
        raise ValueError(f"{label} '{name}' is not a valid JavaScript/TypeScript identifier.")
    return cleaned


def _has_syntax_error(node: Node) -> bool:
    stack = [node]
    while stack:
        curr = stack.pop()
        if curr.type == "ERROR" or curr.is_missing:
            return True
        stack.extend(curr.children)
    return False


def refactor_rename(
    path: str,
    old_name: str,
    new_name: str,
    workspace: str | None = None,
    dry_run: bool = True,
    rebuild_bundle: bool = False,
) -> dict[str, Any]:
    """Tree-sitter AST identifier rename across JS/MJS/CJS/TS and inline `<script>` HTML blocks.
    Never modifies string literals, GLSL shader template strings, comments, or generated bundles.
    """
    old_ident = _validate_js_identifier(old_name, "old_name")
    new_ident = _validate_js_identifier(new_name, "new_name")
    if old_ident == new_ident:
        raise ValueError("old_name and new_name must differ.")

    scope_root = resolve_target_path(path, workspace=workspace, must_exist=True)
    base_dir = scope_root if scope_root.is_dir() else scope_root.parent
    files, skipped_bundles = iter_js_files(scope_root, include_html=True, max_files=1200)

    changed_files: list[dict[str, Any]] = []
    diff_chunks: list[str] = []
    total_replacements = 0
    pending_writes: list[tuple[Path, bytes]] = []

    old_bytes = old_ident.encode("utf-8")
    new_bytes = new_ident.encode("utf-8")

    for fpath in files:
        raw_bytes = fpath.read_bytes()
        if old_bytes not in raw_bytes:
            continue

        raw_text = raw_bytes.decode("utf-8", errors="replace")
        js_text, script_ranges = extract_parsable_js(raw_text, fpath)
        if fpath.suffix.lower() in HTML_EXTENSIONS and not script_ranges:
            continue

        js_bytes = js_text.encode("utf-8")
        # Note: extract_parsable_js replaces non-script ASCII/UTF-8 chars with single spaces ' '.
        # To remain 100% byte-accurate on files with multi-byte UTF-8 outside <script> (e.g. Portuguese HTML),
        # we apply replacements by `(row, col)` character coordinates on `raw_text` lines!
        parser = Parser(get_language_for_path(fpath))
        tree = parser.parse(js_bytes)

        edits_by_row: dict[int, list[tuple[int, int, bool]]] = {}
        count = 0

        stack = [tree.root_node]
        while stack:
            curr = stack.pop()
            if curr.type in _RENAMEABLE_NODE_TYPES:
                token_bytes = js_bytes[curr.start_byte : curr.end_byte]
                if token_bytes == old_bytes and curr.start_point[0] == curr.end_point[0]:
                    row = curr.start_point[0]
                    # Tree-sitter columns are UTF-8 byte offsets within that line!
                    line_start_byte = js_bytes.rfind(b"\n", 0, curr.start_byte) + 1
                    s_bcol = curr.start_byte - line_start_byte
                    e_bcol = curr.end_byte - line_start_byte
                    is_shorthand = curr.type in {
                        "shorthand_property_identifier",
                        "shorthand_property_identifier_pattern",
                    }
                    edits_by_row.setdefault(row, []).append((s_bcol, e_bcol, is_shorthand))
                    count += 1
            stack.extend(curr.children)

        if count == 0:
            continue

        raw_lines_bytes = raw_bytes.splitlines(keepends=True)
        out_lines_bytes: list[bytes] = []
        for row_idx, line_b in enumerate(raw_lines_bytes):
            spans = edits_by_row.get(row_idx)
            if not spans:
                out_lines_bytes.append(line_b)
                continue
            mod_b = line_b
            for s_bcol, e_bcol, _ in sorted(spans, key=lambda x: x[0], reverse=True):
                if mod_b[s_bcol:e_bcol] == old_bytes:
                    mod_b = mod_b[:s_bcol] + new_bytes + mod_b[e_bcol:]
            out_lines_bytes.append(mod_b)

        new_raw_bytes = b"".join(out_lines_bytes)
        if new_raw_bytes == raw_bytes:
            continue

        # Verify updated AST has zero syntax errors before accepting
        new_raw_text = new_raw_bytes.decode("utf-8", errors="replace")
        new_js_text, _ = extract_parsable_js(new_raw_text, fpath)
        verify_tree = parser.parse(new_js_text.encode("utf-8"))
        if _has_syntax_error(verify_tree.root_node) and not _has_syntax_error(tree.root_node):
            raise ValueError(f"Aborted rename: syntax check failed on modified '{fpath.name}'.")

        rel = display_rel_path(fpath, base_dir)
        total_replacements += count
        changed_files.append({"file": rel, "replacements": count})
        pending_writes.append((fpath, new_raw_bytes))

        if len(diff_chunks) < 25:
            udiff = list(
                difflib.unified_diff(
                    raw_text.splitlines(),
                    new_raw_text.splitlines(),
                    fromfile=f"a/{rel}",
                    tofile=f"b/{rel}",
                    n=1,
                    lineterm="",
                )
            )
            if udiff:
                diff_chunks.append("\n".join(udiff[:40]))

    bundle_rebuilt = False
    if not dry_run and pending_writes:
        for fpath, new_raw_bytes in pending_writes:
            fpath.write_bytes(new_raw_bytes)

        if rebuild_bundle:
            build_script = base_dir / "source" / "client" / "build.mjs"
            if build_script.exists():
                proc = subprocess.run(
                    ["node", str(build_script)],
                    cwd=str(base_dir),
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                bundle_rebuilt = proc.returncode == 0

    return {
        "engine": "tree-sitter-ast",
        "dry_run": dry_run,
        "applied": (not dry_run) and bool(pending_writes),
        "bundle_rebuilt": bundle_rebuilt,
        "old_name": old_ident,
        "new_name": new_ident,
        "files_changed_count": len(changed_files),
        "total_replacements": total_replacements,
        "skipped_generated_bundles": skipped_bundles,
        "changed_files": changed_files[:60],
        "diff_preview": scrub_secrets("\n---\n".join(diff_chunks)[:4500]),
    }
