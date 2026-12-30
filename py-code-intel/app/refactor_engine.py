from __future__ import annotations

import ast
import difflib
import io
import keyword
import tokenize
from pathlib import Path
from typing import Any

from app.config import display_rel_path, iter_python_files, resolve_target_path, scrub_secrets


def _validate_identifier(name: str, label: str) -> str:
    cleaned = name.strip()
    if not cleaned.isidentifier() or keyword.iskeyword(cleaned):
        raise ValueError(f"{label} '{name}' is not a valid Python identifier.")
    return cleaned


def refactor_rename(
    path: str,
    old_name: str,
    new_name: str,
    workspace: str | None = None,
    file_path: str = "",
    line: int | None = None,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Deterministic AST/Rope symbol rename across a file or project without burning LLM edit tokens."""
    old_ident = _validate_identifier(old_name, "old_name")
    new_ident = _validate_identifier(new_name, "new_name")
    if old_ident == new_ident:
        raise ValueError("old_name and new_name must differ.")

    scope_root = resolve_target_path(path, workspace=workspace, must_exist=True)
    base_dir = scope_root if scope_root.is_dir() else scope_root.parent

    # Mode 1: Scoped semantic rename via Rope when file_path + line pinpoint a declaration/usage
    if file_path.strip() and line is not None and scope_root.is_dir():
        focus_file = resolve_target_path(file_path, workspace=workspace, must_exist=True)
        rope_res = _try_rope_rename(
            project_dir=scope_root,
            focus_file=focus_file,
            line=line,
            old_ident=old_ident,
            new_ident=new_ident,
            dry_run=dry_run,
        )
        if rope_res is not None:
            return rope_res

    # Mode 2: Exact Python tokenizer + AST-verified rename (never touches comments or strings)
    targets = (
        [resolve_target_path(file_path, workspace=workspace, must_exist=True)]
        if (file_path.strip() and line is None and not scope_root.is_dir())
        else iter_python_files(scope_root, max_files=1000)
    )

    changed_files: list[dict[str, Any]] = []
    diff_chunks: list[str] = []
    total_replacements = 0
    pending_writes: list[tuple[Path, str]] = []

    for fpath in targets:
        raw_bytes = fpath.read_bytes()
        src = raw_bytes.decode("utf-8", errors="replace")
        if old_ident not in src:
            continue

        new_src, count = _token_exact_replace(src, old_ident, new_ident)
        if count == 0 or new_src == src:
            continue

        # Guarantee valid Python AST before accepting any modification
        ast.parse(new_src, filename=fpath.name)

        rel = display_rel_path(fpath, base_dir)
        total_replacements += count
        changed_files.append({"file": rel, "replacements": count})
        pending_writes.append((fpath, new_src))

        if len(diff_chunks) < 25:
            udiff = list(
                difflib.unified_diff(
                    src.splitlines(),
                    new_src.splitlines(),
                    fromfile=f"a/{rel}",
                    tofile=f"b/{rel}",
                    n=1,
                    lineterm="",
                )
            )
            if udiff:
                diff_chunks.append("\n".join(udiff[:40]))

    if not dry_run and pending_writes:
        for fpath, new_src in pending_writes:
            fpath.write_text(new_src, encoding="utf-8")

    return {
        "engine": "tokenize+ast",
        "dry_run": dry_run,
        "applied": (not dry_run) and bool(pending_writes),
        "old_name": old_ident,
        "new_name": new_ident,
        "files_changed_count": len(changed_files),
        "total_replacements": total_replacements,
        "changed_files": changed_files[:60],
        "diff_preview": scrub_secrets("\n---\n".join(diff_chunks)[:4500]),
    }


def _token_exact_replace(src: str, old_ident: str, new_ident: str) -> tuple[str, int]:
    """Replace only exact NAME tokens matching `old_ident`, preserving comments, strings, and whitespace."""
    lines = src.splitlines(keepends=True)
    # coordinates per 1-based row: list of (start_col, end_col)
    edits_by_row: dict[int, list[tuple[int, int]]] = {}
    count = 0

    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(src).readline))
    except tokenize.TokenError:
        return src, 0

    for tok in tokens:
        if tok.type == tokenize.NAME and tok.string == old_ident:
            s_row, s_col = tok.start
            e_row, e_col = tok.end
            if s_row == e_row:
                edits_by_row.setdefault(s_row, []).append((s_col, e_col))
                count += 1

    if count == 0:
        return src, 0

    out_lines: list[str] = []
    for idx, line_text in enumerate(lines, start=1):
        spans = edits_by_row.get(idx)
        if not spans:
            out_lines.append(line_text)
            continue
        modified = line_text
        for s_col, e_col in sorted(spans, reverse=True):
            modified = modified[:s_col] + new_ident + modified[e_col:]
        out_lines.append(modified)

    return "".join(out_lines), count


def _try_rope_rename(
    project_dir: Path,
    focus_file: Path,
    line: int,
    old_ident: str,
    new_ident: str,
    dry_run: bool,
) -> dict[str, Any] | None:
    """Semantic scope-aware rename using Rope (with ropefolder=None so zero junk files are created)."""
    try:
        from rope.base import libutils  # type: ignore[import-untyped]
        from rope.base.project import Project  # type: ignore[import-untyped]
        from rope.refactor.rename import Rename  # type: ignore[import-untyped]
    except Exception:
        return None

    src = focus_file.read_text(encoding="utf-8", errors="replace")
    src_lines = src.splitlines(keepends=True)
    if line < 1 or line > len(src_lines):
        raise ValueError(f"line {line} is out of range (1..{len(src_lines)}) for '{focus_file.name}'")

    # Compute exact byte/char offset of `old_ident` on the requested line
    line_offset = sum(len(ln) for ln in src_lines[: line - 1])
    target_line = src_lines[line - 1]
    col = target_line.find(old_ident)
    if col < 0:
        return None
    offset = line_offset + col

    proj = Project(str(project_dir), ropefolder=None)
    try:
        resource = libutils.path_to_resource(proj, str(focus_file))
        renamer = Rename(proj, resource, offset)
        changes = renamer.get_changes(new_ident)

        changed_files: list[dict[str, Any]] = []
        for chg in getattr(changes, "changes", []):
            res_path = Path(project_dir) / chg.resource.path
            # Verify AST validity of Rope's generated contents
            new_contents = chg.new_contents
            if isinstance(new_contents, str):
                ast.parse(new_contents, filename=res_path.name)
            changed_files.append({"file": display_rel_path(res_path, project_dir)})

        diff_text = changes.get_description()
        if not dry_run and changed_files:
            proj.do(changes)

        return {
            "engine": "rope-semantic",
            "dry_run": dry_run,
            "applied": (not dry_run) and bool(changed_files),
            "old_name": old_ident,
            "new_name": new_ident,
            "files_changed_count": len(changed_files),
            "changed_files": changed_files,
            "diff_preview": scrub_secrets(diff_text[:4500]),
        }
    except Exception:
        return None
    finally:
        proj.close()
