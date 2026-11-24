Balicek pro Garmin Routes
=========================
Rozbal do korene projektu (vznikne slozka prompts\):
  Expand-Archive -Path "$HOME\Downloads\garmin_prompts.zip" -DestinationPath . -Force

Obsah:
  01..12-*.md          prompty pro Aider (kazda faze jeden soubor)
  run-stage.ps1        spusti Aider pro jednu fazi
  fake_run.py          vyrobi falesny odbehnuty zaznam z planovane trasy (test uceni)
  route-focus.patch    zmeny frontendu (vybrana trasa, rozlozeni stranky, km znacky)

Spusteni faze:
  powershell -ExecutionPolicy Bypass -File .\prompts\run-stage.ps1 -Stage 01-width-backend
  (parametr -Interactive nechá Aider otevreny v chatu, -Model zmeni model)
