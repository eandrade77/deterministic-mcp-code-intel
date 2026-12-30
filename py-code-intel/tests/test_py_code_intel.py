from __future__ import annotations

from pathlib import Path

import pytest

from app import config, service


@pytest.fixture(autouse=True)
def isolated_metrics_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db_file = tmp_path / "test_metrics.sqlite3"
    monkeypatch.setenv("METRICS_DB_PATH", str(db_file))
    return db_file


@pytest.fixture()
def sample_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    repo = tmp_path / "demo_app"
    repo.mkdir()
    monkeypatch.setattr(config, "DEFAULT_WORKSPACE", repo.resolve())
    monkeypatch.setattr(config, "_RAW_ROOTS", str(tmp_path.resolve()))

    (repo / "models.py").write_text(
        '"""Domain models."""\n\n'
        "MAX_ITEMS = 100\n\n"
        "class Order:\n"
        '    """Customer order entity."""\n'
        "    def __init__(self, amount: float, tax: float = 0.1) -> None:\n"
        "        self.amount = amount\n"
        "        self.tax = tax\n\n"
        "    def compute_total(self) -> float:\n"
        '        """Compute taxed total."""\n'
        "        return round(self.amount * (1.0 + self.tax), 2)\n",
        encoding="utf-8",
    )

    (repo / "billing.py").write_text(
        "import os\n"
        "from models import Order\n\n"
        "def process_invoice(raw_amount: float) -> float:\n"
        "    # Mention compute_total in a comment (must not count as AST call)\n"
        "    unused_local = 42\n"
        "    order = Order(raw_amount)\n"
        "    return order.compute_total()\n",
        encoding="utf-8",
    )

    (repo / "test_billing.py").write_text(
        "from billing import process_invoice\n\n"
        "def test_process_invoice_ok() -> None:\n"
        "    assert process_invoice(100.0) == 110.0\n",
        encoding="utf-8",
    )

    (repo / ".env").write_text("SECRET_KEY=super-secret-value-123456\n", encoding="utf-8")
    return repo


def test_workspace_map_and_secret_exclusion(sample_repo: Path) -> None:
    res = service.workspace_map(path=str(sample_repo))
    assert res["python_files"] == 3
    assert res["total_loc"] > 15
    files = {item["file"] for item in res["largest_files"]}
    assert files == {"models.py", "billing.py", "test_billing.py"}


def test_outline_and_read_symbol(sample_repo: Path) -> None:
    outline = service.file_outline(file_path=str(sample_repo / "models.py"))
    assert outline["file"] == "models.py"
    assert len(outline["classes"]) == 1
    cls = outline["classes"][0]
    assert cls["name"] == "Order"
    method_names = [m["name"] for m in cls["methods"]]
    assert "compute_total" in method_names

    sym = service.read_symbol(
        file_path=str(sample_repo / "models.py"),
        symbol="Order.compute_total",
    )
    assert len(sym["matches"]) == 1
    assert "def compute_total" in sym["matches"][0]["code"]

    missing = service.read_symbol(
        file_path=str(sample_repo / "models.py"),
        symbol="Order.compute_totl",
    )
    assert missing["missing"][0]["suggestions"][0] == "Order.compute_total"


def test_find_references_ignores_comments(sample_repo: Path) -> None:
    refs = service.find_references(symbol="compute_total", path=str(sample_repo))
    # 1 def in models.py + 1 call in billing.py (comment in billing.py is ignored!)
    assert refs["counts"]["def"] == 1
    assert refs["counts"]["call"] == 1
    assert refs["total_hits"] == 2


def test_impact_graph(sample_repo: Path) -> None:
    pkg = sample_repo / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "helper.py").write_text("def run_helper() -> int:\n    return 1\n", encoding="utf-8")
    (pkg / "caller.py").write_text("from pkg import helper\n", encoding="utf-8")

    graph = service.impact_graph(
        file_path=str(sample_repo / "models.py"),
        workspace_path=str(sample_repo),
    )
    assert graph["imported_by_direct"] == ["billing.py"]
    assert graph["imported_by_transitive"] == ["test_billing.py"]
    assert graph["used_symbols_by_importers"]["Order"] == ["billing.py"]
    assert graph["blast_radius_files"] == 2

    pkg_graph = service.impact_graph(
        file_path=str(pkg / "helper.py"),
        workspace_path=str(sample_repo),
    )
    assert pkg_graph["imported_by_direct"] == ["pkg/caller.py"]


