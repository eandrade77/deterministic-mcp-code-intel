from __future__ import annotations

from pathlib import Path

import pytest

from app import config, service


@pytest.fixture(autouse=True)
def isolated_metrics_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db_file = tmp_path / "test_js_metrics.sqlite3"
    monkeypatch.setenv("METRICS_DB_PATH", str(db_file))
    return db_file


@pytest.fixture()
def sample_js_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    repo = tmp_path / "mini_app"
    (repo / "source" / "client" / "js").mkdir(parents=True)
    (repo / "source" / "client" / "admin").mkdir(parents=True)
    (repo / "source" / "server").mkdir(parents=True)
    (repo / "trabalho").mkdir(parents=True)

    monkeypatch.setattr(config, "DEFAULT_WORKSPACE", repo.resolve())
    monkeypatch.setattr(config, "_RAW_ROOTS", str(tmp_path.resolve()))

    (repo / "package.json").write_text(
        '{"name": "mini-app", "scripts": {"build": "node source/client/build.mjs", "test": "node --test trabalho/test_math.mjs"}}',
        encoding="utf-8",
    )
    (repo / "source" / "client" / "build.mjs").write_text("// build stub\n", encoding="utf-8")
    # Generated root bundle that MUST be auto-skipped
    (repo / "index.html").write_text("<script>function computeBeat(){}</script>\n", encoding="utf-8")

    # Client IIFE + GLSL shader + root.AppBeat global export
    (repo / "source" / "client" / "js" / "10_beat.js").write_text(
        "(function (root) {\n"
        "  'use strict';\n"
        "  const BEAT_VERT = `#version 300 es\n"
        "  uniform float uBeat;\n"
        "  void main() { gl_Position = vec4(uBeat); }`;\n\n"
        "  function computeBeat(bpm, elapsedSec) {\n"
        "    // computeBeat mentioned inside comment must be ignored by AST refs\n"
        "    return Math.floor((bpm / 60) * elapsedSec);\n"
        "  }\n\n"
        "  root.AppBeat = { computeBeat };\n"
        "})(globalThis);\n",
        encoding="utf-8",
    )

    # Client main consuming root.AppBeat + nested helper inside boot() + WS send + fetch('/api/status')
    (repo / "source" / "client" / "js" / "50_main.js").write_text(
        "(function (root) {\n"
        "  function boot() {\n"
        "    function syncPulse(sec) {\n"
        "      fetch('/api/status');\n"
        "      wsSend({ type: 'beat_sync', beat: root.AppBeat.computeBeat(120, sec) });\n"
        "    }\n"
        "    return syncPulse;\n"
        "  }\n"
        "  root.AppMain = { boot };\n"
        "})(globalThis);\n",
        encoding="utf-8",
    )

    # Inline HTML script (preserving exact HTML line numbers!)
    (repo / "source" / "client" / "admin" / "admin.html").write_text(
        "<!doctype html>\n"
        "<html><body><h1>Painel</h1>\n"
        "<script>\n"
        "async function loadAdminMetrics() {\n"
        "  const r = await fetch('/api/status');\n"
        "  return r;\n"
        "}\n"
        "</script>\n"
        "</body></html>\n",
        encoding="utf-8",
    )

    # Server ESM handling `/api/status` and WS `case 'beat_sync':`
    (repo / "source" / "server" / "ws.mjs").write_text(
        "export function handlePacket(msg) {\n"
        "  if (msg.url === '/api/status') return { ok: true };\n"
        "  switch (msg.type) {\n"
        "    case 'beat_sync':\n"
        "      return msg.beat * 2;\n"
        "    default:\n"
        "      return 0;\n"
        "  }\n"
        "}\n",
        encoding="utf-8",
    )

    # Node --test suite (with noisy console.log to verify JSON reporter strips spam!)
    (repo / "trabalho" / "test_math.mjs").write_text(
        "import test from 'node:test';\n"
        "import assert from 'node:assert/strict';\n"
        "import { handlePacket } from '../source/server/ws.mjs';\n\n"
        "test('beat_sync doubles beat', () => {\n"
        "  console.log('NOISY_SERVER_LOG_LINE_THAT_SHOULD_NOT_POLLUTE_OUTPUT');\n"
        "  assert.equal(handlePacket({ type: 'beat_sync', beat: 4 }), 8);\n"
        "});\n",
        encoding="utf-8",
    )

    (repo / ".env").write_text("R2_SECRET_KEY=super-secret-token\n", encoding="utf-8")
    return repo


def test_workspace_map_skips_generated_root_index(sample_js_repo: Path) -> None:
    res = service.workspace_map(path=str(sample_js_repo))
    assert "index.html" in res["skipped_generated_bundles"]
    assert res["glsl_shaders_count"] == 1
    ns_names = {item["namespace"] for item in res["global_namespaces"]}
    assert {"AppBeat", "AppMain"} <= ns_names


def test_iife_and_nested_outline_plus_html_script_lines(sample_js_repo: Path) -> None:
    out_beat = service.file_outline(file_path=str(sample_js_repo / "source/client/js/10_beat.js"))
    assert out_beat["unwrapped_iife"] is True
    assert out_beat["glsl_shaders"][0]["name"] == "BEAT_VERT"
    assert out_beat["glsl_shaders"][0]["uniforms"] == ["uBeat"]
    fn_names = [f["name"] for f in out_beat["functions"]]
    assert "computeBeat" in fn_names

    out_main = service.file_outline(file_path=str(sample_js_repo / "source/client/js/50_main.js"), max_depth=2)
    main_fns = [f["name"] for f in out_main["functions"]]
    assert "boot" in main_fns
    assert "boot.syncPulse" in main_fns

    out_html = service.file_outline(file_path=str(sample_js_repo / "source/client/admin/admin.html"))
    assert out_html["functions"][0]["name"] == "loadAdminMetrics"
    assert out_html["functions"][0]["lines"] == "L4-L7"


