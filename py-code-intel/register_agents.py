"""Idempotently register `py-code-intel` MCP server and token-saving Python rules across all local agents (Antigravity, OpenAI Codex, GitHub Copilot) without reading/printing any secret values."""

from __future__ import annotations

import json
import re
import shutil
import tomllib
from pathlib import Path

HOME = Path.home()

MCP_CMD = "docker"
MCP_ARGS = ["exec", "-i", "py-code-intel", "python", "-m", "app.mcp_server"]

MARKER_START = "<!-- py-code-intel-instructions:start -->"
MARKER_END = "<!-- py-code-intel-instructions:end -->"

RULE_BLOCK = f"""{MARKER_START}
## Python Code Intelligence MCP (`py-code-intel`) — Economia de Tokens Obrigatoria

O servidor MCP local **`py-code-intel`** (container Docker `py-code-intel`, CPU-only, fallback REST `http://127.0.0.1:8788`, com `uv` self-healing sandbox e traducao configuravel de caminhos Windows -> Linux) esta disponivel para **todos os agentes e repositorios Python**.

Para economizar 40-95% de tokens e evitar erros de escaping do PowerShell em tarefas Python (`.py`):
1. **Nunca leia arquivos `.py` grandes (> 120 linhas) inteiros de primeira:** chame `py_outline(file_path)` para obter classes, assinaturas tipadas, decorators, complexidade e faixas `Lstart-Lend`, e depois `py_read_symbol(file_path, symbol)` apenas nas funcoes/metodos necessarios.
2. **Exploracao inicial de repositorio/pasta Python:** chame `py_workspace_map(path)` em 1 turno em vez de multiplas listagens e leituras brutas.
3. **Analise de impacto e chamadas:** antes de alterar assinaturas ou modulos compartilhados, use `py_find_references(symbol, path)` e `py_impact_graph(file_path, workspace_path)` (AST real, sem falsos positivos em comentarios/strings).
4. **Qualidade estatica e autofix em 1 turno:** use `py_diagnose(path, autofix=True)` (`syntax` + `ruff` + `basedpyright` + `vulture` + `bandit`) em vez de rodar linters verbosos separados no terminal.
5. **Execucao de testes (`pytest`):** prefira `py_run_tests(target, k_filter)` (ambiente Linux Python 3.12 pre-aquecido com Flask, SQLAlchemy, `psycopg2-binary`, `tzdata`, NumPy e SciPy; use terminal Windows apenas quando o teste exigir GPU/WebGL2/Playwright no host).
6. **Renomeacao multi-arquivo:** use `py_refactor_rename(path, old_name, new_name, dry_run=True)` e depois `dry_run=False` em vez de editar arquivo por arquivo.
7. **Auto-recuperacao:** se o container estiver parado, inicie com `powershell -ExecutionPolicy Bypass -File "{Path(__file__).resolve().parent / 'start.ps1'}"` (ou `./start.sh` no Linux/macOS).
{MARKER_END}
"""


def _backup_once(path: Path) -> None:
    bak = path.with_name(path.name + ".bak-pyintel")
    if not bak.exists():
        shutil.copy2(path, bak)


def register_antigravity_mcp() -> str:
    cfg_path = HOME / ".gemini" / "config" / "mcp_config.json"
    if not cfg_path.exists():
        return "antigravity_mcp:skipped(not_found)"
    _backup_once(cfg_path)
    data = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    servers = data.setdefault("mcpServers", {})
    servers["py-code-intel"] = {
        "command": MCP_CMD,
        "args": MCP_ARGS,
    }
    rendered = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    json.loads(rendered)  # Verify valid JSON
    cfg_path.write_text(rendered, encoding="utf-8")
    return f"antigravity_mcp:registered(total_servers={len(servers)})"


def register_copilot_mcp() -> str:
    cfg_path = HOME / ".copilot" / "mcp-config.json"
    if not cfg_path.exists():
        return "copilot_mcp:skipped(not_found)"
    _backup_once(cfg_path)
    data = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    servers = data.setdefault("mcpServers", {})
    servers["py-code-intel"] = {
        "type": "local",
        "command": MCP_CMD,
        "args": MCP_ARGS,
        "tools": ["*"],
    }
    rendered = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    json.loads(rendered)  # Verify valid JSON
    cfg_path.write_text(rendered, encoding="utf-8")
    return f"copilot_mcp:registered(total_servers={len(servers)})"


def register_codex_mcp() -> str:
    cfg_path = HOME / ".codex" / "config.toml"
    if not cfg_path.exists():
        return "codex_mcp:skipped(not_found)"
    _backup_once(cfg_path)
    raw = cfg_path.read_text(encoding="utf-8")
    block = (
        '[mcp_servers.py-code-intel]\n'
        f'command = "{MCP_CMD}"\n'
        f"args = {json.dumps(MCP_ARGS)}\n"
    )
    pattern = re.compile(
        r"(?ms)^\[mcp_servers\.(?:\"py-code-intel\"|py-code-intel)\]\s*\n(?:(?!^\[).*\n?)*"
    )
    if pattern.search(raw):
        updated = pattern.sub(lambda _m: block, raw)
    else:
        sep = "" if raw.endswith("\n\n") else ("\n" if raw.endswith("\n") else "\n\n")
        updated = raw + sep + block

    parsed = tomllib.loads(updated)  # Verify 100% valid TOML before saving!
    assert "py-code-intel" in parsed.get("mcp_servers", {})
    cfg_path.write_text(updated, encoding="utf-8")
    return f"codex_mcp:registered(total_servers={len(parsed.get('mcp_servers', {}))})"


def upsert_rule_file(path: Path, label: str, max_bytes: int | None = None) -> str:
    if not path.exists():
        return f"{label}:skipped(not_found)"
    _backup_once(path)
    content = path.read_text(encoding="utf-8")
    pattern = re.compile(
        re.escape(MARKER_START) + r".*?" + re.escape(MARKER_END) + r"\n?",
        re.DOTALL,
    )
    if pattern.search(content):
        updated = pattern.sub(lambda _m: RULE_BLOCK, content)
    else:
        sep = "" if content.endswith("\n\n") else ("\n" if content.endswith("\n") else "\n\n")
        updated = content + sep + RULE_BLOCK

    byte_len = len(updated.encode("utf-8"))
    if max_bytes is not None and byte_len > max_bytes:
        raise ValueError(f"{label} size {byte_len} exceeds cap {max_bytes} bytes!")
    path.write_text(updated, encoding="utf-8")
    return f"{label}:updated(bytes={byte_len})"


def main() -> None:
    results = [
        register_antigravity_mcp(),
        register_codex_mcp(),
        register_copilot_mcp(),
        upsert_rule_file(HOME / ".gemini" / "config" / "AGENTS.md", "antigravity_rules", max_bytes=23500),
        upsert_rule_file(HOME / ".codex" / "AGENTS.md", "codex_rules"),
        upsert_rule_file(HOME / ".copilot" / "copilot-instructions.md", "copilot_rules"),
    ]
    for r in results:
        print(r)


if __name__ == "__main__":
    main()
