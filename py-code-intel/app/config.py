from __future__ import annotations

import os
import re
from pathlib import Path

SERVICE_VERSION = "0.1.0"

# Default workspace inside container (configurable via WORKSPACE_ROOT)
DEFAULT_WORKSPACE = Path(os.environ.get("WORKSPACE_ROOT", "/workspace")).resolve()

# Allowed mount roots inside container (or host fallback during unit tests)
_RAW_ROOTS = os.environ.get(
    "ALLOWED_ROOTS",
    "/workspace:/opt/py-code-intel",
)

# Optional Windows -> Container path prefix translation table (semicolon-separated win=linux pairs)
_RAW_WIN_MAP = os.environ.get("WIN_PATH_MAP", "")

_BASE_EXCLUDED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        ".nox",
        ".venv",
        "venv",
        "env",
        "node_modules",
        "dist",
        "build",
        ".eggs",
    }
)
_EXTRA_EXCLUDED = {
    d.strip() for d in os.environ.get("EXTRA_EXCLUDED_DIRS", "").split(",") if d.strip()
}
EXCLUDED_DIRS: frozenset[str] = _BASE_EXCLUDED_DIRS | _EXTRA_EXCLUDED

# Strict credential/secret file guard (aligned with Infisical security policy)
_FORBIDDEN_FILE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\.env(\..+)?$", re.IGNORECASE),
    re.compile(r".*\.(pem|key|pfx|p12|kdbx|age)$", re.IGNORECASE),
    re.compile(r"^id_(rsa|ed25519|ecdsa)(\.pub)?$", re.IGNORECASE),
    re.compile(r"^mcp_config\.json$", re.IGNORECASE),
    re.compile(r".*(secret|credentials|passwd|shadow).*\.json$", re.IGNORECASE),
)

_SECRET_VALUE_SCRUB = re.compile(
    r"(?i)(api[_-]?key|secret|token|password|passwd|authorization)\s*[:=]\s*['\"]?[A-Za-z0-9_\-\.~+/=]{8,}['\"]?"
)


def get_allowed_roots() -> list[Path]:
    sep = ";" if (os.name == "nt" and ";" in _RAW_ROOTS) else ":"
    roots: list[Path] = []
    for item in _RAW_ROOTS.split(sep):
        cleaned = item.strip()
        if not cleaned:
            continue
        p = Path(cleaned)
        if p.exists():
            roots.append(p.resolve())
    if DEFAULT_WORKSPACE.exists():
        dw = DEFAULT_WORKSPACE.resolve()
        if dw not in roots:
            roots.insert(0, dw)
    return roots


def _parse_win_map() -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for entry in _RAW_WIN_MAP.split(";"):
        entry = entry.strip()
        if "=" not in entry:
            continue
        win_prefix, linux_prefix = entry.split("=", 1)
        win_norm = win_prefix.strip().replace("\\", "/").rstrip("/").lower()
        linux_norm = linux_prefix.strip().rstrip("/")
        if win_norm and linux_norm:
            pairs.append((win_norm, linux_norm))
    # Match longest prefix first
    pairs.sort(key=lambda item: len(item[0]), reverse=True)
    return pairs


WIN_PATH_MAP: list[tuple[str, str]] = _parse_win_map()


def is_forbidden_secret_path(path: Path) -> bool:
    name = path.name
    for pat in _FORBIDDEN_FILE_PATTERNS:
        if pat.match(name):
            return True
    parts_lower = {p.lower() for p in path.parts}
    if ".ssh" in parts_lower or ".infisical" in parts_lower:
        return True
    return False


def scrub_secrets(text: str) -> str:
    if not text:
        return text
    return _SECRET_VALUE_SCRUB.sub(r"\1=[REDACTED]", text)


def resolve_target_path(raw_path: str | None, workspace: str | None = None, must_exist: bool = True) -> Path:
    """Resolve Windows host paths, container paths, or workspace-relative paths safely."""
    base = _resolve_base_workspace(workspace)
    if not raw_path or raw_path.strip() in {".", "./", ".\\"}:
        target = base
    else:
        cleaned = raw_path.strip()
        norm_slashes = cleaned.replace("\\", "/")
        mapped: Path | None = None

        # Translate Windows drive paths when running on Linux container (or matching configured map)
        if os.name != "nt" and re.match(r"^[a-zA-Z]:/", norm_slashes):
            lower_norm = norm_slashes.lower()
            for win_prefix, linux_prefix in WIN_PATH_MAP:
                if lower_norm == win_prefix or lower_norm.startswith(win_prefix + "/"):
                    suffix = norm_slashes[len(win_prefix) :].lstrip("/")
                    mapped = Path(linux_prefix) / suffix if suffix else Path(linux_prefix)
                    break
            if mapped is None:
                raise ValueError(
                    f"Windows path '{raw_path}' is outside mounted container roots. "
                    f"Mounted prefixes: {[w for w, _ in WIN_PATH_MAP]}"
                )

        if mapped is not None:
            target = mapped.resolve()
        else:
            candidate = Path(norm_slashes if os.name != "nt" else cleaned)
            if candidate.is_absolute():
                target = candidate.resolve()
            else:
                target = (base / candidate).resolve()

    allowed = get_allowed_roots()
    if allowed and not any(_is_within(target, root) for root in allowed):
        raise PermissionError(
            f"Path '{target}' is outside allowed roots: {[str(r) for r in allowed]}"
        )

    if is_forbidden_secret_path(target):
        raise PermissionError(
            f"Access to credential/secret file '{target.name}' is blocked by policy."
        )

    if must_exist and not target.exists():
        raise FileNotFoundError(f"Path not found: '{raw_path}' (resolved to '{target}')")

    return target


def _resolve_base_workspace(workspace: str | None) -> Path:
    if not workspace or not workspace.strip():
        return DEFAULT_WORKSPACE.resolve() if DEFAULT_WORKSPACE.exists() else Path.cwd().resolve()

    ws = workspace.strip()
    # Allow short sibling project names like "backend-api" or "worker-service"
    if "/" not in ws and "\\" not in ws and ":" not in ws:
        for root in get_allowed_roots():
            if root.name.lower() == ws.lower():
                return root
            direct_child = root / ws
            if direct_child.is_dir():
                return direct_child.resolve()

    return resolve_target_path(ws, workspace=None, must_exist=True)


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def display_rel_path(path: Path, base: Path) -> str:
    """Compact forward-slash relative path for low-token JSON responses."""
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        for root in get_allowed_roots():
            try:
                return f"{root.name}/{path.resolve().relative_to(root).as_posix()}"
            except ValueError:
                continue
        return path.as_posix()


def iter_python_files(target: Path, max_files: int = 2000) -> list[Path]:
    """Deterministically collect Python files while skipping virtualenvs, caches, and secret files."""
    if target.is_file():
        if target.suffix == ".py" and not is_forbidden_secret_path(target):
            return [target]
        return []

    collected: list[Path] = []
    for root_dir, dirs, files in os.walk(target):
        dirs[:] = sorted(
            d for d in dirs if d not in EXCLUDED_DIRS and not d.startswith(".")
        )
        for fname in sorted(files):
            if not fname.endswith(".py"):
                continue
            fpath = Path(root_dir) / fname
            if is_forbidden_secret_path(fpath):
                continue
            collected.append(fpath)
            if len(collected) >= max_files:
                return collected
    return collected
