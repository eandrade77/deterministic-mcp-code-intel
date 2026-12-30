# Python Code Intel (`py-code-intel` — Docker + FastAPI + FastMCP)

Servidor MCP local determinístico (CPU-only, teto de `768 MB` de RAM, zero GPU) projetado para **reduzir em 40% a 98% o consumo de tokens** em tarefas de análise, navegação, diagnóstico estático, testes com sandbox `uv` *self-healing* e refatoração Python em múltiplos repositórios.

## Como subir e registrar no Antigravity

```powershell
# 1. Subir (build + healthcheck em http://127.0.0.1:8788/health)
powershell -ExecutionPolicy Bypass -File .\py-code-intel\start.ps1

# 2. Subir + registrar automaticamente em Antigravity / Codex / Copilot
powershell -ExecutionPolicy Bypass -File .\py-code-intel\start.ps1 -RegisterMcp
```
*(No Linux/macOS: `chmod +x ./py-code-intel/start.sh && ./py-code-intel/start.sh --register-mcp`.)*

### Snippet manual para `~/.gemini/config/mcp_config.json`

```json
"py-code-intel": {
  "command": "docker",
  "args": ["exec", "-i", "py-code-intel", "python", "-m", "app.mcp_server"]
}
```
*(Alternativa Streamable HTTP: `"url": "http://127.0.0.1:8788/mcp"`)*

---

## Autodescoberta Universal (Para Qualquer Ferramenta de IA)

Qualquer IDE, CLI ou agente autônomo que descubra o container `py-code-intel` no Docker local pode aprender a conectar-se e usar todas as tools sem configuração externa por **5 canais embutidos**:

1. **Labels OCI & MCP no Docker (`docker inspect py-code-intel`):**
   * `io.modelcontextprotocol.server.stdio` → `docker exec -i py-code-intel python -m app.mcp_server`
   * `io.modelcontextprotocol.server.http` → `http://127.0.0.1:8788/mcp`
   * `io.modelcontextprotocol.server.manifest` → `http://127.0.0.1:8788/.well-known/mcp.json`
   * `io.modelcontextprotocol.server.docs` → `http://127.0.0.1:8788/ai-docs`
2. **Handshake Nativo do Protocolo MCP (`InitializeResult.instructions`):**
   * Qualquer cliente MCP compatível recebe automaticamente o manual completo de economia de tokens e tradução de caminhos Windows/Linux no momento do `initialize`.
3. **MCP Resources & Prompt (`resources/list` e `prompts/list`):**
   * `py-code-intel://docs/guide` (guia Markdown completo)
   * `py-code-intel://docs/client-configs` (snippets prontos para Claude Desktop, Cursor, Windsurf, Cline, Copilot, Codex, Antigravity e REST)
   * `py-code-intel://status/manifest` (manifesto JSON dinâmico com volumes montados e versões)
   * Prompt `python_token_saving_workflow`
4. **Endpoints HTTP de Descoberta & Dashboard Operacional (`127.0.0.1:8788`):**
   * **`GET /dashboard`** → **Dashboard Visual de Telemetria (Zero Conteúdo)**: chamadas, tokens economizados, latência `Média/P95`, canais (`mcp_stdio` / `mcp_http` / `rest_api`) e visão consolidada Python + JS
   * **`GET /api/v1/stats?window_hours=72`** → Estatísticas agregadas em JSON (persistidas em volume Docker SQLite WAL)
   * `GET /` e `GET /.well-known/mcp.json` → Manifesto JSON completo
   * `GET /ai-docs` → Documentação Markdown pura (`text/markdown`)
   * `GET /openapi.json` e `GET /docs` → Schema OpenAPI 3.1 + Swagger UI
5. **CLI & Arquivo Interno no Container:**
   * `docker exec py-code-intel python -m app.mcp_server --help` (ou `--manifest`)
   * `/opt/py-code-intel/SELF_DISCOVERY.md`

---

## Tools MCP (e Endpoints REST `http://127.0.0.1:8788`)

| Tool MCP | Endpoint REST | Quando usar para economizar tokens |
| :--- | :--- | :--- |
| `py_workspace_map` | `POST /api/v1/workspace-map` | Raio-X inicial de um repositório ou pasta Python: LOC, dependências externas, rotas Flask/FastAPI, tools MCP, maiores módulos e hotspots de complexidade ciclomática. |
| `py_outline` | `POST /api/v1/outline` | Antes de qualquer `read_file` em `.py` grande (>150 linhas): devolve assinaturas tipadas, classes, decorators e faixas `Lstart-Lend` gastando ~90–96% menos tokens. |
| `py_read_symbol` | `POST /api/v1/read-symbol` | Lê cirurgicamente apenas uma função, classe ou `Classe.metodo` (suporta lista separada por vírgulas e sugestão fuzzy). |
| `py_find_references` | `POST /api/v1/references` | Busca semântica via AST (`def`, `import`, `call`, `ref`) sem falsos positivos em comentários ou strings. |
| `py_impact_graph` | `POST /api/v1/impact-graph` | Avalia o raio de explosão antes de editar um módulo: quem o importa direta/transitivamente, símbolos consumidos e ciclos. |
| `py_diagnose` | `POST /api/v1/diagnose` | Roda `syntax AST` + `ruff` (com `autofix=True`) + `basedpyright` + `vulture` (dead code) + `bandit` (segurança) em 1 turno, retornando JSON compacto priorizado por severidade. |
| `py_run_tests` | `POST /api/v1/run-tests` | Executa `pytest` no Linux pré-aquecido (Flask, SQLAlchemy, `psycopg2-binary`, `tzdata`, NumPy, SciPy) sem erros de escaping do PowerShell, retornando apenas contadores e falhas resumidas. |
| `py_refactor_rename` | `POST /api/v1/refactor-rename` | Renomeação determinística via `rope` (semântica com `file_path` + `line`) ou `tokenize+AST` em dezenas de arquivos com `dry_run=True` por padrão — zero tokens de edição por arquivo. |

## Segurança e Multi-Workspace

* **Tradução configurável Windows -> Container:** Aceita caminhos do Windows mapeados via `WIN_PATH_MAP` (ex.: `C:\Projects\my-app\...`), caminhos de container (`/workspace/...`) ou seletor `workspace="nome_do_projeto"`.
* **Proteção de Credenciais (Zero-Trust):** Bloqueia leitura/varredura de `.env*`, `*.pem`, `*.key`, `.ssh`, `.infisical`, `mcp_config.json` e aplica scrubbing automático de padrões de segredos em tracebacks/diffs.
