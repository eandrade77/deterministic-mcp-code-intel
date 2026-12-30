from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from app.ast_engine import inspect_eventlet_monkey_patch
from app.config import (
    display_rel_path,
    is_forbidden_secret_path,
    iter_python_files,
    resolve_target_path,
    scrub_secrets,
)
from app.dep_installer import (
    ensure_runtime_python,
    extract_missing_modules,
    resolve_and_install_missing,
)

_SEVERITY_RANK = {"error": 0, "high": 0, "medium": 1, "warning": 2, "info": 3}


def _safe_subprocess_env(extra_pythonpath: Path | None = None) -> dict[str, str]:
    """Build a clean environment for child tools without leaking host secrets."""
    keep_keys = {"PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "TEMP", "TMP", "LANG", "LC_ALL"}
    env = {k: v for k, v in os.environ.items() if k in keep_keys}
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["EVENTLET_NO_GREENDNS"] = "yes"
    if extra_pythonpath is not None:
        existing = os.environ.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            f"{extra_pythonpath}{os.pathsep}{existing}" if existing else str(extra_pythonpath)
        )
    return env


def diagnose(
    path: str = ".",
    workspace: str | None = None,
    select_tools: str = "ruff,pyright,deadcode,security",
    autofix: bool = False,
    max_issues: int = 50,
) -> dict[str, Any]:
    """Run unified static diagnostics (syntax, ruff, basedpyright, vulture, bandit) and return compact JSON."""
    target = resolve_target_path(path, workspace=workspace, must_exist=True)
    base = target if target.is_dir() else target.parent
    py_files = iter_python_files(target, max_files=1000)

    if not py_files:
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

    # 1. Fast AST Syntax Gate & Eventlet Monkey-Patch Hygiene (always active)
    syntax_cnt = 0
    eventlet_cnt = 0
    eventlet_patch_lines: dict[Path, int] = {}
    for pf in py_files:
        try:
            tree = ast.parse(pf.read_text(encoding="utf-8", errors="replace"), filename=pf.name)
        except SyntaxError as exc:
            syntax_cnt += 1
            issues.append(
                {
                    "tool": "syntax",
                    "sev": "error",
                    "file": display_rel_path(pf, base),
                    "line": exc.lineno or 1,
                    "code": "E999",
                    "msg": scrub_secrets(exc.msg or "SyntaxError"),
                }
            )
            continue

        epatch = inspect_eventlet_monkey_patch(tree)
        patch_line = epatch["monkey_patch_line"]
        if patch_line is not None:
            eventlet_patch_lines[pf.resolve()] = patch_line
            if not epatch["is_top_level"]:
                eventlet_cnt += 1
                issues.append(
                    {
                        "tool": "eventlet",
                        "sev": "warning",
                        "file": display_rel_path(pf, base),
                        "line": patch_line,
                        "code": "EVT002",
                        "msg": "eventlet.monkey_patch() called inside nested block/function; place at module top before network/framework imports.",
                    }
                )
            for imp_line, mod_name in epatch["pre_patch_sensitive_imports"]:
                eventlet_cnt += 1
                issues.append(
                    {
                        "tool": "eventlet",
                        "sev": "error",
                        "file": display_rel_path(pf, base),
                        "line": imp_line,
                        "code": "EVT001",
                        "msg": f"'{mod_name}' imported before eventlet.monkey_patch() (L{patch_line}); risks cooperative greenlet deadlocks.",
                    }
                )
    if syntax_cnt:
        counts_by_tool["syntax"] = syntax_cnt
    if eventlet_cnt:
        counts_by_tool["eventlet"] = eventlet_cnt

    file_strs = [str(f) for f in py_files]
    env = _safe_subprocess_env(base)

    # 2. Ruff (Lint & Bugbear & Import Hygiene)
    if "ruff" in requested:
        if autofix:
            subprocess.run(
                [sys.executable, "-m", "ruff", "check", "--fix", "--quiet", *file_strs],
                cwd=str(base),
                env=env,
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
            autofix_applied = True

        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "ruff",
                "check",
                "--output-format",
                "json",
                "--select",
                "E,F,W,B,I,UP,SIM",
                "--ignore",
                "E501",
                *file_strs,
            ],
            cwd=str(base),
            env=env,
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        ruff_cnt = 0
        if proc.stdout.strip():
            try:
                items = json.loads(proc.stdout)
                for it in items:
                    fname = Path(it.get("filename", ""))
                    if is_forbidden_secret_path(fname):
                        continue
                    code = it.get("code") or "RUFF"
                    row_num = int(it.get("location", {}).get("row", 1))
                    # Suppress false-positive E402 below eventlet.monkey_patch() so agents never hoist imports above it
                    patch_row = eventlet_patch_lines.get(fname.resolve())
                    if code == "E402" and patch_row is not None and row_num > patch_row:
                        continue
                    sev = "error" if code.startswith(("F", "E9", "B0")) else "warning"
                    ruff_cnt += 1
                    issues.append(
                        {
                            "tool": "ruff",
                            "sev": sev,
                            "file": display_rel_path(fname, base),
                            "line": row_num,
                            "code": code,
                            "msg": scrub_secrets(it.get("message", "")),
                            "fixable": it.get("fix") is not None,
                        }
                    )
            except json.JSONDecodeError:
                pass
        counts_by_tool["ruff"] = ruff_cnt

    # 3. Basedpyright (Type & Attribute & Call Signature Verification)
    if "pyright" in requested or "basedpyright" in requested:
        pyright_targets = [str(target)] if target.is_file() else file_strs[:250]
        proc = subprocess.run(
            [sys.executable, "-m", "basedpyright", "--outputjson", *pyright_targets],
            cwd=str(base),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        pyright_cnt = 0
        if proc.stdout.strip():
            try:
                payload = json.loads(proc.stdout)
                for diag in payload.get("generalDiagnostics", []):
                    sev_raw = str(diag.get("severity", "warning")).lower()
                    if sev_raw not in {"error", "warning"}:
                        continue
                    rule = diag.get("rule") or "typecheck"
                    # Skip noisy missing-type-stub warnings in untyped scripts; keep real errors
                    if rule in {"reportMissingTypeStubs", "reportUnknownMemberType", "reportUnknownVariableType", "reportUnknownArgumentType", "reportUnknownParameterType"}:
                        continue
                    f_raw = Path(diag.get("file", ""))
                    if is_forbidden_secret_path(f_raw):
                        continue
                    line_no = int(diag.get("range", {}).get("start", {}).get("line", 0)) + 1
                    msg_first = (diag.get("message") or "").splitlines()[0].strip()
                    pyright_cnt += 1
                    issues.append(
                        {
                            "tool": "pyright",
                            "sev": sev_raw,
                            "file": display_rel_path(f_raw, base),
                            "line": line_no,
                            "code": rule,
                            "msg": scrub_secrets(msg_first[:160]),
                        }
                    )
            except json.JSONDecodeError:
                pass
        counts_by_tool["pyright"] = pyright_cnt

    # 4. Vulture (Dead Code / Unused Symbols >= 80% confidence)
    if "deadcode" in requested or "vulture" in requested:
        dead_cnt = 0
        try:
            import vulture  # type: ignore[import-untyped]

            v = vulture.Vulture()
            v.scavenge(file_strs)
            for item in v.get_unused_code(min_confidence=80):
                fname = Path(str(item.filename))
                if is_forbidden_secret_path(fname):
                    continue
                dead_cnt += 1
                issues.append(
                    {
                        "tool": "deadcode",
                        "sev": "info",
                        "file": display_rel_path(fname, base),
                        "line": int(item.first_lineno),
                        "code": f"UNUSED_{str(item.typ).upper()}",
                        "msg": f"Unused {item.typ} '{item.name}' ({item.confidence}% confidence)",
                    }
                )
        except Exception:
            pass
        counts_by_tool["deadcode"] = dead_cnt

    # 5. Bandit (Security Audit: Medium & High severity)
    if "security" in requested or "bandit" in requested:
        non_test_files = [str(f) for f in py_files if not f.name.startswith("test_")]
        sec_cnt = 0
        if non_test_files:
            proc = subprocess.run(
                [sys.executable, "-m", "bandit", "-f", "json", "-ll", "-q", *non_test_files[:300]],
                cwd=str(base),
                env=env,
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
            if proc.stdout.strip():
                try:
                    bdata = json.loads(proc.stdout)
                    for res in bdata.get("results", []):
                        fname = Path(res.get("filename", ""))
                        if is_forbidden_secret_path(fname):
                            continue
                        sev = str(res.get("issue_severity", "MEDIUM")).lower()
                        sec_cnt += 1
                        issues.append(
                            {
                                "tool": "security",
                                "sev": "error" if sev == "high" else "warning",
                                "file": display_rel_path(fname, base),
                                "line": int(res.get("line_number", 1)),
                                "code": res.get("test_id", "BANDIT"),
                                "msg": scrub_secrets(res.get("issue_text", "")[:160]),
                            }
                        )
                except json.JSONDecodeError:
                    pass
        counts_by_tool["security"] = sec_cnt

    # Prioritize errors > warnings > info so truncation never hides critical bugs
    issues.sort(key=lambda it: (_SEVERITY_RANK.get(it["sev"], 9), it["file"], it["line"]))
    cap = max(1, min(max_issues, 200))
    total_issues = len(issues)
    error_count = sum(1 for it in issues if it["sev"] == "error")

    return {
        "target": display_rel_path(target, base) or target.name,
        "scanned_files": len(py_files),
        "ok": error_count == 0,
        "autofix_applied": autofix_applied,
        "total_issues": total_issues,
        "error_count": error_count,
        "truncated": total_issues > cap,
        "counts_by_tool": counts_by_tool,
        "issues": issues[:cap],
    }


def _execute_pytest_once(
    py_exec: str,
    resolved: Path,
    cwd_dir: Path,
    k_filter: str,
    max_failures: int,
    timeout: int,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="pyintel_pytest_") as tmpdir:
        xml_path = Path(tmpdir) / "junit.xml"
        cmd = [
            py_exec,
            "-m",
            "pytest",
            str(resolved),
            "-q",
            "--tb=short",
            "--no-header",
            "--disable-warnings",
            f"--maxfail={max(1, min(max_failures * 2, 25))}",
            f"--junitxml={xml_path}",
        ]
        if k_filter.strip():
            cmd.extend(["-k", k_filter.strip()])

        t0 = time.perf_counter()
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(cwd_dir),
                env=_safe_subprocess_env(cwd_dir),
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
                "msg": f"pytest timed out after {timeout}s on '{resolved.name}'",
            }
        elapsed = round(time.perf_counter() - t0, 3)

        if xml_path.exists():
            parsed = _parse_junit_xml(xml_path, max_failures=max_failures)
            parsed["duration_s"] = elapsed
            parsed["exit_code"] = proc.returncode
            if proc.returncode == 5:
                parsed["ok"] = False
                parsed["note"] = "No tests collected matching target/filter."
            elif proc.returncode != 0 and parsed["failed"] == 0 and parsed["errors"] == 0:
                tail = "\n".join((proc.stdout + "\n" + proc.stderr).strip().splitlines()[-15:])
                parsed["ok"] = False
                parsed["collection_output"] = scrub_secrets(tail)
            return parsed

        tail = "\n".join((proc.stdout + "\n" + proc.stderr).strip().splitlines()[-20:])
        return {
            "ok": proc.returncode == 0,
            "exit_code": proc.returncode,
            "duration_s": elapsed,
            "output_tail": scrub_secrets(tail),
        }


def run_tests(
    target: str = ".",
    workspace: str | None = None,
    k_filter: str = "",
    max_failures: int = 5,
    timeout_sec: int = 60,
    auto_install_missing: bool = True,
) -> dict[str, Any]:
    """Execute pytest in a clean Linux sandbox with `uv` self-healing for missing deps."""
    resolved = resolve_target_path(target, workspace=workspace, must_exist=True)
    cwd_dir = resolved if resolved.is_dir() else resolved.parent
    timeout = max(5, min(timeout_sec, 300))
    py_exec = ensure_runtime_python()

    result = _execute_pytest_once(
        py_exec=py_exec,
        resolved=resolved,
        cwd_dir=cwd_dir,
        k_filter=k_filter,
        max_failures=max_failures,
        timeout=timeout,
    )

    if auto_install_missing and not result.get("ok") and not result.get("timed_out"):
        raw_blob = str(result.get("collection_output") or result.get("output_tail") or "")
        missing = extract_missing_modules(raw_blob, failures=result.get("failures"))
        if missing:
            already: set[str] = set()
            heal = resolve_and_install_missing(
                missing_modules=missing,
                start_dir=cwd_dir,
                py_exec=py_exec,
                already_attempted=already,
            )
            if heal.get("installed"):
                retried = _execute_pytest_once(
                    py_exec=py_exec,
                    resolved=resolved,
                    cwd_dir=cwd_dir,
                    k_filter=k_filter,
                    max_failures=max_failures,
                    timeout=timeout,
                )
                retried["self_heal_retried"] = True
                retried["auto_installed_deps"] = heal["installed"]
                if heal.get("skipped"):
                    retried["self_heal_skipped"] = heal["skipped"]
                return retried
            result["self_heal_retried"] = False
            if heal.get("skipped"):
                result["self_heal_skipped"] = heal["skipped"]
            if heal.get("errors"):
                result["self_heal_errors"] = heal["errors"]

    return result


def _parse_junit_xml(xml_path: Path, max_failures: int) -> dict[str, Any]:
    tree = ET.parse(xml_path)
    root = tree.getroot()
    suites = list(root.findall("testsuite")) if root.tag == "testsuites" else [root]

    total = 0
    failures_cnt = 0
    errors_cnt = 0
    skipped_cnt = 0
    failure_details: list[dict[str, Any]] = []

    for suite in suites:
        total += int(suite.attrib.get("tests", 0))
        failures_cnt += int(suite.attrib.get("failures", 0))
        errors_cnt += int(suite.attrib.get("errors", 0))
        skipped_cnt += int(suite.attrib.get("skipped", 0))

        for case in suite.findall("testcase"):
            fail_el = case.find("failure")
            err_el = case.find("error")
            problem = fail_el if fail_el is not None else err_el
            if problem is None:
                continue
            if len(failure_details) >= max(1, min(max_failures, 20)):
                continue
            cls_name = case.attrib.get("classname", "")
            test_name = case.attrib.get("name", "")
            node_id = f"{cls_name}::{test_name}" if cls_name else test_name
            msg = scrub_secrets((problem.attrib.get("message") or "").splitlines()[0][:180])
            tb_lines = (problem.text or "").strip().splitlines()
            compact_tb = "\n".join(tb_lines[-12:])
            failure_details.append(
                {
                    "test": node_id,
                    "kind": "failure" if fail_el is not None else "error",
                    "message": msg,
                    "traceback": scrub_secrets(compact_tb),
                }
            )

    passed = max(0, total - failures_cnt - errors_cnt - skipped_cnt)
    return {
        "ok": (failures_cnt == 0 and errors_cnt == 0 and total > 0),
        "total": total,
        "passed": passed,
        "failed": failures_cnt,
        "errors": errors_cnt,
        "skipped": skipped_cnt,
        "failures": failure_details,
    }
