"""Safe, persistent `uv`-powered auto-installer for missing third-party pytest dependencies.

Architecture:
1. Maintains a lightweight `--system-site-packages` virtualenv on the persistent Docker volume
   (`/data/runtime-venv`), inheriting 100% of pre-baked image packages while persisting only delta installs.
2. Never blind-installs local workspace modules, stdlib modules, or multi-GB GPU frameworks.
3. Resolves missing imports Manifest-First (`requirements*.txt` / `pyproject.toml` in the tested repo,
   batch-installing any other missing specs from that manifest in 1 pass to avoid cascading retries),
   then falls back to a curated `IMPORT_TO_PYPI` map or `--only-binary :all:` wheel-only PyPI lookup.
"""

from __future__ import annotations

import contextlib
import importlib.metadata
import os
import re
import shutil
import subprocess
import sys
import tomllib
import venv
from pathlib import Path
from typing import Any

from app.config import get_allowed_roots, scrub_secrets

_STDLIB_MODULES: frozenset[str] = getattr(sys, "stdlib_module_names", frozenset())

# Heavy GPU/ML frameworks excluded to protect the container's 768 MB RAM ceiling
_HEAVY_DENYLIST: frozenset[str] = frozenset(
    {
        "torch",
        "torchvision",
        "torchaudio",
        "tensorflow",
        "tensorflow-gpu",
        "jax",
        "jaxlib",
        "cupy",
        "triton",
        "vllm",
    }
)

# Curated mapping where Python's `import <name>` differs from (or prefers extras in) the PyPI package name
IMPORT_TO_PYPI: dict[str, str] = {
    "firebirdsql": "firebirdsql",
    "qrcode": "qrcode[pil]",
    "fitz": "PyMuPDF",
    "pymupdf": "PyMuPDF",
    "pil": "Pillow",
    "yaml": "PyYAML",
    "jwt": "PyJWT",
    "jose": "python-jose[cryptography]",
    "dotenv": "python-dotenv",
    "bs4": "beautifulsoup4",
    "cv2": "opencv-python-headless",
    "sklearn": "scikit-learn",
    "dateutil": "python-dateutil",
    "serial": "pyserial",
    "usb": "pyusb",
    "crypto": "pycryptodome",
    "openssl": "pyOpenSSL",
    "mysqldb": "mysqlclient",
    "pymysql": "PyMySQL",
    "pgvector": "pgvector",
    "openpyxl": "openpyxl",
    "xlsxwriter": "XlsxWriter",
    "reportlab": "reportlab",
    "xhtml2pdf": "xhtml2pdf",
    "lupa": "lupa",
    "mercadopago": "mercadopago",
    "stripe": "stripe",
    "boto3": "boto3",
    "botocore": "botocore",
    "redis": "redis",
    "celery": "celery",
    "kombu": "kombu",
    "pika": "pika",
    "aiohttp": "aiohttp",
    "websockets": "websockets",
    "orjson": "orjson",
    "ujson": "ujson",
    "msgpack": "msgpack",
    "tenacity": "tenacity",
    "structlog": "structlog",
    "loguru": "loguru",
    "rich": "rich",
    "typer": "typer",
    "click": "click",
    "flask": "Flask",
    "flask_login": "Flask-Login",
    "flask_sqlalchemy": "Flask-SQLAlchemy",
    "flask_socketio": "Flask-SocketIO",
    "flask_wtf": "Flask-WTF",
    "flask_cors": "Flask-CORS",
    "flask_migrate": "Flask-Migrate",
    "flask_jwt_extended": "Flask-JWT-Extended",
    "flask_mail": "Flask-Mail",
    "flask_limiter": "Flask-Limiter",
    "flask_caching": "Flask-Caching",
    "wtforms": "WTForms",
    "marshmallow": "marshmallow",
    "alembic": "alembic",
    "sqlalchemy": "SQLAlchemy",
    "psycopg2": "psycopg2-binary",
    "psycopg": "psycopg[binary]",
    "asyncpg": "asyncpg",
    "aiosqlite": "aiosqlite",
    "pymongo": "pymongo",
    "motor": "motor",
    "pydantic_settings": "pydantic-settings",
    "multipart": "python-multipart",
    "python_multipart": "python-multipart",
    "bcrypt": "bcrypt",
    "passlib": "passlib[bcrypt]",
    "argon2": "argon2-cffi",
    "itsdangerous": "itsdangerous",
    "werkzeug": "Werkzeug",
    "jinja2": "Jinja2",
    "markupsafe": "MarkupSafe",
    "bleach": "bleach",
    "markdown": "Markdown",
    "lxml": "lxml",
    "defusedxml": "defusedxml",
    "xmltodict": "xmltodict",
    "pandas": "pandas",
    "polars": "polars",
    "tabulate": "tabulate",
    "faker": "Faker",
    "factory": "factory-boy",
    "freezegun": "freezegun",
    "responses": "responses",
    "respx": "respx",
    "pytest_asyncio": "pytest-asyncio",
    "pytest_mock": "pytest-mock",
    "pytest_cov": "pytest-cov",
    "agno": "agno",
    "openai": "openai",
    "anthropic": "anthropic",
}

