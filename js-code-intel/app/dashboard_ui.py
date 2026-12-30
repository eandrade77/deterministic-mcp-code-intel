"""Operational Zero-Content Telemetry Dashboard UI (`/dashboard`)."""

from __future__ import annotations


def render_dashboard_html(default_service: str = "py-code-intel", current_port: int = 8788) -> str:
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='14' fill='%2309070f'/%3E%3Cpath d='M16 44V20h12l8 12 8-12h4v24h-7V30l-5 8-5-8v14z' fill='%2372eeff'/%3E%3C/svg%3E" />
  <title>Code Intel MCP — Telemetria Operacional</title>
  <style>
    :root {{
      --bg: #09070f;
      --surface: #120e1c;
      --surface-alt: #181326;
      --well: #0a0812;
      --border: rgba(255, 255, 255, 0.12);
      --border-strong: rgba(255, 255, 255, 0.22);
      --ink: #f0e9f5;
      --ink-secondary: #d4c9e2;
      --ink-dim: #a99bbd;
      --cyan: #72eeff;
      --cyan-soft: rgba(114, 238, 255, 0.13);
      --green: #2ce69b;
      --green-soft: rgba(44, 230, 155, 0.13);
      --amber: #ffc145;
      --rose: #ff4874;
      --rose-soft: rgba(255, 72, 116, 0.15);
      --mono: ui-monospace, 'Cascadia Code', 'SFMono-Regular', Consolas, monospace;
      --sans: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
    }}

    * {{ box-sizing: border-box; }}

    body {{
      margin: 0;
      padding: 16px 20px 32px;
      background: var(--bg);
      color: var(--ink);
      font-family: var(--sans);
      font-size: 14px;
      line-height: 1.45;
      font-variant-numeric: tabular-nums;
    }}

    .shell {{
      max-width: 1280px;
      margin: 0 auto;
    }}

    :focus-visible {{
      outline: 2px solid var(--cyan);
      outline-offset: 2px;
    }}

    /* Top Operational Bar */
    .topbar {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding-bottom: 14px;
      margin-bottom: 16px;
      border-bottom: 1px solid var(--border);
    }}

    .brand-group {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px;
    }}

    h1 {{
      margin: 0;
      font-size: 18px;
      font-weight: 700;
      letter-spacing: -0.01em;
      color: var(--ink);
    }}

    .privacy-pill {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 600;
      background: var(--green-soft);
      border: 1px solid rgba(44, 230, 155, 0.35);
      color: var(--green);
    }}

    .controls-bar {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
    }}

    .seg-group {{
      display: inline-flex;
      background: var(--well);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 2px;
      gap: 2px;
    }}

    .seg-btn, .action-btn {{
      appearance: none;
      border: 1px solid transparent;
      background: transparent;
      color: var(--ink-secondary);
      font-family: var(--sans);
      font-size: 12px;
      font-weight: 600;
      padding: 6px 11px;
      border-radius: 6px;
      cursor: pointer;
      transition: background-color 150ms ease, color 150ms ease, border-color 150ms ease;
    }}

    .seg-btn:hover, .action-btn:hover {{
      color: var(--ink);
      background: rgba(255, 255, 255, 0.06);
    }}

    .seg-btn[aria-pressed="true"] {{
      background: var(--surface-alt);
      color: var(--cyan);
      border-color: rgba(114, 238, 255, 0.38);
    }}

    .action-btn {{
      background: var(--surface);
      border-color: var(--border);
    }}

    /* Node Health Strip */
    .nodes-strip {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 16px;
    }}

    .node-chip {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 6px 12px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      font-size: 12px;
      color: var(--ink-secondary);
    }}

    .dot {{
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: var(--ink-dim);
      flex-shrink: 0;
    }}

    .dot.ok {{ background: var(--green); }}
    .dot.off {{ background: var(--rose); }}

    .mono {{ font-family: var(--mono); }}

    /* 6-KPI Ledger Strip (single bordered grid, no SaaS card clutter) */
    .ledger {{
      display: grid;
      grid-template-columns: repeat(6, minmax(0, 1fr));
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      overflow: hidden;
      margin-bottom: 16px;
    }}

    .ledger-cell {{
      padding: 13px 15px;
      border-right: 1px solid var(--border);
    }}

    .ledger-cell:last-child {{ border-right: none; }}

    .kpi-label {{
      font-size: 12px;
      font-weight: 500;
      color: var(--ink-secondary);
      margin-bottom: 4px;
    }}

    .kpi-val {{
      font-size: 22px;
      font-weight: 700;
      color: var(--ink);
      letter-spacing: -0.02em;
      line-height: 1.2;
    }}

    .kpi-val.accent-green {{ color: var(--green); }}
    .kpi-val.accent-cyan {{ color: var(--cyan); }}

    .kpi-sub {{
      margin-top: 4px;
      font-size: 12px;
      color: var(--ink-dim);
    }}

    @media (max-width: 1080px) {{
      .ledger {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
      .ledger-cell:nth-child(3) {{ border-right: none; }}
      .ledger-cell:nth-child(-n+3) {{ border-bottom: 1px solid var(--border); }}
    }}

    @media (max-width: 640px) {{
      .ledger {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .ledger-cell {{ border-right: 1px solid var(--border) !important; border-bottom: 1px solid var(--border); }}
      .ledger-cell:nth-child(2n) {{ border-right: none !important; }}
    }}

    /* Panels */
    .panel {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 14px 16px;
      margin-bottom: 16px;
    }}

    .panel-head {{
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 12px;
    }}

    .panel-title {{
      margin: 0;
      font-size: 15px;
      font-weight: 650;
      color: var(--ink);
    }}

    .panel-meta {{
      font-size: 12px;
      color: var(--ink-dim);
    }}

    .split-grid {{
      display: grid;
      grid-template-columns: 1.65fr 1fr;
      gap: 16px;
      margin-bottom: 16px;
    }}

    .split-grid > .panel {{ margin-bottom: 0; }}

    @media (max-width: 960px) {{
      .split-grid {{ grid-template-columns: 1fr; }}
    }}

    /* SVG Timeline */
    .chart-wrap {{
      width: 100%;
      height: 190px;
      background: var(--well);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 8px 10px 4px;
    }}

    .chart-wrap svg {{
      width: 100%;
      height: 100%;
      display: block;
    }}

    /* Tables */
    .table-scroll {{
      overflow-x: auto;
    }}

    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 13px;
    }}

    th {{
      text-align: left;
      font-weight: 600;
      color: var(--ink-secondary);
      padding: 8px 10px;
      border-bottom: 1px solid var(--border-strong);
      white-space: nowrap;
    }}

    th.num, td.num {{ text-align: right; }}

    td {{
      padding: 8px 10px;
      border-bottom: 1px solid rgba(255, 255, 255, 0.06);
      color: var(--ink);
      white-space: nowrap;
    }}

    tbody tr:hover {{
      background: rgba(255, 255, 255, 0.03);
    }}

    .ratio-track {{
      display: inline-block;
      width: 56px;
      height: 6px;
      background: rgba(255, 255, 255, 0.1);
      border-radius: 3px;
      overflow: hidden;
      vertical-align: middle;
      margin-right: 6px;
    }}

    .ratio-fill {{
      display: block;
      height: 100%;
      background: var(--green);
      border-radius: 3px;
    }}

    .tag {{
      display: inline-block;
      padding: 2px 7px;
      border-radius: 5px;
      font-size: 11px;
      font-weight: 600;
      font-family: var(--mono);
      background: rgba(255, 255, 255, 0.07);
      color: var(--ink-secondary);
    }}

    .tag.py {{ background: var(--cyan-soft); color: var(--cyan); }}
    .tag.js {{ background: rgba(255, 193, 69, 0.15); color: var(--amber); }}
    .tag.ok {{ background: var(--green-soft); color: var(--green); }}
    .tag.err {{ background: var(--rose-soft); color: var(--rose); }}

    .sub-list {{
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}

    .sub-row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 8px 10px;
      background: var(--well);
      border: 1px solid var(--border);
      border-radius: 7px;
      font-size: 13px;
    }}

    .empty-state {{
      padding: 24px 16px;
      text-align: center;
      color: var(--ink-secondary);
      background: var(--well);
      border: 1px dashed var(--border-strong);
      border-radius: 8px;
      font-size: 13px;
    }}

    .footer-note {{
      margin-top: 8px;
      font-size: 12px;
      color: var(--ink-dim);
      display: flex;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 8px;
    }}

    @media (prefers-reduced-motion: reduce) {{
      * {{ transition: none !important; }}
    }}
  </style>
