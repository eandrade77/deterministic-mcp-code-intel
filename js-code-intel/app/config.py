from __future__ import annotations

import os
import re
from pathlib import Path

SERVICE_VERSION = "0.1.0"
HOST_PORT = 8789

DEFAULT_WORKSPACE = Path(os.environ.get("WORKSPACE_ROOT", "/workspace")).resolve()

_RAW_ROOTS = os.environ.get(
    "ALLOWED_ROOTS",
    "/workspace:/opt/js-code-intel",
)

_RAW_WIN_MAP = os.environ.get("WIN_PATH_MAP", "")

JS_EXTENSIONS: frozenset[str] = frozenset({".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx"})
HTML_EXTENSIONS: frozenset[str] = frozenset({".html", ".htm"})
SUPPORTED_EXTENSIONS: frozenset[str] = JS_EXTENSIONS | HTML_EXTENSIONS

_BASE_EXCLUDED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "bower_components",
        "dist",
        "build",
        "out",
        "coverage",
        ".next",
        ".nuxt",
        ".svelte-kit",
        ".turbo",
        ".cache",
        "__pycache__",
        ".venv",
        "venv",
    }
)
_EXTRA_EXCLUDED = {
    d.strip() for d in os.environ.get("EXTRA_EXCLUDED_DIRS", "").split(",") if d.strip()
}
EXCLUDED_DIRS: frozenset[str] = _BASE_EXCLUDED_DIRS | _EXTRA_EXCLUDED

_FORBIDDEN_FILE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\.env(\..+)?$", re.IGNORECASE),
    re.compile(r".*\.(pem|key|pfx|p12|kdbx|age|crt)$", re.IGNORECASE),
    re.compile(r"^id_(rsa|ed25519|ecdsa)(\.pub)?$", re.IGNORECASE),
    re.compile(r"^mcp[-_]config\.json$", re.IGNORECASE),
    re.compile(r".*(secret|credentials|passwd|shadow|auth).*\.json$", re.IGNORECASE),
)

_SECRET_VALUE_SCRUB = re.compile(
    r"(?i)(api[_-]?key|secret|token|password|passwd|authorization|access[_-]?key)\s*[:=]\s*['\"`]?[A-Za-z0-9_\-\.~+/=]{8,}['\"`]?"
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


def is_minified_or_generated_bundle(fpath: Path, repo_root: Path | None = None) -> bool:
    """Detect minified files and generated root HTML bundles (`index.html`, `admin.html`) built by a client bundler."""
    lower_name = fpath.name.lower()
    if lower_name.endswith((".min.js", ".min.mjs", ".bundle.js")):
        return True

    # Detect generated root HTML build artifacts when `source/client/build.mjs` exists
    parent = fpath.parent
    if lower_name in {"index.html", "admin.html"} and (parent / "source" / "client" / "build.mjs").exists():
        return True
    if repo_root is not None and fpath.parent.resolve() == repo_root.resolve():
        if lower_name in {"index.html", "admin.html"} and (repo_root / "source" / "client" / "build.mjs").exists():
            return True
    return False


def resolve_target_path(raw_path: str | None, workspace: str | None = None, must_exist: bool = True) -> Path:
    """Resolve Windows host paths, container paths, or workspace-relative paths safely."""
    base = _resolve_base_workspace(workspace)
    if not raw_path or raw_path.strip() in {".", "./", ".\\"}:
        target = base
    else:
        cleaned = raw_path.strip()
        norm_slashes = cleaned.replace("\\", "/")
        mapped: Path | None = None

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
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        for root in get_allowed_roots():
            try:
                return f"{root.name}/{path.resolve().relative_to(root).as_posix()}"
            except ValueError:
                continue
        return path.as_posix()


def iter_js_files(
    target: Path,
    include_html: bool = True,
    max_files: int = 2000,
) -> tuple[list[Path], list[str]]:
    """Collect JS/MJS/CJS/TS (and inline-script HTML) source files while skipping generated bundles."""
    if target.is_file():
        if is_forbidden_secret_path(target):
            return [], []
        return [target], []

    allowed_exts = SUPPORTED_EXTENSIONS if include_html else JS_EXTENSIONS
    collected: list[Path] = []
    skipped_bundles: list[str] = []

    for root_dir, dirs, files in os.walk(target):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS and not d.startswith("."))
        for fname in sorted(files):
            fpath = Path(root_dir) / fname
            ext = fpath.suffix.lower()
            if ext not in allowed_exts:
                continue
            if is_forbidden_secret_path(fpath):
                continue
            if is_minified_or_generated_bundle(fpath, repo_root=target):
                skipped_bundles.append(display_rel_path(fpath, target))
                continue
            collected.append(fpath)
            if len(collected) >= max_files:
                return collected, skipped_bundles
    return collected, skipped_bundles
