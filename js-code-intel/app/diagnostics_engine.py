from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from tree_sitter import Node, Parser

from app.config import (
    HTML_EXTENSIONS,
    JS_EXTENSIONS,
    display_rel_path,
    is_forbidden_secret_path,
    iter_js_files,
    resolve_target_path,
    scrub_secrets,
)
from app.js_ast_engine import extract_parsable_js, get_language_for_path

_SEVERITY_RANK = {"error": 0, "warning": 1, "info": 2}
_REPORTER_PATH = Path(__file__).resolve().parent / "node_json_reporter.mjs"
_ROOT_NS_DEF_RE = re.compile(r"\b(?:root|window|globalThis)\.([A-Z]\w+)\s*=")
_ROOT_NS_USE_RE = re.compile(r"\b(?:root|window|globalThis)\.([A-Z]\w+)\b")
_GLSL_BLOCK_RE = re.compile(r"(?:const|let|var)\s+([A-Za-z_]\w*)\s*=\s*`(#version 300 es[\s\S]*?)`")


def _safe_subprocess_env() -> dict[str, str]:
    keep = {"PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "TEMP", "TMP", "LANG", "LC_ALL", "NODE_PATH"}
    env = {k: v for k, v in os.environ.items() if k in keep}
    env["NO_COLOR"] = "1"
    env["FORCE_COLOR"] = "0"
    return env


def _find_first_error_node(node: Node) -> Node | None:
    stack = [node]
    while stack:
        curr = stack.pop()
        if curr.type == "ERROR" or curr.is_missing:
            return curr
        for ch in reversed(curr.children):
            stack.append(ch)
    return None


def _byte_offset_to_line(raw_bytes: bytes, offset: int) -> int:
    if offset <= 0:
        return 1
    return raw_bytes.count(b"\n", 0, min(offset, len(raw_bytes))) + 1


def diagnose(
    path: str = ".",
    workspace: str | None = None,
    select_tools: str = "syntax,biome,globals,build",
    autofix: bool = False,
    max_issues: int = 50,
) -> dict[str, Any]:
    """Run unified JS/MJS/CJS/TS/HTML diagnostics (`node --check` + Tree-sitter + Biome + Globals/GLSL + Bundle sync)."""
    target = resolve_target_path(path, workspace=workspace, must_exist=True)
    base = target if target.is_dir() else target.parent
    files, skipped_bundles = iter_js_files(target, include_html=True, max_files=800)

    if not files:
        return {
            "target": target.as_posix(),
            "scanned_files": 0,
            "ok": True,
            "counts_by_tool": {},
            "issues": [],
        }

    requested = {t.strip().lower() for t in select_tools.split(",") if t.strip()}
    issues: list[dict[str, Any]] = []
    counts_by_tool: dict[str, int] = {}
    autofix_applied = False
    env = _safe_subprocess_env()

    # 1. Syntax Verification (`node --check` for .js/.mjs/.cjs + Tree-sitter AST for .html/.ts/.tsx)
    if "syntax" in requested:
        syntax_cnt = 0
        has_node = shutil.which("node") is not None
        for fpath in files:
            rel = display_rel_path(fpath, base)
            ext = fpath.suffix.lower()

            if has_node and ext in {".js", ".mjs", ".cjs"}:
                proc = subprocess.run(
                    ["node", "--check", str(fpath)],
                    cwd=str(base),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                if proc.returncode != 0:
                    syntax_cnt += 1
                    err_lines = [ln.strip() for ln in (proc.stderr or proc.stdout).splitlines() if ln.strip()]
                    line_no = 1
                    for ln in err_lines:
                        m = re.search(r":(\d+)(?::\d+)?$", ln)
                        if m:
                            line_no = int(m.group(1))
                            break
                    msg = next((ln for ln in err_lines if "SyntaxError" in ln), err_lines[-1] if err_lines else "SyntaxError")
                    issues.append(
                        {
                            "tool": "syntax",
                            "sev": "error",
                            "file": rel,
                            "line": line_no,
                            "code": "NODE_SYNTAX",
                            "msg": scrub_secrets(msg[:180]),
                        }
                    )
                    continue

            # Tree-sitter check for HTML inline <script> and TypeScript (and fallback if node absent)
            if ext in HTML_EXTENSIONS or ext in {".ts", ".tsx", ".jsx"} or not has_node:
                raw_text = fpath.read_text(encoding="utf-8", errors="replace")
                js_text, script_ranges = extract_parsable_js(raw_text, fpath)
                if ext in HTML_EXTENSIONS and not script_ranges:
                    continue
                parser = Parser(get_language_for_path(fpath))
                tree = parser.parse(js_text.encode("utf-8"))
                err_node = _find_first_error_node(tree.root_node)
                if err_node is not None:
                    syntax_cnt += 1
                    issues.append(
                        {
                            "tool": "syntax",
                            "sev": "error",
                            "file": rel,
                            "line": err_node.start_point[0] + 1,
                            "code": "AST_SYNTAX",
                            "msg": f"Syntax error near column {err_node.start_point[1] + 1}",
                        }
                    )
        counts_by_tool["syntax"] = syntax_cnt

    # 2. Biome Rust Static Analyzer (`.js`, `.mjs`, `.cjs`, `.ts`, `.tsx`)
    js_only_files = [str(f) for f in files if f.suffix.lower() in JS_EXTENSIONS]
    if "biome" in requested and js_only_files and shutil.which("biome"):
        if autofix:
            subprocess.run(
                ["biome", "lint", "--write", *js_only_files[:250]],
                cwd=str(base),
                env=env,
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
            autofix_applied = True

        proc = subprocess.run(
            ["biome", "lint", "--reporter=json", "--max-diagnostics=120", *js_only_files[:250]],
            cwd=str(base),
            env=env,
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        biome_cnt = 0
        raw_json = proc.stdout.strip()
        if raw_json:
            try:
                bdata = json.loads(raw_json)
                file_bytes_cache: dict[Path, bytes] = {}
                for diag in bdata.get("diagnostics", []):
                    cat = str(diag.get("category") or "biome")
                    # Skip stylistic rules and `noRedundantUseStrict` (valid in non-module IIFE `.js` scripts)
                    if cat.startswith(("format", "assist/", "lint/style/", "lint/complexity/")) or cat in {
                        "lint/suspicious/noRedundantUseStrict",
                    }:
                        continue
                    loc = diag.get("location") or {}
                    p_obj = loc.get("path")
                    raw_fpath = p_obj.get("file") if isinstance(p_obj, dict) else (p_obj if isinstance(p_obj, str) else "")
                    if not raw_fpath:
                        continue
                    f_resolved = (base / raw_fpath).resolve() if not Path(raw_fpath).is_absolute() else Path(raw_fpath).resolve()
                    if is_forbidden_secret_path(f_resolved) or not f_resolved.is_file():
                        continue
                    if f_resolved not in file_bytes_cache:
                        file_bytes_cache[f_resolved] = f_resolved.read_bytes()
                    span = loc.get("span")
                    byte_start = int(span[0]) if isinstance(span, list) and span else 0
                    line_no = _byte_offset_to_line(file_bytes_cache[f_resolved], byte_start)

                    is_critical = cat.startswith("parse") or (
                        cat.startswith("lint/correctness/") and "Unused" not in cat
                    )
                    sev = "error" if is_critical else "warning"
                    desc = str(diag.get("description") or "").splitlines()[0].strip()
                    biome_cnt += 1
                    issues.append(
                        {
                            "tool": "biome",
                            "sev": sev,
                            "file": display_rel_path(f_resolved, base),
                            "line": line_no,
                            "code": cat,
                            "msg": scrub_secrets(desc[:180]),
                        }
                    )
            except json.JSONDecodeError:
                pass
        counts_by_tool["biome"] = biome_cnt

    # 3. Concatenated Global Namespace & WebGL2 GLSL Shader Integrity
    if "globals" in requested:
        glob_cnt = 0
        defined_ns: set[str] = set()
        used_ns_locs: list[tuple[str, Path, int]] = []

        for fpath in files:
            txt = fpath.read_text(encoding="utf-8", errors="replace")
            for m in _ROOT_NS_DEF_RE.finditer(txt):
                defined_ns.add(m.group(1))
            for idx, ln in enumerate(txt.splitlines(), start=1):
                for um in _ROOT_NS_USE_RE.finditer(ln):
                    used_ns_locs.append((um.group(1), fpath, idx))

            # Check GLSL `#version 300 es` template blocks for unbalanced braces/parens
            for gm in _GLSL_BLOCK_RE.finditer(txt):
                shader_name, glsl_src = gm.group(1), gm.group(2)
                # Strip GLSL comments before counting braces
                clean_glsl = re.sub(r"//[^\n]*|/\*[\s\S]*?\*/", "", glsl_src)
                if clean_glsl.count("{") != clean_glsl.count("}") or clean_glsl.count("(") != clean_glsl.count(")"):
                    glob_cnt += 1
                    line_no = txt.count("\n", 0, gm.start()) + 1
                    issues.append(
                        {
                            "tool": "globals",
                            "sev": "error",
                            "file": display_rel_path(fpath, base),
                            "line": line_no,
                            "code": "GLSL_UNBALANCED_DELIMITERS",
                            "msg": f"Shader '{shader_name}' has unbalanced '{{}}' or '()' delimiters.",
                        }
                    )

        # Only validate missing `root.<Namespace>` when scanning a broad repo with >= 5 globals
        if defined_ns and len(defined_ns) >= 5:
            reported_missing: set[tuple[str, Path]] = set()
            for ns_name, fpath, line_no in used_ns_locs:
                if ns_name not in defined_ns and (ns_name, fpath) not in reported_missing:
                    reported_missing.add((ns_name, fpath))
                    glob_cnt += 1
                    issues.append(
                        {
                            "tool": "globals",
                            "sev": "warning",
                            "file": display_rel_path(fpath, base),
                            "line": line_no,
                            "code": "UNKNOWN_GLOBAL_NAMESPACE",
                            "msg": f"'root.{ns_name}' is referenced but not defined in scanned files.",
                        }
                    )
        counts_by_tool["globals"] = glob_cnt

    # 4. Bundle Freshness Check (`source/client/build.mjs` -> `index.html` / `admin.html`)
    if "build" in requested:
        build_cnt = 0
        # Walk up at most 3 levels to locate repo root with `source/client/build.mjs`
        repo_root: Path | None = None
        probe = base
        for _ in range(4):
            if (probe / "source" / "client" / "build.mjs").exists():
                repo_root = probe
                break
            if probe.parent == probe:
                break
            probe = probe.parent

        if repo_root is not None:
            out_index = repo_root / "index.html"
            client_dir = repo_root / "source" / "client"
            shared_dir = repo_root / "source" / "shared"
            if out_index.exists() and client_dir.exists():
                idx_mtime = out_index.stat().st_mtime
                stale_sources: list[str] = []
                for check_dir in (client_dir, shared_dir):
                    if not check_dir.exists():
                        continue
                    for sf in check_dir.rglob("*"):
                        if sf.is_file() and sf.stat().st_mtime > idx_mtime + 1.0:
                            stale_sources.append(display_rel_path(sf, repo_root))
                if stale_sources:
                    build_cnt += 1
                    issues.append(
                        {
                            "tool": "build",
                            "sev": "warning",
                            "file": "index.html",
                            "line": 1,
                            "code": "STALE_CLIENT_BUNDLE",
                            "msg": (
                                f"index.html is older than {len(stale_sources)} source file(s) "
                                f"(e.g. {stale_sources[0]}). Run `npm run build` or `js_run_tests(..., run_build_first=True)`."
                            ),
                        }
                    )
        counts_by_tool["build"] = build_cnt

    issues.sort(key=lambda it: (_SEVERITY_RANK.get(it["sev"], 9), it["file"], it["line"]))
    cap = max(1, min(max_issues, 200))
    total_issues = len(issues)
    error_count = sum(1 for it in issues if it["sev"] == "error")

    return {
        "target": display_rel_path(target, base) or target.name,
        "scanned_files": len(files),
        "skipped_generated_bundles": skipped_bundles,
        "ok": error_count == 0,
        "autofix_applied": autofix_applied,
        "total_issues": total_issues,
        "error_count": error_count,
        "truncated": total_issues > cap,
        "counts_by_tool": counts_by_tool,
        "issues": issues[:cap],
    }


def _discover_node_test_files(target: Path, repo_root: Path) -> list[str]:
    if target.is_file():
        return [str(target)]

    # If target is repo root and package.json defines `"test": "node --test ..."`, use that canonical list!
    pkg_json = target / "package.json"
    if pkg_json.exists():
        try:
            pdata = json.loads(pkg_json.read_text(encoding="utf-8"))
            test_cmd = str((pdata.get("scripts") or {}).get("test") or "")
            if "node --test" in test_cmd:
                tokens = shlex.split(test_cmd)
                test_paths = [
                    str((target / tok).resolve())
                    for tok in tokens
                    if tok.endswith((".js", ".mjs", ".cjs")) and (target / tok).exists()
                ]
                if test_paths:
                    return test_paths
        except Exception:
            pass

    # Otherwise discover `test_*.{js,mjs,cjs}` and `*.test.{js,mjs,cjs}` under target
    found: list[str] = []
    for fpath in sorted(target.rglob("*")):
        if not fpath.is_file() or fpath.suffix.lower() not in {".js", ".mjs", ".cjs"}:
            continue
        if any(part in {"node_modules", ".git"} for part in fpath.parts):
            continue
        name = fpath.name.lower()
        if name.startswith("test_") or ".test." in name or ".spec." in name:
            # Optional skip list for host-dependent tests via `SKIP_TEST_FILES` env var
            skip_tests = {s.strip().lower() for s in os.environ.get("SKIP_TEST_FILES", "").split(",") if s.strip()}
            if name in skip_tests:
                continue
            found.append(str(fpath.resolve()))
    return found


def run_tests(
    target: str = ".",
    workspace: str | None = None,
    name_filter: str = "",
    run_build_first: bool = False,
    max_failures: int = 5,
    timeout_sec: int = 90,
) -> dict[str, Any]:
    """Execute Node 22 `node --test` using a compact JSON reporter (zero console/TAP log flood)."""
    if "," in target:
        resolved_list = [
            resolve_target_path(part.strip(), workspace=workspace, must_exist=True)
            for part in target.split(",")
            if part.strip()
        ]
        if not resolved_list:
            raise ValueError("No valid test targets provided.")
        anchor = resolved_list[0]
        test_files_override: list[str] | None = [str(p) for p in resolved_list]
    else:
        anchor = resolve_target_path(target, workspace=workspace, must_exist=True)
        test_files_override = None

    # Determine project root (directory containing package.json if present)
    repo_root = anchor if anchor.is_dir() else anchor.parent
    probe = repo_root
    for _ in range(4):
        if (probe / "package.json").exists():
            repo_root = probe
            break
        if probe.parent == probe:
            break
        probe = probe.parent

    env = _safe_subprocess_env()
    timeout = max(5, min(timeout_sec, 300))
    build_ok: bool | None = None

    if run_build_first:
        build_script = repo_root / "source" / "client" / "build.mjs"
        if build_script.exists():
            bproc = subprocess.run(
                ["node", str(build_script)],
                cwd=str(repo_root),
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            build_ok = bproc.returncode == 0
            if not build_ok:
                return {
                    "ok": False,
                    "build_failed": True,
                    "error": scrub_secrets((bproc.stderr or bproc.stdout).strip()[-800:]),
                }

    test_files = (
        test_files_override
        if test_files_override is not None
        else _discover_node_test_files(anchor, repo_root)
    )

    if not test_files:
        return {
            "ok": False,
            "total": 0,
            "note": f"No Node test files (`test_*.mjs`/`*.test.js`) found under '{target}'.",
        }

    reporter_url = _REPORTER_PATH.as_uri()
    cmd = ["node", "--test", f"--test-reporter={reporter_url}"]
    if name_filter.strip():
        cmd.append(f"--test-name-pattern={name_filter.strip()}")
    cmd.extend(test_files)

    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(repo_root),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "timed_out": True,
            "timeout_sec": timeout,
            "files_count": len(test_files),
            "msg": f"`node --test` timed out after {timeout}s.",
        }
    elapsed = round(time.perf_counter() - t0, 3)

    marker = "__JS_INTEL_TEST_JSON__:"
    combined_out = proc.stdout or ""
    if marker in combined_out:
        json_line = combined_out.split(marker)[-1].strip().splitlines()[0]
        parsed = json.loads(json_line)
        cap = max(1, min(max_failures, 20))
        failures = parsed.get("failures", [])[:cap]
        for f_item in failures:
            raw_f = f_item.get("file", "")
            if raw_f:
                f_item["file"] = display_rel_path(Path(raw_f), repo_root)
            f_item["message"] = scrub_secrets(f_item.get("message", ""))
            f_item["stack"] = scrub_secrets(f_item.get("stack", ""))

        res: dict[str, Any] = {
            "ok": proc.returncode == 0 and parsed.get("failed", 0) == 0 and parsed.get("total", 0) > 0,
            "files_executed": len(test_files),
            "total": parsed.get("total", 0),
            "passed": parsed.get("passed", 0),
            "failed": parsed.get("failed", 0),
            "skipped": parsed.get("skipped", 0),
            "duration_s": elapsed,
            "failures": failures,
        }
        if build_ok is not None:
            res["bundle_rebuilt"] = build_ok
        return res

    tail = "\n".join((combined_out + "\n" + (proc.stderr or "")).strip().splitlines()[-18:])
    return {
        "ok": proc.returncode == 0,
        "exit_code": proc.returncode,
        "files_executed": len(test_files),
        "duration_s": elapsed,
        "output_tail": scrub_secrets(tail),
    }
