"""Privacy-preserving (zero-content) SQLite WAL telemetry for MCP & REST tool executions.

Stores ONLY structural counters (timestamp, transport, tool name, project basename, target extension,
duration_ms, response/baseline token estimates, file/issue counts, and ok/error status).
NEVER stores source code, symbol names, queries, diffs, file contents, or sensitive paths.
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

from app.config import DEFAULT_WORKSPACE, SERVICE_VERSION, get_allowed_roots, resolve_target_path

CHARS_PER_TOKEN = 3.8


def get_db_path() -> Path:
    raw = os.environ.get("METRICS_DB_PATH", "/data/metrics.sqlite3")
    p = Path(raw)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    except OSError:
        fallback = Path("/tmp/py_code_intel_metrics.sqlite3")
        fallback.parent.mkdir(parents=True, exist_ok=True)
        return fallback


def _connect() -> sqlite3.Connection:
    db_path = get_db_path()
    conn = sqlite3.connect(str(db_path), timeout=3.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=3000;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tool_calls (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            transport TEXT NOT NULL,
            tool TEXT NOT NULL,
            project TEXT NOT NULL,
            scope_ext TEXT NOT NULL,
            status TEXT NOT NULL,
            duration_ms REAL NOT NULL,
            response_bytes INTEGER NOT NULL,
            baseline_bytes INTEGER NOT NULL,
            response_tokens INTEGER NOT NULL,
            saved_tokens INTEGER NOT NULL,
            files_count INTEGER NOT NULL,
            items_count INTEGER NOT NULL
        );
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tool_calls_ts ON tool_calls(ts);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tool_calls_tool ON tool_calls(tool);")
    return conn


def _est_tokens(byte_count: int) -> int:
    if byte_count <= 0:
        return 0
    return max(1, round(byte_count / CHARS_PER_TOKEN))


def infer_project_and_target(kwargs: dict[str, Any]) -> tuple[str, str, Path | None]:
    """Derive only the non-sensitive project folder basename and target extension (`.py` or `dir`)."""
    raw_ws = kwargs.get("workspace")
    raw_path = (
        kwargs.get("file_path")
        or kwargs.get("path")
        or kwargs.get("target")
        or kwargs.get("workspace_path")
        or "."
    )
    first_path = str(raw_path).split(",")[0].strip() if raw_path else "."

    resolved: Path | None = None
    try:
        resolved = resolve_target_path(first_path, workspace=raw_ws, must_exist=True)
    except Exception:
        resolved = None

    if resolved is not None:
        scope_ext = resolved.suffix.lower() if resolved.is_file() else "dir"
        project = _extract_project_basename(resolved)
        return project, (scope_ext or "file"), resolved

    if raw_ws and str(raw_ws).strip():
        return Path(str(raw_ws).strip().replace("\\", "/")).name[:40], "unknown", None
    return DEFAULT_WORKSPACE.name[:40] or "default", "unknown", None


def _extract_project_basename(resolved: Path) -> str:
    allowed = get_allowed_roots()
    # Prefer child folder right beneath broad mount roots (`/workspace/<project>`, `/repos/<project>`)
    broad_mounts = {r.resolve() for r in allowed if r.name in {"workspace", "workspaces", "projects", "repos"}}
    for mount in broad_mounts:
        try:
            rel = resolved.resolve().relative_to(mount)
            if rel.parts:
                return rel.parts[0][:40]
        except ValueError:
            continue
    if DEFAULT_WORKSPACE.exists():
        try:
            resolved.resolve().relative_to(DEFAULT_WORKSPACE.resolve())
            return DEFAULT_WORKSPACE.name[:40]
        except ValueError:
            pass
    return (resolved.name if resolved.is_dir() else resolved.parent.name)[:40] or "workspace"


def estimate_metrics_from_result(
    tool_name: str,
    result: Any,
    response_bytes: int,
    resolved_target: Path | None,
) -> tuple[int, int, int]:
    """Return `(baseline_bytes, files_count, items_count)` conservatively from structural outputs."""
    files_count = 1
    items_count = 0
    file_size = 0
    if resolved_target is not None and resolved_target.is_file():
        try:
            file_size = resolved_target.stat().st_size
        except OSError:
            file_size = 0

    if isinstance(result, dict):
        if "python_files" in result:
            files_count = int(result.get("python_files") or 0)
            items_count = len(result.get("complexity_hotspots") or [])
        elif "source_files" in result:
            files_count = int(result.get("source_files") or 0)
            items_count = len(result.get("complexity_hotspots") or [])
        elif "scanned_files" in result:
            files_count = int(result.get("scanned_files") or 0)
            items_count = int(result.get("total_issues") or result.get("total_hits") or 0)
        elif "files_executed" in result:
            files_count = int(result.get("files_executed") or 1)
            items_count = int(result.get("total") or 0)
        elif "total" in result and "passed" in result:
            files_count = 1
            items_count = int(result.get("total") or 0)
        elif "files_changed_count" in result:
            files_count = int(result.get("files_changed_count") or 0)
            items_count = int(result.get("total_replacements") or files_count)
        elif "functions" in result:
            files_count = 1
            items_count = len(result.get("functions") or []) + len(result.get("classes") or [])
        elif "matches" in result:
            files_count = 1
            items_count = len(result.get("matches") or [])
        elif "blast_radius_files" in result:
            files_count = max(1, int(result.get("blast_radius_files") or 0))
            items_count = files_count
        elif "http_api_routes_count" in result:
            files_count = 1
            items_count = int(result.get("http_api_routes_count") or 0) + int(
                result.get("ws_message_types_count") or 0
            )

    # Conservative, realistic baseline bytes (what raw read_file / grep / noisy CLI output would have cost)
    if tool_name.endswith("_outline"):
        baseline = max(response_bytes, min(file_size, 220_000))
    elif tool_name.endswith("_read_symbol"):
        baseline = max(response_bytes, min(file_size, 110_000))
    elif tool_name.endswith(("_workspace_map", "_protocol_map")):
        baseline = max(response_bytes, min(max(files_count, 4) * 3_400, 160_000))
    elif tool_name.endswith(("_find_references", "_impact_graph")):
        baseline = max(response_bytes, min(max(files_count, 3) * 1_800, 95_000))
    elif tool_name.endswith("_diagnose"):
        baseline = max(response_bytes, min(3_600 + files_count * 520 + items_count * 180, 120_000))
    elif tool_name.endswith("_run_tests"):
        baseline = max(response_bytes, min(3_200 + max(items_count, 1) * 320, 110_000))
    elif tool_name.endswith("_refactor_rename"):
        baseline = max(response_bytes, min(2_400 + max(files_count, 1) * 4_200, 150_000))
    else:
        baseline = response_bytes

    return int(baseline), int(max(0, files_count)), int(max(0, items_count))


def execute_with_telemetry(
    transport: str,
    tool_name: str,
    fn,
    *args,
    **kwargs,
) -> Any:
    """Wrap a tool execution and persist zero-content operational statistics in SQLite WAL."""
    if os.environ.get("DISABLE_MCP_TELEMETRY") == "1":
        return fn(*args, **kwargs)

    project, scope_ext, resolved_target = infer_project_and_target(kwargs)
    t0 = time.perf_counter()
    status = "ok"
    result: Any = None
    try:
        result = fn(*args, **kwargs)
        return result
    except Exception:
        status = "error"
        raise
    finally:
        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        try:
            if status == "ok" and result is not None:
                raw_json = json.dumps(result, ensure_ascii=False)
                resp_bytes = len(raw_json.encode("utf-8"))
                base_bytes, files_cnt, items_cnt = estimate_metrics_from_result(
                    tool_name, result, resp_bytes, resolved_target
                )
            else:
                resp_bytes = 120
                base_bytes = 120
                files_cnt = 0
                items_cnt = 0

            resp_tok = _est_tokens(resp_bytes)
            base_tok = _est_tokens(base_bytes)
            saved_tok = max(0, base_tok - resp_tok)

            conn = _connect()
            try:
                conn.execute(
                    """
                    INSERT INTO tool_calls (
                        ts, transport, tool, project, scope_ext, status,
                        duration_ms, response_bytes, baseline_bytes,
                        response_tokens, saved_tokens, files_count, items_count
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        time.time(),
                        transport,
                        tool_name,
                        project,
                        scope_ext,
                        status,
                        duration_ms,
                        resp_bytes,
                        base_bytes,
                        resp_tok,
                        saved_tok,
                        files_cnt,
                        items_cnt,
                    ),
                )
                # Keep table bounded cleanly (cap at 50,000 rows)
                conn.execute(
                    """
                    DELETE FROM tool_calls
                    WHERE id NOT IN (SELECT id FROM tool_calls ORDER BY id DESC LIMIT 50000)
                    """
                )
                conn.commit()
            finally:
                conn.close()
        except Exception:
            # Telemetry must NEVER break a real tool response
            pass


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, math.ceil((pct / 100.0) * len(sorted_vals)) - 1))
    return round(sorted_vals[idx], 1)


