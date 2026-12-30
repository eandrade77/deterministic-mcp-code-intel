# JavaScript / Node.js / WebGL2 Code Intel (`js-code-intel` — Docker + FastAPI + FastMCP)

Servidor MCP local determinístico (CPU-only, Node.js 22 LTS + Tree-sitter C + `@biomejs/biome` Rust, teto de `768 MiB` de RAM, zero GPU) na porta **`127.0.0.1:8789`**, projetado para economizar **50% a 99% de tokens** em bases JavaScript, Node.js ESM/CommonJS, TypeScript, HTML com `<script>` inline e shaders WebGL2 GLSL.

## Como subir e registrar globalmente

```powershell
# Subir + healthcheck em http://127.0.0.1:8789/health
powershell -ExecutionPolicy Bypass -File .\js-code-intel\start.ps1

# Subir + registrar em Antigravity, OpenAI Codex e GitHub Copilot
powershell -ExecutionPolicy Bypass -File .\js-code-intel\start.ps1 -RegisterMcp
```
*(No Linux/macOS: `chmod +x ./js-code-intel/start.sh && ./js-code-intel/start.sh --register-mcp`.)*

---

## As 9 Tools MCP (e Endpoints REST `http://127.0.0.1:8789`)

| Tool MCP | Endpoint REST | Diferencial para Projetos JS/Node/WebGL2 |
| :--- | :--- | :--- |
| `js_workspace_map` | `POST /api/v1/workspace-map` | Raio-X de `.js`/`.mjs`/`.cjs`/`.ts`/`.html`, scripts do `package.json`, namespaces globais `root.*`, shaders GLSL e hotspots de complexidade (ignorando automaticamente bundles HTML compilados quando há `build.mjs`). |
| `js_outline` | `POST /api/v1/outline` | Desembrulha IIFEs `(function(root){...})()` automaticamente, extrai funções aninhadas (ex.: dentro de `boot()`), shaders `#version 300 es`, exports `root.*`/ESM/CJS e `<script>` em `.html` preservando as linhas reais do HTML. |
| `js_read_symbol` | `POST /api/v1/read-symbol` | Lê cirurgicamente apenas uma função (top-level ou aninhada), classe, método, constante ou shader GLSL com sugestão fuzzy. |
| `js_find_references` | `POST /api/v1/references` | Busca via AST Tree-sitter (`def`, `import`, `export`, `call`, `ref`) sem falsos positivos em comentários, strings ou bundles HTML compilados. |
| `js_impact_graph` | `POST /api/v1/impact-graph` | Calcula o raio de impacto unindo `import` ESM, `require()` CommonJS **e** namespaces globais `root.*` concatenados por scripts de build. |
| `js_protocol_map` | `POST /api/v1/protocol-map` | Cruza em 1 turno todas as rotas HTTP `/api/*` e todos os tipos de pacotes WebSocket (`case '...'` / `msg.type === '...'` vs senders). |
| `js_diagnose` | `POST /api/v1/diagnose` | Roda `node --check` + sintaxe Tree-sitter em HTML/TS + `@biomejs/biome` (Rust, com `autofix=True`) + checagem de chaves/parênteses GLSL + alerta de bundle `index.html` desatualizado. |
| `js_run_tests` | `POST /api/v1/run-tests` | Executa `node --test` (Node 22) com reporter JSON customizado que elimina 100% do flood de logs TAP/console quando passa e opcionalmente roda `build.mjs` antes (`run_build_first=True`). |
| `js_refactor_rename` | `POST /api/v1/refactor-rename` | Renomeação determinística via AST Tree-sitter em `.js`/`.mjs`/`.cjs`/`.ts`/`.html` sem tocar em strings, shaders GLSL ou comentários. |

---

## Autodescoberta Universal (5 Canais Embutidos)

* **Docker Labels:** `docker inspect js-code-intel` (`io.modelcontextprotocol.server.*` e `ai.discovery.*`)
* **Handshake MCP:** `InitializeResult.instructions` entregue automaticamente a qualquer cliente MCP
* **MCP Resources & Prompt:** `js-code-intel://docs/guide`, `js-code-intel://docs/client-configs`, `js-code-intel://status/manifest` e prompt `javascript_token_saving_workflow`
* **Dashboard Operacional (Zero Conteúdo):** `GET http://127.0.0.1:8789/dashboard` e `GET http://127.0.0.1:8789/api/v1/stats` (SQLite WAL compartilhado entre `mcp_stdio`, `mcp_http` e `rest_api`, com aba consolidada Python + JS)
* **HTTP Discovery:** `GET http://127.0.0.1:8789/`, `/.well-known/mcp.json`, `/ai-docs` (Markdown) e `/openapi.json`
* **CLI Interno:** `docker exec js-code-intel python -m app.mcp_server --help` (ou `--manifest`)
