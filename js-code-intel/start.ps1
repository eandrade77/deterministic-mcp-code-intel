param(
    [switch]$RegisterMcp
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Push-Location $ScriptDir

try {
    Write-Host "[js-code-intel] Building and starting container on 127.0.0.1:8789..." -ForegroundColor Cyan
    docker compose up -d --build
    if ($LASTEXITCODE -ne 0) {
        throw "docker compose up failed with exit code $LASTEXITCODE"
    }

    $healthy = $false
    for ($i = 1; $i -le 20; $i++) {
        Start-Sleep -Seconds 1
        try {
            $resp = Invoke-RestMethod -Uri "http://127.0.0.1:8789/health" -TimeoutSec 3
            if ($resp.status -eq "ok") {
                $healthy = $true
                Write-Host "[js-code-intel] Healthy! Node $($resp.node) | Python $($resp.python) | Engines: $($resp.engines | ConvertTo-Json -Compress)" -ForegroundColor Green
                break
            }
        } catch {
            # Wait for uvicorn startup
        }
    }

    if (-not $healthy) {
        throw "Container did not pass /health check within 20s."
    }

    if ($RegisterMcp) {
        python .\register_agents.py
        if ($LASTEXITCODE -ne 0) {
            throw "register_agents.py failed with exit code $LASTEXITCODE"
        }
        Write-Host "[js-code-intel] Registered MCP and rules across Antigravity, Codex, and Copilot (zero secrets touched)." -ForegroundColor Green
    }
} finally {
    Pop-Location
}
