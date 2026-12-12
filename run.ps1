# Start RentRight on Windows. Phones on the same Wi-Fi can open the address it prints.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv)) { python -m venv .venv }
. .\.venv\Scripts\Activate.ps1
pip install -q -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host "Created .env - set OLLAMA_MODEL in it, then run again."; exit 1 }
python -m pipeline.warmup
if ($LASTEXITCODE -ne 0) { Write-Host "Fix the problem above (is Ollama running? is the model pulled?)"; exit 1 }
python -m api.main