_MISSING_MOD_RE = re.compile(
    r"(?:ModuleNotFoundError|ImportError):\s+No module named ['\"]([A-Za-z_][A-Za-z0-9_]*)(?:\.[A-Za-z0-9_\.]+)?['\"]"
)
_REQ_NAME_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)")
_VALID_PKG_IDENT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._-]{0,60}$")


def _norm_pkg(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip()).lower()


def get_runtime_venv_dir() -> Path:
    raw = os.environ.get("DYNAMIC_RUNTIME_VENV", "/data/runtime-venv")
    p = Path(raw)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        test_probe = p.parent / ".write_probe"
        test_probe.touch(exist_ok=True)
        test_probe.unlink(missing_ok=True)
        return p
    except OSError:
        fallback = Path("/tmp/py_code_intel_runtime_venv")
        fallback.parent.mkdir(parents=True, exist_ok=True)
        return fallback


def ensure_runtime_python() -> str:
    """Ensure the persistent `--system-site-packages` runtime venv exists and return its Python binary path."""
    if os.environ.get("PY_INTEL_DISABLE_RUNTIME_VENV") == "1":
        return sys.executable

    venv_dir = get_runtime_venv_dir()
    py_bin = venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not py_bin.exists():
        builder = venv.EnvBuilder(
            system_site_packages=True,
            clear=False,
            symlinks=(os.name != "nt"),
            with_pip=False,
        )
        builder.create(str(venv_dir))
    return str(py_bin) if py_bin.exists() else sys.executable


def get_runtime_site_packages(venv_dir: Path | None = None) -> list[Path]:
    vdir = venv_dir or get_runtime_venv_dir()
    if not vdir.exists():
        return []
    candidates = list(vdir.glob("lib/python*/site-packages")) + [vdir / "Lib" / "site-packages"]
    return [c for c in candidates if c.is_dir()]


def extract_missing_modules(raw_text: str, failures: list[dict[str, Any]] | None = None) -> list[str]:
    """Extract distinct root module names from `ModuleNotFoundError: No module named '...'`."""
    chunks = [raw_text or ""]
    for item in failures or []:
        chunks.append(str(item.get("message") or ""))
        chunks.append(str(item.get("traceback") or ""))
    combined = "\n".join(chunks)

    found: list[str] = []
    for match in _MISSING_MOD_RE.finditer(combined):
        mod = match.group(1).strip()
        if mod and mod not in found:
            found.append(mod)
    return found


def _iter_project_ancestors(start_dir: Path) -> list[Path]:
    """Walk upward from `start_dir` stopping above broad mount roots."""
    allowed = {r.resolve() for r in get_allowed_roots()}
    broad_names = {"workspace", "workspaces", "projects", "repos", "mnt", "tmp"}
    cur = start_dir.resolve()
    chain: list[Path] = []
    for _ in range(6):
        if cur.name in broad_names and cur in allowed:
            break
        chain.append(cur)
        if (cur / ".git").exists() or (cur / "pyproject.toml").exists():
            break
        if cur.parent == cur:
            break
        if allowed and not any(cur.parent == r or _is_subpath(cur.parent, r) for r in allowed):
            break
        cur = cur.parent
    return chain