def query_stats(service_name: str, window_hours: int = 72) -> dict[str, Any]:
    """Return aggregated, zero-content operational statistics for `/api/v1/stats` and `/dashboard`."""
    now = time.time()
    use_all = window_hours <= 0
    cutoff = 0.0 if use_all else (now - window_hours * 3600.0)

    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT ts, transport, tool, project, scope_ext, status,
                   duration_ms, response_bytes, baseline_bytes,
                   response_tokens, saved_tokens, files_count, items_count
            FROM tool_calls
            WHERE ts >= ?
            ORDER BY ts ASC
            """,
            (cutoff,),
        ).fetchall()
    finally:
        conn.close()

    total_calls = len(rows)
    ok_calls = sum(1 for r in rows if r["status"] == "ok")
    err_calls = total_calls - ok_calls
    resp_tokens = sum(int(r["response_tokens"]) for r in rows)
    saved_tokens = sum(int(r["saved_tokens"]) for r in rows)
    baseline_tokens = resp_tokens + saved_tokens
    savings_pct = round((saved_tokens / baseline_tokens) * 100.0, 1) if baseline_tokens > 0 else 0.0

    durations = sorted(float(r["duration_ms"]) for r in rows)
    avg_ms = round(sum(durations) / len(durations), 1) if durations else 0.0
    p95_ms = _percentile(durations, 95.0)

    files_processed = sum(int(r["files_count"]) for r in rows)
    items_processed = sum(int(r["items_count"]) for r in rows)
    tests_runs = sum(1 for r in rows if r["tool"].endswith("_run_tests"))
    tests_cases = sum(int(r["items_count"]) for r in rows if r["tool"].endswith("_run_tests"))
    diagnose_runs = sum(1 for r in rows if r["tool"].endswith("_diagnose"))
    diagnose_findings = sum(int(r["items_count"]) for r in rows if r["tool"].endswith("_diagnose"))

    # Per-tool breakdown
    by_tool_map: dict[str, dict[str, Any]] = {}
    for r in rows:
        tname = r["tool"]
        slot = by_tool_map.setdefault(
            tname,
            {
                "tool": tname,
                "calls": 0,
                "ok": 0,
                "errors": 0,
                "durations": [],
                "response_tokens": 0,
                "saved_tokens": 0,
                "files_count": 0,
                "items_count": 0,
            },
        )
        slot["calls"] += 1
        if r["status"] == "ok":
            slot["ok"] += 1
        else:
            slot["errors"] += 1
        slot["durations"].append(float(r["duration_ms"]))
        slot["response_tokens"] += int(r["response_tokens"])
        slot["saved_tokens"] += int(r["saved_tokens"])
        slot["files_count"] += int(r["files_count"])
        slot["items_count"] += int(r["items_count"])

    by_tool: list[dict[str, Any]] = []
    for slot in by_tool_map.values():
        durs = sorted(slot.pop("durations"))
        base_t = slot["response_tokens"] + slot["saved_tokens"]
        slot["avg_ms"] = round(sum(durs) / len(durs), 1) if durs else 0.0
        slot["p95_ms"] = _percentile(durs, 95.0)
        slot["savings_pct"] = round((slot["saved_tokens"] / base_t) * 100.0, 1) if base_t > 0 else 0.0
        by_tool.append(slot)
    by_tool.sort(key=lambda x: (x["saved_tokens"], x["calls"]), reverse=True)

    # Per-transport breakdown (`mcp_stdio`, `mcp_http`, `rest_api`)
    by_transport_map: dict[str, dict[str, Any]] = {}
    for r in rows:
        tr = r["transport"]
        slot = by_transport_map.setdefault(tr, {"transport": tr, "calls": 0, "saved_tokens": 0})
        slot["calls"] += 1
        slot["saved_tokens"] += int(r["saved_tokens"])
    by_transport = sorted(by_transport_map.values(), key=lambda x: x["calls"], reverse=True)

    # Per-project breakdown (folder basename only)
    by_project_map: dict[str, dict[str, Any]] = {}
    for r in rows:
        pj = r["project"]
        slot = by_project_map.setdefault(
            pj,
            {"project": pj, "calls": 0, "files_count": 0, "saved_tokens": 0, "response_tokens": 0},
        )
        slot["calls"] += 1
        slot["files_count"] += int(r["files_count"])
        slot["saved_tokens"] += int(r["saved_tokens"])
        slot["response_tokens"] += int(r["response_tokens"])
    by_project = sorted(by_project_map.values(), key=lambda x: x["calls"], reverse=True)[:15]

    # Adaptive timeline buckets (24 buckets across selected window)
    bucket_count = 24
    effective_hours = window_hours if window_hours > 0 else 72
    span_sec = max(3600.0, effective_hours * 3600.0)
    bucket_sec = span_sec / bucket_count
    start_ts = now - span_sec
    buckets = [
        {
            "bucket_start": round(start_ts + i * bucket_sec),
            "calls": 0,
            "saved_tokens": 0,
            "response_tokens": 0,
            "errors": 0,
        }
        for i in range(bucket_count)
    ]
    for r in rows:
        rts = float(r["ts"])
        if rts < start_ts:
            continue
        b_idx = min(bucket_count - 1, max(0, int((rts - start_ts) / bucket_sec)))
        buckets[b_idx]["calls"] += 1
        buckets[b_idx]["saved_tokens"] += int(r["saved_tokens"])
        buckets[b_idx]["response_tokens"] += int(r["response_tokens"])
        if r["status"] != "ok":
            buckets[b_idx]["errors"] += 1

    # Recent 25 structural events (zero content!)
    recent_calls = [
        {
            "ts": round(float(r["ts"]), 2),
            "service": service_name,
            "transport": r["transport"],
            "tool": r["tool"],
            "project": r["project"],
            "scope_ext": r["scope_ext"],
            "status": r["status"],
            "duration_ms": round(float(r["duration_ms"]), 1),
            "files_count": int(r["files_count"]),
            "items_count": int(r["items_count"]),
            "response_tokens": int(r["response_tokens"]),
            "saved_tokens": int(r["saved_tokens"]),
        }
        for r in reversed(rows[-25:])
    ]

    return {
        "service": service_name,
        "version": SERVICE_VERSION,
        "privacy_policy": "zero-content-metadata-only",
        "generated_at": round(now, 2),
        "window_hours": window_hours,
        "kpis": {
            "total_calls": total_calls,
            "ok_calls": ok_calls,
            "error_calls": err_calls,
            "success_rate_pct": round((ok_calls / total_calls) * 100.0, 1) if total_calls else 100.0,
            "response_tokens": resp_tokens,
            "saved_tokens": saved_tokens,
            "baseline_tokens": baseline_tokens,
            "savings_pct": savings_pct,
            "avg_latency_ms": avg_ms,
            "p95_latency_ms": p95_ms,
            "files_processed": files_processed,
            "items_processed": items_processed,
            "test_runs": tests_runs,
            "test_cases_executed": tests_cases,
            "diagnose_runs": diagnose_runs,
            "diagnose_findings": diagnose_findings,
        },
        "timeline": buckets,
        "by_tool": by_tool,
        "by_transport": by_transport,
        "by_project": by_project,
        "recent_calls": recent_calls,
    }