def test_read_symbol_nested_and_shader(sample_js_repo: Path) -> None:
    sym = service.read_symbol(
        file_path=str(sample_js_repo / "source/client/js/50_main.js"),
        symbol="syncPulse",
    )
    assert len(sym["matches"]) == 1
    assert "wsSend" in sym["matches"][0]["code"]

    sh = service.read_symbol(
        file_path=str(sample_js_repo / "source/client/js/10_beat.js"),
        symbol="BEAT_VERT",
    )
    assert sh["matches"][0]["kind"] == "glsl_shader"


def test_find_references_ignores_comments_and_root_bundle(sample_js_repo: Path) -> None:
    refs = service.find_references(symbol="computeBeat", path=str(sample_js_repo))
    files_hit = {h["file"] for h in refs["hits"]}
    assert "index.html" not in files_hit
    assert refs["counts"]["call"] == 1


def test_impact_graph_tracks_esm_and_root_globals(sample_js_repo: Path) -> None:
    imp_beat = service.impact_graph(
        file_path=str(sample_js_repo / "source/client/js/10_beat.js"),
        workspace_path=str(sample_js_repo),
    )
    assert imp_beat["globals_exported"] == ["AppBeat"]
    assert "source/client/js/50_main.js" in imp_beat["depended_on_by_direct"]
    assert imp_beat["requires_client_bundle_rebuild"] is True

    imp_ws = service.impact_graph(
        file_path=str(sample_js_repo / "source/server/ws.mjs"),
        workspace_path=str(sample_js_repo),
    )
    assert "trabalho/test_math.mjs" in imp_ws["depended_on_by_direct"]


def test_protocol_map_cross_references_http_and_ws(sample_js_repo: Path) -> None:
    pmap = service.protocol_map(path=str(sample_js_repo))
    routes = {r["route"]: r for r in pmap["http_api_routes"]}
    assert "/api/status" in routes
    assert len(routes["/api/status"]["server"]) == 1
    assert len(routes["/api/status"]["client"]) == 2  # 50_main.js + admin.html!

    ws_types = {w["type"]: w for w in pmap["ws_message_types"]}
    assert "beat_sync" in ws_types
    assert len(ws_types["beat_sync"]["handlers"]) == 1
    assert len(ws_types["beat_sync"]["senders"]) == 1


def test_node_test_runner_strips_noisy_logs(sample_js_repo: Path) -> None:
    res = service.run_tests(target=str(sample_js_repo / "trabalho/test_math.mjs"))
    assert res["ok"] is True
    assert res["passed"] == 1
    assert res["failed"] == 0
    assert "NOISY_SERVER_LOG" not in str(res)


def test_diagnose_and_ast_rename(sample_js_repo: Path) -> None:
    diag = service.diagnose(path=str(sample_js_repo), select_tools="syntax,biome,globals")
    assert diag["ok"] is True, diag["issues"]

    preview = service.refactor_rename(
        path=str(sample_js_repo),
        old_name="computeBeat",
        new_name="calcBeatIndex",
        dry_run=True,
    )
    assert preview["files_changed_count"] == 2
    assert "index.html" in preview["skipped_generated_bundles"]

    applied = service.refactor_rename(
        path=str(sample_js_repo),
        old_name="computeBeat",
        new_name="calcBeatIndex",
        dry_run=False,
    )
    assert applied["applied"] is True
    beat_src = (sample_js_repo / "source/client/js/10_beat.js").read_text(encoding="utf-8")
    assert "// computeBeat mentioned inside comment" in beat_src
    assert "function calcBeatIndex(" in beat_src


def test_secret_guard_and_self_discovery(sample_js_repo: Path) -> None:
    from fastapi.testclient import TestClient

    from app.api import app
    from app.mcp_server import mcp

    with pytest.raises(PermissionError):
        service.file_outline(file_path=str(sample_js_repo / ".env"))

    assert mcp.instructions is not None
    assert "js_outline" in mcp.instructions

    with TestClient(app) as client:
        resp = client.get("/.well-known/mcp.json")
        assert resp.status_code == 200
        assert resp.json()["name"] == "js-code-intel"
        assert len(resp.json()["tools"]) == 9
        docs = client.get("/ai-docs")
        assert docs.status_code == 200
        assert "js_protocol_map" in docs.text


def test_dashboard_and_zero_content_telemetry(sample_js_repo: Path) -> None:
    from fastapi.testclient import TestClient

    from app.api import app

    with TestClient(app) as client:
        r_out = client.post(
            "/api/v1/outline",
            json={"file_path": str(sample_js_repo / "source/client/js/10_beat.js")},
        )
        assert r_out.status_code == 200

        dash = client.get("/dashboard")
        assert dash.status_code == 200
        assert "Telemetria Operacional MCP" in dash.text
        assert "Zero Conteúdo Armazenado" in dash.text

        stats_resp = client.get("/api/v1/stats?window_hours=24")
        assert stats_resp.status_code == 200
        stats = stats_resp.json()
        assert stats["privacy_policy"] == "zero-content-metadata-only"
        assert stats["kpis"]["total_calls"] == 1
        assert stats["by_tool"][0]["tool"] == "js_outline"
        # Ensure zero source code or symbol names leaked into telemetry
        assert "computeBeat" not in stats_resp.text
        assert "BEAT_VERT" not in stats_resp.text
