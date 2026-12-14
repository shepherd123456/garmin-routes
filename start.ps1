# Starts garmin-routes with one click: prepares what is missing, starts the AI gate when it is
# next door and not running, starts the server and opens the browser.
#   powershell -ExecutionPolicy Bypass -File .\start.ps1 [-NoAi] [-NoBrowser] [-Shortcut]
# -Shortcut only creates the desktop shortcut "Garmin trasy" to start.cmd and ends.
param(
    [switch]$NoAi,
    [switch]$NoBrowser,
    [switch]$Shortcut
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

# garmin-routes itself answers, not just any program on the port (ai_gate has /api/health too).
function Test-Garmin([string]$address) {
    try {
        $health = Invoke-RestMethod -Uri "$address/api/health" -TimeoutSec 2
        return $null -ne $health.PSObject.Properties["ai_review"]
    } catch {
        return $false
    }
}

function Test-PortTaken([int]$number) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $client.Connect("127.0.0.1", $number)
        return $true
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

# Offers to install a missing tool with winget; returns $true only when it can be used now.
function Install-Tool([string]$command, [string]$what, [string]$wingetId, [string]$page) {
    if (Get-Command $command -ErrorAction SilentlyContinue) { return $true }
    Write-Host "Chybí $what." -ForegroundColor Yellow
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        $answer = Read-Host "Mám ho nainstalovat? Napiš A a stiskni Enter (jinak jen Enter)"
        if ($answer -match '^[AaYy]') {
            winget install --id=$wingetId -e --accept-source-agreements --accept-package-agreements
            Write-Host "Hotovo. Zavři tohle okno a spusť aplikaci znovu, aby ji Windows našla." -ForegroundColor Green
            return $false
        }
    }
    Write-Host "Stáhneš ho na $page a pak aplikaci spusť znovu."
    return $false
}

if ($Shortcut) {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut((Join-Path $desktop "Garmin trasy.lnk"))
    $link.TargetPath = Join-Path $PSScriptRoot "start.cmd"
    $link.WorkingDirectory = $PSScriptRoot
    $link.Description = "Běžecké okruhy pro hodinky Garmin"
    $link.Save()
    Write-Host "Na ploše je nová ikona Garmin trasy. Aplikaci teď spustíš dvojklikem na ni." -ForegroundColor Green
    exit 0
}

if (-not (Install-Tool "uv" "uv (správce Pythonu, aplikace bez něj nejde spustit)" "astral-sh.uv" "https://docs.astral.sh/uv/")) {
    exit 1
}

if (Test-Garmin $url) {
    Write-Host "garmin-routes už běží na $url"
    if (-not $NoBrowser) { Start-Process $url }
    exit 0
}

if (Test-PortTaken ([int]$port)) {
    Write-Host "Port $port už používá jiný program, takže aplikace nemůže začít." -ForegroundColor Red
    Write-Host "Buď ten program zavři, nebo aplikaci spusť na jiném portu, třeba 8014:"
    Write-Host "  set GARMIN_ROUTES_PORT=8014"
    Write-Host "  start.cmd"
    exit 1
}

if (-not (Test-Path ".venv")) {
    Write-Host "První spuštění: připravuji Python a knihovny (několik minut)…"
    uv sync
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

if (-not (Test-Path "web\dist\index.html")) {
    if (Install-Tool "npm" "Node.js (sestaví webovou stránku aplikace, stačí jednou)" "OpenJS.NodeJS.LTS" "https://nodejs.org") {
        Write-Host "Sestavuji webové rozhraní (jednou, asi minutu)…"
        Push-Location web
        try {
            if (-not (Test-Path "node_modules")) { npm ci }
            npm run build
        } finally {
            Pop-Location
        }
    } else {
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

Write-Host "Spouštím garmin-routes na $url…"
$server = Start-Process uv -ArgumentList "run", "garmin-routes-web" -NoNewWindow -PassThru
$ready = $false
for ($i = 0; $i -lt 120 -and -not $server.HasExited; $i++) {
    if (Test-Garmin $url) { $ready = $true; break }
    Start-Sleep -Milliseconds 500
}
if ($ready) {
    Write-Host "Běží: $url" -ForegroundColor Green
    Write-Host "Toto okno nezavírej, dokud aplikaci používáš. Ukončíš ji současným stisknutím Ctrl a C."
    Write-Host "Mapa státu se stáhne při prvním generování (jednou, kolem 20 minut); postup ukáže stránka."
    if (-not $NoBrowser) { Start-Process $url }
} elseif ($server.HasExited) {
    Write-Host "Server se nespustil, podrobnosti jsou výše." -ForegroundColor Red
    exit 1
}
Wait-Process -Id $server.Id
