FROM python:3.12-slim

LABEL org.opencontainers.image.title="js-code-intel" \
      org.opencontainers.image.description="Local deterministic JavaScript / Node.js / TypeScript / HTML / WebGL2 Code Intelligence, Biome Linter, Protocol Mapper & Node Test Sandbox MCP/REST Server" \
      org.opencontainers.image.documentation="http://127.0.0.1:8789/ai-docs" \
      io.modelcontextprotocol.server.name="js-code-intel" \
      io.modelcontextprotocol.server.stdio="docker exec -i js-code-intel python -m app.mcp_server" \
      io.modelcontextprotocol.server.http="http://127.0.0.1:8789/mcp" \
      io.modelcontextprotocol.server.manifest="http://127.0.0.1:8789/.well-known/mcp.json" \
      io.modelcontextprotocol.server.openapi="http://127.0.0.1:8789/openapi.json" \
      ai.discovery.role="javascript-nodejs-webgl2-code-intelligence-and-test-sandbox" \
      ai.discovery.tools="js_workspace_map,js_outline,js_read_symbol,js_find_references,js_impact_graph,js_protocol_map,js_diagnose,js_run_tests,js_refactor_rename" \
      ai.discovery.cli_help="docker exec js-code-intel python -m app.mcp_server --help"

ARG NODE_VERSION=22.14.0

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    xz-utils \
    git \
    && curl -fsSL "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-x64.tar.xz" \
       | tar -xJ --strip-components=1 -C /usr/local \
    && npm install -g @biomejs/biome@1.9.4 \
    && npm cache clean --force \
    && rm -rf /var/lib/apt/lists/* \
    && node --version \
    && biome --version

WORKDIR /opt/js-code-intel

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY tests ./tests
COPY README.md ./README.md

ENV PYTHONPATH=/opt/js-code-intel \
    WORKSPACE_ROOT=/workspace \
    ALLOWED_ROOTS=/workspace:/opt/js-code-intel \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN python -m app.mcp_server --help > /opt/js-code-intel/SELF_DISCOVERY.md

EXPOSE 8789

CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8789"]
