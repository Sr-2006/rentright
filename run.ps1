# Start RentRight on Windows. Phones on the same Wi-Fi can open the address or QR printed below.
$ErrorActionPreference = "Stop"
$root = "$PSScriptRoot"
Set-Location "$root"

$venvDir = Join-Path "$root" ".venv"
$venvPy = Join-Path "$venvDir" "Scripts\python.exe"
$venvPip = Join-Path "$venvDir" "Scripts\pip.exe"
$reqFile = Join-Path "$root" "requirements.txt"
$hashFile = Join-Path "$venvDir" ".requirements.sha256"
$envFile = Join-Path "$root" ".env"
$envExample = Join-Path "$root" ".env.example"

if (-not (Test-Path "$venvDir")) {
    python -m venv "$venvDir"
}

$curHash = (Get-FileHash -Path "$reqFile" -Algorithm SHA256).Hash
$prevHash = if (Test-Path "$hashFile") { (Get-Content -Path "$hashFile" -Raw).Trim() } else { "" }
if ($curHash -ne $prevHash) {
    & "$venvPy" -m pip install -q -r "$reqFile"
    Set-Content -Path "$hashFile" -Value "$curHash" -Encoding UTF8
}

if (-not (Test-Path "$envFile") -and (Test-Path "$envExample")) {
    Copy-Item "$envExample" "$envFile"
    Write-Host "Created .env from .env.example (edit OLLAMA_MODEL or leave defaults for degraded mode)."
}

& "$venvPy" -m pipeline.doctor
if ($LASTEXITCODE -ne 0) {
    Write-Host "A required blocker failed above. Fix it and run run.ps1 again."
    exit 1
}

& "$venvPy" -m pipeline.warmup
if ($LASTEXITCODE -ne 0) {
    Write-Host "Ollama is not reachable or the model is not pulled."
    Write-Host "Install Ollama from https://ollama.com/download and run: ollama pull qwen2.5:7b-instruct"
    Write-Host "Continuing in degraded offline mode (deterministic checks active; AI features limited)."
}

$port = if ($env:PORT) { $env:PORT } else { "8000" }
$localUrl = "http://127.0.0.1:$port"
$lanIp = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
    Select-Object -First 1 -ExpandProperty IPAddress)
$phoneUrl = if ($lanIp) { "http://${lanIp}:$port" } else { $localUrl }

Write-Host "Laptop URL : $localUrl"
Write-Host "Phone URL  : $phoneUrl"
& "$venvPy" -c "import sys; url=sys.argv[1]; print('[Phone QR URL]', url)" "$phoneUrl"

Start-Process "$localUrl"
& "$venvPy" -m api.main