def _is_subpath(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def is_local_workspace_module(mod_name: str, start_dir: Path) -> bool:
    """Return True if `mod_name` corresponds to a local `.py` file or package directory in the repo."""
    for anc in _iter_project_ancestors(start_dir):
        if anc.name == mod_name:
            return True
        for base in (anc, anc / "src", anc / "app", anc / "backend"):
            if not base.is_dir():
                continue
            if (base / f"{mod_name}.py").exists():
                return True
            if (base / mod_name / "__init__.py").exists():
                return True
            if (base / mod_name).is_dir() and any((base / mod_name).glob("*.py")):
                return True
    return False


def _parse_project_manifests(start_dir: Path) -> dict[str, str]:
    """Return `{normalized_dist_name: exact_requirement_spec}` from the repo's `requirements*.txt` / `pyproject.toml`."""
    specs: dict[str, str] = {}
    for anc in _iter_project_ancestors(start_dir):
        for req_name in ("requirements.txt", "requirements-dev.txt", "requirements-test.txt"):
            req_file = anc / req_name
            if req_file.is_file():
                for raw_line in req_file.read_text(encoding="utf-8", errors="replace").splitlines():
                    line = raw_line.split("#", 1)[0].strip()
                    if not line or line.startswith(("-", "git+", "http://", "https://", ".")):
                        continue
                    m = _REQ_NAME_RE.match(line)
                    if m:
                        norm = _norm_pkg(m.group(1))
                        specs.setdefault(norm, line)

        pyproj = anc / "pyproject.toml"
        if pyproj.is_file():
            try:
                data = tomllib.loads(pyproj.read_text(encoding="utf-8", errors="replace"))
                deps = list(data.get("project", {}).get("dependencies", []) or [])
                opt = data.get("project", {}).get("optional-dependencies", {}) or {}
                for grp in opt.values():
                    if isinstance(grp, list):
                        deps.extend(grp)
                for dep in deps:
                    dep_s = str(dep).strip()
                    m = _REQ_NAME_RE.match(dep_s)
                    if m:
                        specs.setdefault(_norm_pkg(m.group(1)), dep_s)
            except Exception:
                pass
    return specs


def _installed_distributions(extra_paths: list[Path]) -> set[str]:
    search_paths = list(sys.path) + [str(p) for p in extra_paths]
    installed: set[str] = set()
    for dist in importlib.metadata.distributions(path=search_paths):
        name = dist.metadata.get("Name")
        if name:
            installed.add(_norm_pkg(name))
    return installed


@contextlib.contextmanager
def _install_file_lock(lock_path: Path):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fh = lock_path.open("a+", encoding="utf-8")
    try:
        if os.name != "nt":
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        if os.name != "nt":
            import fcntl

            with contextlib.suppress(OSError):
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        fh.close()


def _run_uv_install(specs: list[str], py_exec: str, wheel_only: bool, timeout_sec: int = 45) -> tuple[bool, str]:
    """Install `specs` into `py_exec` using `uv pip install` (falling back to `pip` only if `uv` binary absent)."""
    uv_bin = shutil.which("uv")
    if uv_bin:
        cmd = [uv_bin, "pip", "install", "--python", py_exec, "--no-cache", "--quiet"]
        if wheel_only:
            cmd.extend(["--only-binary", ":all:"])
        cmd.extend(specs)
    else:
        cmd = [py_exec, "-m", "pip", "install", "--no-cache-dir", "--quiet"]
        if wheel_only:
            cmd.extend(["--only-binary", ":all:"])
        cmd.extend(specs)

    env = {
        k: v
        for k, v in os.environ.items()
        if k in {"PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "TEMP", "TMP", "LANG", "LC_ALL", "UV_INDEX_URL", "PIP_INDEX_URL"}
    }
    try:
        proc = subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        out = scrub_secrets(((proc.stdout or "") + "\n" + (proc.stderr or "")).strip())
        return proc.returncode == 0, out[-400:]
    except subprocess.TimeoutExpired:
        return False, f"Dependency installation timed out after {timeout_sec}s"


def resolve_and_install_missing(
    missing_modules: list[str],
    start_dir: Path,
    py_exec: str,
    already_attempted: set[str],
) -> dict[str, Any]:
    """Resolve missing module names safely and install them persistently via `uv`."""
    manifest_specs = _parse_project_manifests(start_dir)
    installed_dists = _installed_distributions(get_runtime_site_packages())

    trusted_to_install: list[str] = []
    wheel_only_to_install: list[str] = []
    skipped: list[dict[str, str]] = []

    for mod in missing_modules:
        if not mod or mod.startswith("_") or mod in _STDLIB_MODULES:
            continue
        if mod in already_attempted:
            continue
        already_attempted.add(mod)

        if is_local_workspace_module(mod, start_dir):
            skipped.append({"module": mod, "reason": "local_workspace_module"})
            continue

        mapped = IMPORT_TO_PYPI.get(mod) or IMPORT_TO_PYPI.get(mod.lower())
        candidate_base = mapped.split("[", 1)[0] if mapped else mod
        norm_cand = _norm_pkg(candidate_base)
        norm_raw = _norm_pkg(mod)

        if norm_cand in _HEAVY_DENYLIST or norm_raw in _HEAVY_DENYLIST:
            skipped.append({"module": mod, "reason": "blocked_heavy_gpu_package"})
            continue

        # Priority 1: Exact specification from the tested project's own requirements.txt / pyproject.toml
        spec_from_manifest = manifest_specs.get(norm_cand) or manifest_specs.get(norm_raw)
        if spec_from_manifest:
            if spec_from_manifest not in trusted_to_install:
                trusted_to_install.append(spec_from_manifest)
            continue

        # Priority 2: Curated IMPORT_TO_PYPI alias map
        if mapped:
            if mapped not in trusted_to_install:
                trusted_to_install.append(mapped)
            continue

        # Priority 3: Safe PEP 508 identifier fallback (strictly wheel-only `--only-binary :all:` to block setup.py code exec)
        if _VALID_PKG_IDENT_RE.match(mod):
            if mod not in wheel_only_to_install:
                wheel_only_to_install.append(mod)
        else:
            skipped.append({"module": mod, "reason": "invalid_package_identifier"})

    # Batch cascade prevention: if we matched or have a local manifest, include other missing manifest packages in 1 pass
    if (trusted_to_install or wheel_only_to_install) and manifest_specs:
        for norm_dist, spec in list(manifest_specs.items())[:40]:
            if norm_dist in installed_dists or norm_dist in _HEAVY_DENYLIST:
                continue
            if spec not in trusted_to_install:
                trusted_to_install.append(spec)
                already_attempted.add(norm_dist)

    installed: list[str] = []
    errors: list[str] = []

    if not trusted_to_install and not wheel_only_to_install:
        return {"installed": installed, "skipped": skipped, "errors": errors}

    lock_file = get_runtime_venv_dir().parent / ".uv_autoinstall.lock"
    with _install_file_lock(lock_file):
        if trusted_to_install:
            ok, log_tail = _run_uv_install(trusted_to_install, py_exec=py_exec, wheel_only=False)
            if ok:
                installed.extend(trusted_to_install)
            else:
                # Fallback: try installing trusted items one-by-one so one broken optional spec doesn't block firebirdsql/qrcode
                for single_spec in trusted_to_install:
                    s_ok, s_err = _run_uv_install([single_spec], py_exec=py_exec, wheel_only=False, timeout_sec=30)
                    if s_ok:
                        installed.append(single_spec)
                    else:
                        errors.append(f"{single_spec}: {s_err[:160]}")

        if wheel_only_to_install:
            for w_spec in wheel_only_to_install:
                w_ok, w_err = _run_uv_install([w_spec], py_exec=py_exec, wheel_only=True, timeout_sec=30)
                if w_ok:
                    installed.append(w_spec)
                else:
                    errors.append(f"{w_spec}: {w_err[:160]}")

    return {"installed": installed, "skipped": skipped, "errors": errors}
