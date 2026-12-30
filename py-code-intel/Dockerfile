FROM python:3.12-slim

LABEL org.opencontainers.image.title="py-code-intel" \
      org.opencontainers.image.description="Local deterministic Python Code Intelligence, Static Analysis, Pytest Sandbox & Refactoring MCP/REST Server" \
      org.opencontainers.image.documentation="http://127.0.0.1:8788/ai-docs" \
      io.modelcontextprotocol.server.name="py-code-intel" \
      io.modelcontextprotocol.server.stdio="docker exec -i py-code-intel python -m app.mcp_server" \
      io.modelcontextprotocol.server.http="http://127.0.0.1:8788/mcp" \
      io.modelcontextprotocol.server.manifest="http://127.0.0.1:8788/.well-known/mcp.json" \
      io.modelcontextprotocol.server.openapi="http://127.0.0.1:8788/openapi.json" \
      ai.discovery.role="python-code-intelligence-and-test-sandbox" \
      ai.discovery.tools="py_workspace_map,py_outline,py_read_symbol,py_find_references,py_impact_graph,py_diagnose,py_run_tests,py_refactor_rename" \
      ai.discovery.cli_help="docker exec py-code-intel python -m app.mcp_server --help"

COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /uvx /usr/local/bin/

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/* \
    && uv --version

WORKDIR /opt/py-code-intel

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && python -m ruff --version \
    && python -m basedpyright --version

COPY app ./app
COPY tests ./tests
COPY README.md ./README.md

ENV PYTHONPATH=/opt/py-code-intel \
    WORKSPACE_ROOT=/workspace \
    ALLOWED_ROOTS=/workspace:/opt/py-code-intel \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN python -m app.mcp_server --help > /opt/py-code-intel/SELF_DISCOVERY.md

EXPOSE 8788

CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8788"]
