# Runs the camprobe collector with its own Python environment (.venv in this folder).
# Usage:  powershell -ExecutionPolicy Bypass -File .\run_collector.ps1 init | cameras | run | stats
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "Python environment missing. Create it with:"
    Write-Host "  python -m venv .venv; .venv\Scripts\python.exe -m pip install -r requirements.txt"
    exit 1
}
$env:CAMPROBE_DATA = "D:\camprobe_data"   # crops and frames go on the D: drive
Set-Location $PSScriptRoot
& $py -E -P collector.py @args