</head>
<body>
  <div class="shell">
    <header class="topbar">
      <div class="brand-group">
        <h1>Telemetria Operacional MCP</h1>
        <span class="privacy-pill" title="Nenhum código-fonte, query, diff, mensagem ou caminho completo é gravado no banco.">
          ● Zero Conteúdo Armazenado
        </span>
      </div>

      <div class="controls-bar">
        <div class="seg-group" role="group" aria-label="Escopo de serviço">
          <button type="button" class="seg-btn" data-scope="all" aria-pressed="true">Consolidado (Py + JS)</button>
          <button type="button" class="seg-btn" data-scope="py" aria-pressed="false">py-code-intel (:8788)</button>
          <button type="button" class="seg-btn" data-scope="js" aria-pressed="false">js-code-intel (:8789)</button>
        </div>

        <div class="seg-group" role="group" aria-label="Janela de tempo">
          <button type="button" class="seg-btn" data-hours="1" aria-pressed="false">1h</button>
          <button type="button" class="seg-btn" data-hours="24" aria-pressed="false">24h</button>
          <button type="button" class="seg-btn" data-hours="72" aria-pressed="true">72h</button>
          <button type="button" class="seg-btn" data-hours="168" aria-pressed="false">7d</button>
          <button type="button" class="seg-btn" data-hours="0" aria-pressed="false">Tudo</button>
        </div>

        <button type="button" class="action-btn" id="btn-refresh">Atualizar</button>
        <button type="button" class="action-btn" id="btn-export">Exportar JSON</button>
      </div>
    </header>

    <div class="nodes-strip" id="nodes-strip">
      <div class="node-chip"><span class="dot" id="dot-py"></span><span class="mono">py-code-intel :8788</span><span id="meta-py">verificando…</span></div>
      <div class="node-chip"><span class="dot" id="dot-js"></span><span class="mono">js-code-intel :8789</span><span id="meta-js">verificando…</span></div>
    </div>

    <section class="ledger" aria-label="Indicadores principais">
      <div class="ledger-cell">
        <div class="kpi-label">Chamadas Executadas</div>
        <div class="kpi-val" id="kpi-calls">—</div>
        <div class="kpi-sub" id="kpi-calls-sub">aguardando leitura</div>
      </div>
      <div class="ledger-cell">
        <div class="kpi-label">Tokens Poupados (Est.)</div>
        <div class="kpi-val accent-green" id="kpi-saved">—</div>
        <div class="kpi-sub" id="kpi-saved-sub">vs leitura/CLI bruto</div>
      </div>
      <div class="ledger-cell">
        <div class="kpi-label">Tokens Entregues à LLM</div>
        <div class="kpi-val accent-cyan" id="kpi-resp">—</div>
        <div class="kpi-sub" id="kpi-resp-sub">contexto líquido injetado</div>
      </div>
      <div class="ledger-cell">
        <div class="kpi-label">Latência (Média / P95)</div>
        <div class="kpi-val" id="kpi-lat">—</div>
        <div class="kpi-sub">execução local em CPU</div>
      </div>
      <div class="ledger-cell">
        <div class="kpi-label">Arquivos &amp; Testes</div>
        <div class="kpi-val" id="kpi-files">—</div>
        <div class="kpi-sub" id="kpi-tests-sub">0 suítes executadas</div>
      </div>
      <div class="ledger-cell">
        <div class="kpi-label">Diagnósticos &amp; Símbolos</div>
        <div class="kpi-val" id="kpi-items">—</div>
        <div class="kpi-sub" id="kpi-diag-sub">0 auditorias estáticas</div>
      </div>
    </section>

    <section class="panel">
      <div class="panel-head">
        <h2 class="panel-title">Volume de Trabalho &amp; Economia ao Longo do Tempo</h2>
        <span class="panel-meta" id="timeline-meta">24 intervalos adaptativos · barras verdes = tokens poupados · pontos ciano = chamadas</span>
      </div>
      <div class="chart-wrap" id="timeline-chart"></div>
    </section>

    <div class="split-grid">
      <section class="panel">
        <div class="panel-head">
          <h2 class="panel-title">Eficiência por Tool MCP</h2>
          <span class="panel-meta">ordenado por tokens economizados</span>
        </div>
        <div class="table-scroll" id="tools-table-wrap"></div>
      </section>

      <section class="panel">
        <div class="panel-head">
          <h2 class="panel-title">Canais de Agentes &amp; Projetos</h2>
          <span class="panel-meta">apenas nomes de pasta e contadores</span>
        </div>
        <div id="channels-projects-wrap"></div>
      </section>
    </div>

    <section class="panel">
      <div class="panel-head">
        <h2 class="panel-title">Atividade Recente (Metadados Estruturais)</h2>
        <span class="panel-meta">últimas execuções registradas em SQLite WAL</span>
      </div>
      <div class="table-scroll" id="recent-table-wrap"></div>
    </section>

    <footer class="footer-note">
      <span>Host atual: <strong class="mono">{default_service} (127.0.0.1:{current_port})</strong> · Atualização automática a cada 10s</span>
      <span id="last-updated">—</span>
    </footer>
  </div>

  <script>
    (function () {{
      'use strict';

      const ENDPOINTS = {{
        py: 'http://127.0.0.1:8788',
        js: 'http://127.0.0.1:8789'
      }};

      let state = {{
        scope: 'all',
        hours: 72,
        lastMerged: null
      }};

      const fmtInt = (n) => Number(n || 0).toLocaleString('pt-BR');
      const fmtCompact = (n) => {{
        const v = Number(n || 0);
        if (v >= 1000000) return (v / 1000000).toFixed(2).replace('.', ',') + 'M';
        if (v >= 10000) return (v / 1000).toFixed(1).replace('.', ',') + 'k';
        return fmtInt(v);
      }};

      function esc(str) {{
        return String(str ?? '')
          .replace(/&/g, '&amp;')
          .replace(/</g, '&lt;')
          .replace(/>/g, '&gt;')
          .replace(/"/g, '&quot;');
      }}

      async function fetchJsonSafe(url, timeoutMs = 3500) {{
        const ctrl = new AbortController();
        const timer = setTimeout(() => ctrl.abort(), timeoutMs);
        try {{
          const r = await fetch(url, {{ signal: ctrl.signal, cache: 'no-store' }});
          if (!r.ok) return null;
          return await r.json();
        }} catch (_) {{
          return null;
        }} finally {{
          clearTimeout(timer);
        }}
      }}

      async function checkHealthBadges() {{
        const [pyH, jsH] = await Promise.all([
          fetchJsonSafe(ENDPOINTS.py + '/health', 2500),
          fetchJsonSafe(ENDPOINTS.js + '/health', 2500)
        ]);

        const setChip = (id, data, detailFn) => {{
          const dot = document.getElementById('dot-' + id);
          const meta = document.getElementById('meta-' + id);
          if (data && data.status === 'ok') {{
            dot.className = 'dot ok';
            meta.textContent = detailFn(data);
          }} else {{
            dot.className = 'dot off';
            meta.textContent = 'offline / sem CORS';
          }}
        }};

        setChip('py', pyH, (d) => 'ativo · Python ' + (d.python || '3.12'));
        setChip('js', jsH, (d) => 'ativo · Node ' + (d.node || '22'));
      }}

      function mergePayloads(list) {{
        const valid = list.filter(Boolean);
        if (!valid.length) return null;
        if (valid.length === 1) return valid[0];

        const kpis = {{
          total_calls: 0, ok_calls: 0, error_calls: 0,
          response_tokens: 0, saved_tokens: 0, baseline_tokens: 0,
          files_processed: 0, items_processed: 0,
          test_runs: 0, test_cases_executed: 0,
          diagnose_runs: 0, diagnose_findings: 0,
          avg_latency_ms: 0, p95_latency_ms: 0,
          success_rate_pct: 100, savings_pct: 0
        }};

        let weightedAvgSum = 0;
        let maxP95 = 0;
        const toolMap = new Map();
        const trMap = new Map();
        const projMap = new Map();
        const bucketMap = new Map();
        let recent = [];

        for (const p of valid) {{
          const k = p.kpis || {{}};
          kpis.total_calls += k.total_calls || 0;
          kpis.ok_calls += k.ok_calls || 0;
          kpis.error_calls += k.error_calls || 0;
          kpis.response_tokens += k.response_tokens || 0;
          kpis.saved_tokens += k.saved_tokens || 0;
          kpis.baseline_tokens += k.baseline_tokens || 0;
          kpis.files_processed += k.files_processed || 0;
          kpis.items_processed += k.items_processed || 0;
          kpis.test_runs += k.test_runs || 0;
          kpis.test_cases_executed += k.test_cases_executed || 0;
          kpis.diagnose_runs += k.diagnose_runs || 0;
          kpis.diagnose_findings += k.diagnose_findings || 0;
          weightedAvgSum += (k.avg_latency_ms || 0) * (k.total_calls || 0);
          maxP95 = Math.max(maxP95, k.p95_latency_ms || 0);

          for (const t of (p.by_tool || [])) {{
            toolMap.set(t.tool, Object.assign({{ service: p.service }}, t));
          }}
          for (const tr of (p.by_transport || [])) {{
            const cur = trMap.get(tr.transport) || {{ transport: tr.transport, calls: 0, saved_tokens: 0 }};
            cur.calls += tr.calls;
            cur.saved_tokens += tr.saved_tokens;
            trMap.set(tr.transport, cur);
          }}
          for (const pj of (p.by_project || [])) {{
            const cur = projMap.get(pj.project) || {{ project: pj.project, calls: 0, files_count: 0, saved_tokens: 0, response_tokens: 0 }};
            cur.calls += pj.calls;
            cur.files_count += pj.files_count;
            cur.saved_tokens += pj.saved_tokens;
            cur.response_tokens += pj.response_tokens;
            projMap.set(pj.project, cur);
          }}
          (p.timeline || []).forEach((b, idx) => {{
            const cur = bucketMap.get(idx) || {{ bucket_start: b.bucket_start, calls: 0, saved_tokens: 0, response_tokens: 0, errors: 0 }};
            cur.calls += b.calls;
            cur.saved_tokens += b.saved_tokens;
            cur.response_tokens += b.response_tokens;
            cur.errors += b.errors;
            bucketMap.set(idx, cur);
          }});
          recent = recent.concat(p.recent_calls || []);
        }}

        kpis.avg_latency_ms = kpis.total_calls ? Number((weightedAvgSum / kpis.total_calls).toFixed(1)) : 0;
        kpis.p95_latency_ms = maxP95;
        kpis.success_rate_pct = kpis.total_calls ? Number(((kpis.ok_calls / kpis.total_calls) * 100).toFixed(1)) : 100;
        kpis.savings_pct = kpis.baseline_tokens ? Number(((kpis.saved_tokens / kpis.baseline_tokens) * 100).toFixed(1)) : 0;

        recent.sort((a, b) => b.ts - a.ts);

        return {{
          service: 'consolidated-py-js',
          window_hours: state.hours,
          kpis,
          timeline: Array.from(bucketMap.values()),
          by_tool: Array.from(toolMap.values()).sort((a, b) => (b.saved_tokens - a.saved_tokens) || (b.calls - a.calls)),
          by_transport: Array.from(trMap.values()).sort((a, b) => b.calls - a.calls),
          by_project: Array.from(projMap.values()).sort((a, b) => b.calls - a.calls),
          recent_calls: recent.slice(0, 25)
        }};
      }}

      function renderTimeline(buckets) {{
        const wrap = document.getElementById('timeline-chart');
        const totalCalls = (buckets || []).reduce((acc, b) => acc + b.calls, 0);
        if (!buckets || !buckets.length || totalCalls === 0) {{
          wrap.innerHTML = '<div class="empty-state" style="height:100%;display:flex;align-items:center;justify-content:center;">Nenhuma chamada registrada nesta janela ainda. Assim que um agente usar uma tool MCP (Stdio ou HTTP), as barras aparecerão aqui.</div>';
          return;
        }}

        const W = 920, H = 170, padL = 44, padR = 16, padT = 14, padB = 26;
        const plotW = W - padL - padR;
        const plotH = H - padT - padB;
        const maxSaved = Math.max(1, ...buckets.map((b) => b.saved_tokens));
        const maxCalls = Math.max(1, ...buckets.map((b) => b.calls));
        const step = plotW / buckets.length;
        const barW = Math.max(8, step * 0.58);

        let bars = '';
        let dots = '';
        let labels = '';
        let polyPoints = [];

        buckets.forEach((b, i) => {{
          const cx = padL + i * step + step / 2;
          const bh = Math.round((b.saved_tokens / maxSaved) * plotH);
          const by = padT + plotH - bh;
          if (b.saved_tokens > 0) {{
            bars += `<rect x="${{(cx - barW / 2).toFixed(1)}}" y="${{by}}" width="${{barW.toFixed(1)}}" height="${{Math.max(2, bh)}}" rx="3" fill="rgba(44, 230, 155, 0.35)" stroke="#2ce69b" stroke-width="1"><title>${{fmtInt(b.calls)}} chamadas · ${{fmtInt(b.saved_tokens)}} tokens poupados</title></rect>`;
          }}
          const cy = padT + plotH - Math.round((b.calls / maxCalls) * (plotH - 8));
          polyPoints.push(`${{cx.toFixed(1)}},${{cy}}`);
          if (b.calls > 0) {{
            dots += `<circle cx="${{cx.toFixed(1)}}" cy="${{cy}}" r="3.2" fill="#72eeff"><title>${{fmtInt(b.calls)}} chamadas</title></circle>`;
          }}
          if (i % 4 === 0 || i === buckets.length - 1) {{
            const d = new Date(b.bucket_start * 1000);
            const lbl = state.hours <= 24
              ? d.toLocaleTimeString('pt-BR', {{ hour: '2-digit', minute: '2-digit' }})
              : d.toLocaleDateString('pt-BR', {{ day: '2-digit', month: '2-digit' }}) + ' ' + d.toLocaleTimeString('pt-BR', {{ hour: '2-digit' }}) + 'h';
            labels += `<text x="${{cx.toFixed(1)}}" y="${{H - 6}}" fill="#a99bbd" font-size="10.5" text-anchor="middle">${{lbl}}</text>`;
          }}
        }});

        const gridLines = [0, 0.5, 1].map((f) => {{
          const gy = Math.round(padT + plotH * (1 - f));
          const val = fmtCompact(Math.round(maxSaved * f));
          return `<line x1="${{padL}}" y1="${{gy}}" x2="${{W - padR}}" y2="${{gy}}" stroke="rgba(255,255,255,0.07)" stroke-dasharray="3,3" />` +
                 `<text x="${{padL - 6}}" y="${{gy + 4}}" fill="#a99bbd" font-size="10.5" text-anchor="end">${{val}}</text>`;
        }}).join('');

        wrap.innerHTML = `<svg viewBox="0 0 ${{W}} ${{H}}" preserveAspectRatio="none" role="img" aria-label="Linha do tempo de chamadas e tokens poupados">
          ${{gridLines}}
          ${{bars}}
          <polyline fill="none" stroke="#72eeff" stroke-width="1.6" stroke-opacity="0.75" points="${{polyPoints.join(' ')}}" />
          ${{dots}}
          ${{labels}}
        </svg>`;
      }}

      function renderToolsTable(byTool) {{
        const wrap = document.getElementById('tools-table-wrap');
        if (!byTool || !byTool.length) {{
          wrap.innerHTML = '<div class="empty-state">Sem execuções de tools no período selecionado.</div>';
          return;
        }}
        const rows = byTool.map((t) => {{
          const isPy = t.tool.startsWith('py_');
          const badgeCls = isPy ? 'py' : 'js';
          const okPct = t.calls ? ((t.ok / t.calls) * 100).toFixed(0) : '100';
          return `<tr>
            <td><span class="tag ${{badgeCls}}">${{esc(t.tool)}}</span></td>
            <td class="num mono">${{fmtInt(t.calls)}}</td>
            <td class="num mono">${{okPct}}%</td>
            <td class="num mono">${{t.avg_ms}} / ${{t.p95_ms}} ms</td>
            <td class="num mono">${{fmtCompact(t.response_tokens)}}</td>
            <td class="num mono" style="color:var(--green);font-weight:650;">${{fmtCompact(t.saved_tokens)}}</td>
            <td class="num">
              <span class="ratio-track"><span class="ratio-fill" style="width:${{Math.min(100, Math.max(0, t.savings_pct))}}%"></span></span>
              <span class="mono">${{t.savings_pct}}%</span>
            </td>
          </tr>`;
        }}).join('');

        wrap.innerHTML = `<table>
          <thead>
            <tr>
              <th>Tool MCP</th>
              <th class="num">Chamadas</th>
              <th class="num">Sucesso</th>
              <th class="num">Média / P95</th>
              <th class="num">Retornado</th>
              <th class="num">Poupado</th>
              <th class="num">% Redução</th>
            </tr>
          </thead>
          <tbody>${{rows}}</tbody>
        </table>`;
      }}

      function renderChannelsAndProjects(byTransport, byProject) {{
        const wrap = document.getElementById('channels-projects-wrap');
        const trLabels = {{
          mcp_stdio: 'MCP Stdio (Antigravity / Codex / Copilot)',
          mcp_http: 'MCP Streamable HTTP (/mcp)',
          rest_api: 'REST API Direta (/api/v1/*)'
        }};

        const trHtml = (byTransport && byTransport.length)
          ? byTransport.map((tr) => `<div class="sub-row">
              <span>${{esc(trLabels[tr.transport] || tr.transport)}}</span>
              <span class="mono"><strong>${{fmtInt(tr.calls)}}</strong> cham. · <span style="color:var(--green)">+${{fmtCompact(tr.saved_tokens)}} tok</span></span>
            </div>`).join('')
          : '<div class="empty-state" style="padding:12px;">Nenhum canal acionado ainda.</div>';

        const pjHtml = (byProject && byProject.length)
          ? byProject.map((p) => `<div class="sub-row">
              <span class="mono">${{esc(p.project)}}</span>
              <span class="mono">${{fmtInt(p.calls)}} cham. · ${{fmtInt(p.files_count)}} arqs · <span style="color:var(--green)">+${{fmtCompact(p.saved_tokens)}} tok</span></span>
            </div>`).join('')
          : '<div class="empty-state" style="padding:12px;">Nenhum projeto analisado ainda.</div>';

        wrap.innerHTML = `
          <div style="font-size:12px;font-weight:600;color:var(--ink-secondary);margin-bottom:6px;">Por Canal de Transporte</div>
          <div class="sub-list" style="margin-bottom:14px;">${{trHtml}}</div>
          <div style="font-size:12px;font-weight:600;color:var(--ink-secondary);margin-bottom:6px;">Por Repositório / Pasta</div>
          <div class="sub-list">${{pjHtml}}</div>
        `;
      }}

      function renderRecent(recent) {{
        const wrap = document.getElementById('recent-table-wrap');
        if (!recent || !recent.length) {{
          wrap.innerHTML = '<div class="empty-state">Nenhuma execução recente registrada.</div>';
          return;
        }}
        const rows = recent.map((r) => {{
          const dt = new Date(r.ts * 1000).toLocaleTimeString('pt-BR', {{ hour: '2-digit', minute: '2-digit', second: '2-digit' }});
          const isPy = r.tool.startsWith('py_');
          const stCls = r.status === 'ok' ? 'ok' : 'err';
          return `<tr>
            <td class="mono">${{dt}}</td>
            <td><span class="tag ${{isPy ? 'py' : 'js'}}">${{esc(r.tool)}}</span></td>
            <td class="mono">${{esc(r.transport)}}</td>
            <td class="mono">${{esc(r.project)}}</td>
            <td class="mono">${{fmtInt(r.files_count)}} (${{esc(r.scope_ext)}})</td>
            <td class="num mono">${{r.duration_ms}} ms</td>
            <td class="num mono">${{fmtInt(r.response_tokens)}} → <span style="color:var(--green)">+${{fmtInt(r.saved_tokens)}}</span></td>
            <td><span class="tag ${{stCls}}">${{esc(r.status.toUpperCase())}}</span></td>
          </tr>`;
        }}).join('');

        wrap.innerHTML = `<table>
          <thead>
            <tr>
              <th>Horário</th>
              <th>Tool</th>
              <th>Canal</th>
              <th>Projeto</th>
              <th>Arquivos (Tipo)</th>
              <th class="num">Duração</th>
              <th class="num">Tokens (Entregue → Poupado)</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>${{rows}}</tbody>
        </table>`;
      }}

      async function loadStats() {{
        checkHealthBadges();
        const q = '?window_hours=' + encodeURIComponent(state.hours);
        let payloads = [];
        if (state.scope === 'py') {{
          payloads = [await fetchJsonSafe(ENDPOINTS.py + '/api/v1/stats' + q)];
        }} else if (state.scope === 'js') {{
          payloads = [await fetchJsonSafe(ENDPOINTS.js + '/api/v1/stats' + q)];
        }} else {{
          payloads = await Promise.all([
            fetchJsonSafe(ENDPOINTS.py + '/api/v1/stats' + q),
            fetchJsonSafe(ENDPOINTS.js + '/api/v1/stats' + q)
          ]);
        }}

        const data = mergePayloads(payloads);
        state.lastMerged = data;
        if (!data) return;

        const k = data.kpis;
        document.getElementById('kpi-calls').textContent = fmtInt(k.total_calls);
        document.getElementById('kpi-calls-sub').textContent = `${{k.success_rate_pct}}% sucesso (${{fmtInt(k.error_calls)}} erros)`;
        document.getElementById('kpi-saved').textContent = fmtCompact(k.saved_tokens);
        document.getElementById('kpi-saved-sub').textContent = `${{k.savings_pct}}% de redução estimada`;
        document.getElementById('kpi-resp').textContent = fmtCompact(k.response_tokens);
        document.getElementById('kpi-resp-sub').textContent = `de ${{fmtCompact(k.baseline_tokens)}} brutos equivalentes`;
        document.getElementById('kpi-lat').textContent = `${{k.avg_latency_ms}} / ${{k.p95_latency_ms}} ms`;
        document.getElementById('kpi-files').textContent = fmtCompact(k.files_processed);
        document.getElementById('kpi-tests-sub').textContent = `${{fmtInt(k.test_runs)}} execuções · ${{fmtInt(k.test_cases_executed)}} testes`;
        document.getElementById('kpi-items').textContent = fmtCompact(k.items_processed);
        document.getElementById('kpi-diag-sub').textContent = `${{fmtInt(k.diagnose_runs)}} auditorias · ${{fmtInt(k.diagnose_findings)}} achados`;

        renderTimeline(data.timeline);
        renderToolsTable(data.by_tool);
        renderChannelsAndProjects(data.by_transport, data.by_project);
        renderRecent(data.recent_calls);

        document.getElementById('last-updated').textContent =
          'Atualizado às ' + new Date().toLocaleTimeString('pt-BR');
      }}

      document.querySelectorAll('[data-scope]').forEach((btn) => {{
        btn.addEventListener('click', () => {{
          state.scope = btn.getAttribute('data-scope');
          document.querySelectorAll('[data-scope]').forEach((b) =>
            b.setAttribute('aria-pressed', String(b === btn))
          );
          loadStats();
        }});
      }});

      document.querySelectorAll('[data-hours]').forEach((btn) => {{
        btn.addEventListener('click', () => {{
          state.hours = Number(btn.getAttribute('data-hours'));
          document.querySelectorAll('[data-hours]').forEach((b) =>
            b.setAttribute('aria-pressed', String(b === btn))
          );
          loadStats();
        }});
      }});

      document.getElementById('btn-refresh').addEventListener('click', loadStats);
      document.getElementById('btn-export').addEventListener('click', () => {{
        if (!state.lastMerged) return;
        const blob = new Blob([JSON.stringify(state.lastMerged, null, 2)], {{ type: 'application/json' }});
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = `mcp-code-intel-stats-${{state.scope}}-${{Date.now()}}.json`;
        a.click();
        URL.revokeObjectURL(a.href);
      }});

      loadStats();
      setInterval(loadStats, 10000);
    }})();
  </script>
</body>
</html>
"""