def test_diagnose_and_autofix(sample_repo: Path) -> None:
    diag = service.diagnose(path=str(sample_repo / "billing.py"), select_tools="ruff")
    codes = {it["code"] for it in diag["issues"]}
    assert "F401" in codes  # unused `import os`
    assert "F841" in codes  # unused `unused_local`

    fixed = service.diagnose(
        path=str(sample_repo / "billing.py"),
        select_tools="ruff",
        autofix=True,
    )
    assert fixed["autofix_applied"] is True
    remaining_codes = {it["code"] for it in fixed["issues"]}
    assert "F401" not in remaining_codes


def test_run_tests_structured_summary(sample_repo: Path) -> None:
    res = service.run_tests(target=str(sample_repo))
    assert res["ok"] is True
    assert res["passed"] == 1
    assert res["failed"] == 0
    assert res["failures"] == []


def test_refactor_rename_dry_run_and_apply(sample_repo: Path) -> None:
    preview = service.refactor_rename(
        path=str(sample_repo),
        old_name="compute_total",
        new_name="calculate_total",
        dry_run=True,
    )
    assert preview["dry_run"] is True
    assert preview["applied"] is False
    assert preview["files_changed_count"] == 2
    assert "compute_total" in (sample_repo / "models.py").read_text(encoding="utf-8")

    applied = service.refactor_rename(
        path=str(sample_repo),
        old_name="compute_total",
        new_name="calculate_total",
        dry_run=False,
    )
    assert applied["applied"] is True
    # Comment mentioning compute_total must remain untouched while AST tokens updated!
    billing_src = (sample_repo / "billing.py").read_text(encoding="utf-8")
    assert "# Mention compute_total in a comment" in billing_src
    assert "order.calculate_total()" in billing_src

    # Verify renamed code still passes pytest
    test_res = service.run_tests(target=str(sample_repo))
    assert test_res["ok"] is True


def test_secret_file_guard_blocks_env(sample_repo: Path) -> None:
    with pytest.raises(PermissionError):
        service.file_outline(file_path=str(sample_repo / ".env"))


def test_self_discovery_endpoints_and_mcp_metadata() -> None:
    from fastapi.testclient import TestClient

    from app.api import app
    from app.mcp_server import mcp

    # 1. FastMCP built-in handshake instructions
    assert mcp.instructions is not None
    assert "py_outline" in mcp.instructions
    assert "WINDOWS <-> LINUX" in mcp.instructions

    # 2. HTTP self-discovery endpoints
    with TestClient(app) as client:
        for route in ("/", "/.well-known/mcp.json"):
            resp = client.get(route)
            assert resp.status_code == 200
            data = resp.json()
            assert data["name"] == "py-code-intel"
            assert data["transports"]["mcp_streamable_http"].endswith("/mcp")
            assert len(data["tools"]) == 8
            assert "mcp_stdio_universal" in data["client_configs"]

        docs_resp = client.get("/ai-docs")
        assert docs_resp.status_code == 200
        assert "text/markdown" in docs_resp.headers["content-type"]
        assert "# py-code-intel — Self-Discovery Guide" in docs_resp.text

        health_resp = client.get("/health")
        assert health_resp.status_code == 200
        assert "discovery" in health_resp.json()


def test_dashboard_and_zero_content_telemetry(sample_repo: Path) -> None:
    from fastapi.testclient import TestClient

    from app.api import app

    with TestClient(app) as client:
        # Execute a real outline request containing distinctive source text
        r_out = client.post("/api/v1/outline", json={"file_path": str(sample_repo / "models.py")})
        assert r_out.status_code == 200

        # Verify `/dashboard` renders HTML UI cleanly
        dash = client.get("/dashboard")
        assert dash.status_code == 200
        assert "Telemetria Operacional MCP" in dash.text
        assert "Zero Conteúdo Armazenado" in dash.text

        # Verify `/api/v1/stats` captures metrics WITHOUT storing any source content or symbol names
        stats_resp = client.get("/api/v1/stats?window_hours=24")
        assert stats_resp.status_code == 200
        stats = stats_resp.json()
        assert stats["privacy_policy"] == "zero-content-metadata-only"
        assert stats["kpis"]["total_calls"] == 1
        assert stats["by_tool"][0]["tool"] == "py_outline"
        assert stats["by_transport"][0]["transport"] == "rest_api"
        raw_stats = stats_resp.text
        assert "compute_total" not in raw_stats
        assert "Customer order entity" not in raw_stats
