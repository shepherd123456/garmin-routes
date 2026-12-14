# Starts garmin-routes with one click: prepares what is missing, starts the AI gate when it is
# next door and not running, starts the server and opens the browser.
#   powershell -ExecutionPolicy Bypass -File .\start.ps1 [-NoAi] [-NoBrowser]
param(
    [switch]$NoAi,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$port = if ($env:GARMIN_ROUTES_PORT) { $env:GARMIN_ROUTES_PORT } else { "8004" }
$url = "http://127.0.0.1:$port"

function Test-Answers([string]$address) {
    try {
        Invoke-WebRequest -Uri $address -UseBasicParsing -TimeoutSec 2 | Out-Null
        return $true
    } catch {
        return $false
    }
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "Chybí uv (správce Pythonu). Nainstaluj ho příkazem:" -ForegroundColor Yellow
    Write-Host '  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"'
    Write-Host "a spusť tenhle skript znovu."
    exit 1
}

if (Test-Answers "$url/api/health") {
    Write-Host "garmin-routes už běží na $url"
    if (-not $NoBrowser) { Start-Process $url }
    exit 0
}

if (-not (Test-Path ".venv")) {
    Write-Host "První spuštění: připravuji Python a knihovny (několik minut)…"
    uv sync
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

if (-not (Test-Path "web\dist\index.html")) {
    if (Get-Command npm -ErrorAction SilentlyContinue) {
        Write-Host "Sestavuji webové rozhraní (jednou, asi minutu)…"
        Push-Location web
        try {
            if (-not (Test-Path "node_modules")) { npm ci }
            npm run build
        } finally {
            Pop-Location
        }
    } else {
        Write-Host "Chybí Node.js, webové rozhraní nejde sestavit (https://nodejs.org)." -ForegroundColor Yellow
        Write-Host "Server poběží, ale stránka řekne, jak rozhraní sestavit."
    }
}

$gate = Join-Path $PSScriptRoot "..\ai_gate"
if (-not $NoAi -and (Test-Path (Join-Path $gate "pyproject.toml"))) {
    if (Test-Answers "http://127.0.0.1:8000/api/ai/health") {
        Write-Host "AI brána už běží (port 8000)."
    } else {
        Write-Host "Spouštím AI bránu v novém okně (port 8000)…"
        Start-Process powershell -WorkingDirectory $gate -ArgumentList "-NoExit", "-Command", "uv run ai-gate serve"
    }
}

Write-Host "Spouštím garmin-routes na $url (zastavíš ho Ctrl+C)…"
$server = Start-Process uv -ArgumentList "run", "garmin-routes-web" -NoNewWindow -PassThru
$ready = $false
for ($i = 0; $i -lt 120 -and -not $server.HasExited; $i++) {
    if (Test-Answers "$url/api/health") { $ready = $true; break }
    Start-Sleep -Milliseconds 500
}
if ($ready) {
    Write-Host "Běží: $url" -ForegroundColor Green
    Write-Host "Mapa státu se stáhne při prvním generování (jednou, kolem 20 minut); postup ukáže stránka."
    if (-not $NoBrowser) { Start-Process $url }
} elseif ($server.HasExited) {
    Write-Host "Server se nespustil, podrobnosti jsou výše." -ForegroundColor Red
    exit 1
}
Wait-Process -Id $server.Id
