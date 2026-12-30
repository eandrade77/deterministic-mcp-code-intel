from __future__ import annotations

from pathlib import Path

import pytest

from app import config, dep_installer, service


@pytest.fixture(autouse=True)
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("METRICS_DB_PATH", str(tmp_path / "metrics.sqlite3"))
    monkeypatch.setenv("PY_INTEL_DISABLE_RUNTIME_VENV", "1")


def test_eventlet_ast_detects_evt001_evt002_and_suppresses_false_e402(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = tmp_path / "ev_repo"
    repo.mkdir()
    monkeypatch.setattr(config, "DEFAULT_WORKSPACE", repo.resolve())
    monkeypatch.setattr(config, "_RAW_ROOTS", str(tmp_path.resolve()))

    # 1. Valid placement: imports below eventlet.monkey_patch() MUST NOT emit Ruff E402
    good = repo / "app_good.py"
    good.write_text(
        "import eventlet\n\n"
        "eventlet.monkey_patch()\n\n"
        "import flask\n\n"
        "def ping() -> str:\n"
        "    return flask.__name__\n",
        encoding="utf-8",
    )
    outline = service.file_outline(file_path=str(good))
    assert outline["eventlet_monkey_patch_line"] == 3

    diag_good = service.diagnose(path=str(good), select_tools="ruff")
    codes_good = {it["code"] for it in diag_good["issues"]}
    assert "E402" not in codes_good
    assert "EVT001" not in codes_good
    assert "EVT002" not in codes_good

    # 2. Bad placement: flask imported BEFORE monkey_patch() triggers EVT001
    bad_order = repo / "app_bad_order.py"
    bad_order.write_text(
        "import flask\n"
        "import eventlet\n"
        "eventlet.monkey_patch()\n\n"
        "def name() -> str:\n"
        "    return flask.__name__\n",
        encoding="utf-8",
    )
    diag_bad = service.diagnose(path=str(bad_order), select_tools="ruff")
    codes_bad = {it["code"] for it in diag_bad["issues"]}
    assert "EVT001" in codes_bad

    # 3. Nested monkey_patch() inside function triggers EVT002
    nested = repo / "app_nested.py"
    nested.write_text(
        "import eventlet\n\n"
        "def boot() -> None:\n"
        "    eventlet.monkey_patch()\n",
        encoding="utf-8",
    )
    diag_nested = service.diagnose(path=str(nested), select_tools="ruff")
    codes_nested = {it["code"] for it in diag_nested["issues"]}
    assert "EVT002" in codes_nested


def test_uv_dep_installer_supply_chain_guardrails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = tmp_path / "heal_repo"
    repo.mkdir()
    monkeypatch.setattr(config, "DEFAULT_WORKSPACE", repo.resolve())
    monkeypatch.setattr(config, "_RAW_ROOTS", str(tmp_path.resolve()))
    monkeypatch.setenv("DYNAMIC_RUNTIME_VENV", str(tmp_path / "rt-venv"))

    (repo / "local_helper.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "requirements.txt").write_text("qrcode[pil]>=8.0\n", encoding="utf-8")

    # 1. Local module & heavy GPU framework must be skipped; manifest package takes precedence
    calls: list[tuple[list[str], bool]] = []

    def fake_uv_install(specs: list[str], py_exec: str, wheel_only: bool, timeout_sec: int = 45):
        calls.append((list(specs), wheel_only))
        return True, "ok"

    monkeypatch.setattr(dep_installer, "_run_uv_install", fake_uv_install)

    res = dep_installer.resolve_and_install_missing(
        missing_modules=["local_helper", "torch", "qrcode", "nonexistent_wheel_pkg"],
        start_dir=repo,
        py_exec="python",
        already_attempted=set(),
    )

    reasons = {it["module"]: it["reason"] for it in res["skipped"]}
    assert reasons["local_helper"] == "local_workspace_module"
    assert reasons["torch"] == "blocked_heavy_gpu_package"
    assert "qrcode[pil]>=8.0" in res["installed"]
    assert "nonexistent_wheel_pkg" in res["installed"]
    # Manifest spec installed as trusted; non-manifest fallback enforced --only-binary :all:
    assert (["qrcode[pil]>=8.0"], False) in calls
    assert (["nonexistent_wheel_pkg"], True) in calls


def test_run_tests_sets_eventlet_no_greendns_and_retries_self_heal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = tmp_path / "retry_repo"
    repo.mkdir()
    monkeypatch.setattr(config, "DEFAULT_WORKSPACE", repo.resolve())
    monkeypatch.setattr(config, "_RAW_ROOTS", str(tmp_path.resolve()))

    (repo / "test_env_flag.py").write_text(
        "import os\n\n"
        "def test_greendns_disabled() -> None:\n"
        "    assert os.environ.get('EVENTLET_NO_GREENDNS') == 'yes'\n",
        encoding="utf-8",
    )

    res = service.run_tests(target=str(repo))
    assert res["ok"] is True
    assert res["passed"] == 1

    # Verify secret scrubbing & forbidden path checks
    assert config.is_forbidden_secret_path(Path("/workspace/.env.production")) is True
    assert config.is_forbidden_secret_path(Path("/workspace/id_ed25519")) is True
    scrubbed = config.scrub_secrets("token=super_secret_token_1234567890")
    assert "super_secret_token_1234567890" not in scrubbed
    assert "[REDACTED]" in scrubbed
