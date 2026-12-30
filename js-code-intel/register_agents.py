"""Idempotently register `js-code-intel` MCP server and token-saving JS/Node/WebGL2 rules across all local agents (Antigravity, OpenAI Codex, GitHub Copilot) without reading or printing any secrets."""

from __future__ import annotations

import json
import re
import shutil
import tomllib
from pathlib import Path

HOME = Path.home()

MCP_CMD = "docker"
MCP_ARGS = ["exec", "-i", "js-code-intel", "python", "-m", "app.mcp_server"]

MARKER_START = "<!-- js-code-intel-instructions:start -->"
MARKER_END = "<!-- js-code-intel-instructions:end -->"

RULE_BLOCK = f"""{MARKER_START}
## JavaScript / Node.js / WebGL2 Code Intelligence MCP (`js-code-intel`) — Economia de Tokens Obrigatoria

O servidor MCP local **`js-code-intel`** (container Docker `js-code-intel`, Node 22 + Tree-sitter + Biome, REST `http://127.0.0.1:8789`, traducao configuravel Windows -> Linux) esta ativo para **todos os agentes e projetos JS/MJS/CJS/TS/HTML**.

Para economizar 50-99% de tokens em JavaScript / Node.js / HTML `<script>` / WebGL2:
1. **Nunca leia `.js`/`.mjs`/`.cjs`/`.ts`/`.html` grandes (> 120 linhas) inteiros:** chame `js_outline(file_path)` (desembrulha IIFEs, extrai shaders GLSL, `root.*`, classes e funcoes aninhadas com linhas exatas `Lstart-Lend`) e depois `js_read_symbol(file_path, symbol)`.
2. **Nunca edite bundles HTML gerados diretamente:** quando existir `source/client/build.mjs`, edite os modulos fonte e reconstrua com `js_run_tests(..., run_build_first=True)`.
3. **Rotas HTTP e mensagens WebSocket:** chame `js_protocol_map(path="source", filter_query="...")` para cruzar `/api/*` e tipos de pacotes WS entre servidor e cliente em 1 turno.
4. **Impacto e referencias:** antes de alterar modulos ESM/CJS ou namespaces globais `root.*`, chame `js_find_references` e `js_impact_graph`.
5. **Diagnostico e testes Node 22 sem flood de logs:** use `js_diagnose` (`node --check` + Tree-sitter HTML/JS + `biome` + GLSL/bundle check) e `js_run_tests` (`node --test` com reporter JSON enxuto).
6. **Renomeacao AST:** use `js_refactor_rename(..., dry_run=True)` antes de aplicar (`dry_run=False`).
7. **Auto-recuperacao:** se o container estiver parado, inicie com `powershell -ExecutionPolicy Bypass -File "{Path(__file__).resolve().parent / 'start.ps1'}"` (ou `./start.sh` no Linux/macOS).
{MARKER_END}
"""


def _backup_once(path: Path) -> None:
    bak = path.with_name(path.name + ".bak-jsintel")
    if not bak.exists():
        shutil.copy2(path, bak)


def register_antigravity_mcp() -> str:
    cfg_path = HOME / ".gemini" / "config" / "mcp_config.json"
    if not cfg_path.exists():
        return "antigravity_mcp:skipped(not_found)"
    _backup_once(cfg_path)
    data = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    servers = data.setdefault("mcpServers", {})
    servers["js-code-intel"] = {
        "command": MCP_CMD,
        "args": MCP_ARGS,
    }
    rendered = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    json.loads(rendered)
    cfg_path.write_text(rendered, encoding="utf-8")
    return f"antigravity_mcp:registered(total_servers={len(servers)})"


def register_copilot_mcp() -> str:
    cfg_path = HOME / ".copilot" / "mcp-config.json"
    if not cfg_path.exists():
        return "copilot_mcp:skipped(not_found)"
    _backup_once(cfg_path)
    data = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    servers = data.setdefault("mcpServers", {})
    servers["js-code-intel"] = {
        "type": "local",
        "command": MCP_CMD,
        "args": MCP_ARGS,
        "tools": ["*"],
    }
    rendered = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    json.loads(rendered)
    cfg_path.write_text(rendered, encoding="utf-8")
    return f"copilot_mcp:registered(total_servers={len(servers)})"


def register_codex_mcp() -> str:
    cfg_path = HOME / ".codex" / "config.toml"
    if not cfg_path.exists():
        return "codex_mcp:skipped(not_found)"
    _backup_once(cfg_path)
    raw = cfg_path.read_text(encoding="utf-8")
    block = (
        '[mcp_servers.js-code-intel]\n'
        f'command = "{MCP_CMD}"\n'
        f"args = {json.dumps(MCP_ARGS)}\n"
    )
    pattern = re.compile(
        r"(?ms)^\[mcp_servers\.(?:\"js-code-intel\"|js-code-intel)\]\s*\n(?:(?!^\[).*\n?)*"
    )
    if pattern.search(raw):
        updated = pattern.sub(lambda _m: block, raw)
    else:
        sep = "" if raw.endswith("\n\n") else ("\n" if raw.endswith("\n") else "\n\n")
        updated = raw + sep + block

    parsed = tomllib.loads(updated)
    assert "js-code-intel" in parsed.get("mcp_servers", {})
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
        upsert_rule_file(HOME / ".gemini" / "config" / "AGENTS.md", "antigravity_rules", max_bytes=23800),
        upsert_rule_file(HOME / ".codex" / "AGENTS.md", "codex_rules"),
        upsert_rule_file(HOME / ".copilot" / "copilot-instructions.md", "copilot_rules"),
    ]
    for r in results:
        print(r)


if __name__ == "__main__":
    main()
