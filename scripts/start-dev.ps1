<#
.SYNOPSIS
    Starts the Agent Hub backend (FastAPI/Uvicorn) and frontend (Vite) dev servers on Windows.
.PARAMETER BackendHost
    Backend bind host (default: 127.0.0.1).
.PARAMETER BackendPort
    Backend port (default: 8000).
.PARAMETER FrontendPort
    Frontend Vite port (default: 5173).
.PARAMETER Setup
    Install backend/frontend dependencies when missing before launching.
#>
[CmdletBinding()]
param(
    [string]$BackendHost = "127.0.0.1",
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 5173,
    [switch]$Setup
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$NodeModules = Join-Path $FrontendDir "node_modules"
$EnvExample = Join-Path $BackendDir ".env.example"
$EnvFile = Join-Path $BackendDir ".env"

if (-not (Test-Path $EnvFile) -and (Test-Path $EnvExample)) {
    Copy-Item -Path $EnvExample -Destination $EnvFile
    Write-Host "[agent-hub] Created backend\.env from .env.example" -ForegroundColor Cyan
}

if (-not (Test-Path $VenvPython)) {
    if ($Setup) {
        Write-Host "[agent-hub] Creating backend .venv and syncing dependencies..." -ForegroundColor Cyan
        Push-Location $BackendDir
        try {
            & uv venv --python 3.12
            if ($LASTEXITCODE -ne 0) { throw "uv venv failed with exit code $LASTEXITCODE" }
            & uv sync --extra dev
            if ($LASTEXITCODE -ne 0) { throw "uv sync failed with exit code $LASTEXITCODE" }
        }
        finally {
            Pop-Location
        }
    }
    else {
        throw "Backend virtualenv not found at '$VenvPython'. Run 'cd backend; uv venv --python 3.12; uv sync --extra dev' or pass -Setup."
    }
}

if (-not (Test-Path $NodeModules)) {
    if ($Setup) {
        Write-Host "[agent-hub] Installing frontend dependencies via pnpm..." -ForegroundColor Cyan
        Push-Location $FrontendDir
        try {
            & pnpm install
            if ($LASTEXITCODE -ne 0) { throw "pnpm install failed with exit code $LASTEXITCODE" }
        }
        finally {
            Pop-Location
        }
    }
    else {
        throw "Frontend dependencies not found at '$NodeModules'. Run 'cd frontend; pnpm install' or pass -Setup."
    }
}

$backendProc = $null
$frontendProc = $null

function Stop-ManagedProcess {
    param([System.Diagnostics.Process]$Proc, [string]$Label)
    if ($null -ne $Proc -and -not $Proc.HasExited) {
        Write-Host "[agent-hub] Stopping $Label (PID $($Proc.Id))..." -ForegroundColor Yellow
        try {
            & taskkill.exe /PID $Proc.Id /T /F 2>$null | Out-Null
        }
        catch {
            try {
                if ($PSVersionTable.PSVersion.Major -ge 6) {
                    $Proc.Kill($true)
                }
                else {
                    $Proc.Kill()
                }
            }
            catch { }
        }
    }
}

try {
    Write-Host "[agent-hub] Starting backend on http://${BackendHost}:${BackendPort} ..." -ForegroundColor Green
    $backendArgs = @(
        "-m", "uvicorn", "app.main:app",
        "--host", $BackendHost,
        "--port", "$BackendPort"
    )
    $backendProc = Start-Process -FilePath $VenvPython `
        -ArgumentList $backendArgs `
        -WorkingDirectory $BackendDir `
        -NoNewWindow `
        -PassThru
    $null = $backendProc.Handle

    Write-Host "[agent-hub] Starting frontend on http://127.0.0.1:${FrontendPort} ..." -ForegroundColor Green
    $pnpmBin = Get-Command pnpm.exe, pnpm.cmd -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -ne $pnpmBin) {
        $frontendFile = $pnpmBin.Source
        $frontendArgs = @("dev", "--host", "127.0.0.1", "--port", "$FrontendPort")
    }
    else {
        $pnpmScript = (Get-Command pnpm -ErrorAction Stop).Source
        $psExe = (Get-Process -Id $PID).Path
        $frontendFile = $psExe
        $frontendArgs = @(
            "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", "`"$pnpmScript`"",
            "dev", "--host", "127.0.0.1", "--port", "$FrontendPort"
        )
    }
    $frontendProc = Start-Process -FilePath $frontendFile `
        -ArgumentList $frontendArgs `
        -WorkingDirectory $FrontendDir `
        -NoNewWindow `
        -PassThru
    $null = $frontendProc.Handle

    Write-Host ""
    Write-Host "  Frontend UI : http://127.0.0.1:${FrontendPort}" -ForegroundColor Cyan
    Write-Host "  Backend API : http://${BackendHost}:${BackendPort}/docs" -ForegroundColor Cyan
    Write-Host "  Demo MCP    : http://${BackendHost}:${BackendPort}/mcp" -ForegroundColor Cyan
    Write-Host "  Press Ctrl+C to stop both processes." -ForegroundColor DarkGray
    Write-Host ""

    while (-not $backendProc.HasExited -and -not $frontendProc.HasExited) {
        Start-Sleep -Milliseconds 500
    }

    if ($backendProc.HasExited) {
        Write-Warning "[agent-hub] Backend exited with code $($backendProc.ExitCode)."
    }
    if ($frontendProc.HasExited) {
        Write-Warning "[agent-hub] Frontend exited with code $($frontendProc.ExitCode)."
    }
}
finally {
    Stop-ManagedProcess -Proc $frontendProc -Label "frontend"
    Stop-ManagedProcess -Proc $backendProc -Label "backend"
}
