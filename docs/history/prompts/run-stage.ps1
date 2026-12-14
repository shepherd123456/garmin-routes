<#
Spusti Aider pro jednu fazi. Priklad:
  powershell -ExecutionPolicy Bypass -File .\prompts\run-stage.ps1 -Stage 01-width-backend
Aider dostane soubor prompts\<faze>.md jako kontext jen pro cteni a seznam souboru k uprave.
Po jedne odpovedi skonci. Na "Create new file?" odpovidej Y. Pri chybe 429 (limit) dej Ctrl+C.
#>
param(
  [Parameter(Mandatory = $true)][string]$Stage,
  [string]$Model = "gemini/gemini-4-hydrogen",
  [string]$WeakModel = "gemini/gemini-3.8-flash",
  [switch]$Interactive
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

$api = "src/garmin_routes/api"
$web = "web/src"
$S = @{
  "01-width-backend"   = @{ edit = @("src/garmin_routes/config.py", "src/garmin_routes/extract.py", "src/garmin_routes/loops.py", "src/garmin_routes/osm.py", "src/garmin_routes/loops_cli.py", "$api/schemas.py", "$api/worker.py", "tests/test_loops.py", "tests/test_api_jobs.py"); read = @() }
  "02-width-frontend"  = @{ edit = @("$web/pages/Generate/index.tsx", "$web/pages/Generate/schema.ts", "$web/pages/Generate/components/RouteParametersFields.tsx", "$web/pages/Generate/GeneratePage.test.tsx", "$web/lib/copy.ts", "$web/pages/Results/components/SelectedRouteBar.tsx", "$web/pages/Results/components/RoutesTable.tsx", "$web/pages/Results/index.tsx"); read = @("$web/lib/api-types.ts") }
  "03-smooth-backend"  = @{ edit = @("src/garmin_routes/loops.py", "src/garmin_routes/geometry.py", "src/garmin_routes/config.py", "src/garmin_routes/loops_cli.py", "$api/schemas.py", "$api/worker.py", "tests/test_loops.py"); read = @() }
  "04-smooth-frontend" = @{ edit = @("$web/pages/Generate/index.tsx", "$web/pages/Generate/schema.ts", "$web/pages/Generate/components/RouteParametersFields.tsx", "$web/pages/Generate/GeneratePage.test.tsx", "$web/pages/Results/components/SelectedRouteBar.tsx", "$web/pages/Results/components/RoutesTable.tsx"); read = @("$web/lib/api-types.ts") }
  "05-tools"           = @{ edit = @("pyproject.toml", "README.md", ".gitignore"); read = @() }
  "06-learn-analysis"  = @{ edit = @("pyproject.toml", "$api/app.py", "$api/settings.py", "src/garmin_routes/tools/cli.py"); read = @("$api/storage.py", "src/garmin_routes/models.py", "src/garmin_routes/osm.py") }
  "07-registry-naming" = @{ edit = @("$api/storage.py", "$api/worker.py", "$api/routers/jobs.py", "$api/schemas.py", "src/garmin_routes/gpx.py", "src/garmin_routes/extract.py", "src/garmin_routes/osm.py", "src/garmin_routes/learning/store.py", "tests/test_api_jobs.py"); read = @("src/garmin_routes/learning/analysis.py") }
  "08-upload-matching" = @{ edit = @("src/garmin_routes/learning/importer.py", "src/garmin_routes/learning/store.py", "$api/routers/runs.py", "$api/run_schemas.py", "$api/worker.py", "$api/app.py", "tests/test_learning.py", "pyproject.toml"); read = @("src/garmin_routes/learning/analysis.py", "src/garmin_routes/learning/models.py", "tests/learning_support.py") }
  "09-learn-planner"   = @{ edit = @("src/garmin_routes/loops.py", "src/garmin_routes/config.py", "src/garmin_routes/loops_cli.py", "$api/schemas.py", "$api/worker.py", "tests/test_loops.py"); read = @("src/garmin_routes/learning/store.py", "src/garmin_routes/learning/events.py", "src/garmin_routes/learning/metrics.py") }
  "10-frontend-flow"   = @{ edit = @("$web/App.tsx", "$web/pages/Layout/index.tsx", "$web/lib/api.ts", "$web/lib/queries.ts", "$web/stores/ui.ts", "$web/pages/Generate/schema.ts", "$web/pages/Results/components/SelectedRouteBar.tsx", "$web/pages/Results/index.tsx"); read = @("$web/lib/api-types.ts") }
  "10b-beginner-guide" = @{ edit = @("$web/App.tsx", "$web/pages/Layout/index.tsx", "$web/lib/copy.ts", "$web/stores/ui.ts", "$web/pages/Upload/index.tsx", "$web/pages/Routes/index.tsx", "$web/pages/Generate/index.tsx"); read = @("$web/lib/api-types.ts") }
  "13-launcher"        = @{ edit = @("README.md", ".gitignore"); read = @("$api/main.py", "$api/settings.py", "pyproject.toml") }
  "11-gpx-hints"       = @{ edit = @("src/garmin_routes/gpx.py", "src/garmin_routes/learning/model.py", "README.md"); read = @() }
  "12-public-mode"     = @{ edit = @("$api/app.py", "$api/settings.py", "$api/routers/jobs.py", "$api/routers/geocode.py", "$api/routers/data.py", "$api/runner.py", "src/garmin_routes/geocoding.py", "tests/test_api_jobs.py", "tests/test_api_runner.py", "README.md"); read = @() }
}
if (-not $S.ContainsKey($Stage)) {
  Write-Host "Neznama faze. Dostupne:"; $S.Keys | Sort-Object | ForEach-Object { "  $_" }; exit 1
}
$promptFile = "prompts/$Stage.md"
if (-not (Test-Path $promptFile)) { throw "Chybi $promptFile" }

$edit = @($S[$Stage].edit | Where-Object { Test-Path $_ })
$read = @($S[$Stage].read | Where-Object { Test-Path $_ })
New-Item -ItemType Directory -Force logs | Out-Null

$a = @("--model", $Model, "--edit-format", "diff", "--no-auto-commits",
       "--weak-model", $WeakModel, "--no-suggest-shell-commands",
       "--chat-history-file", "logs/$Stage.log", "--read", $promptFile)
foreach ($r in $read) { $a += @("--read", $r) }
if (-not $Interactive) {
  $a += @("--message", "Implement the TASK described in $promptFile exactly. The file is in your read-only context. Change only what the task needs.")
}
$a += $edit

Write-Host "Faze: $Stage  | model: $Model  | pomocny model: $WeakModel"
Write-Host "K uprave: $($edit.Count) souboru, jen pro cteni: $($read.Count)"
aider @a
Write-Host ""
Write-Host "Hotovo. Zkontroluj zmeny:  git status --short   a   git diff --stat"
