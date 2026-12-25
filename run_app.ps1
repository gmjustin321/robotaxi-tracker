# Starts the robotaxi map app at http://127.0.0.1:8780 (Ctrl+C or close the window to stop).
# (Port 8780: 8765 is the trading terminal's.)
$env:CAMPROBE_DATA = "D:\camprobe_data"
Set-Location (Join-Path $PSScriptRoot "app")
Start-Process "http://127.0.0.1:8780"
& (Join-Path $PSScriptRoot ".venv\Scripts\python.exe") -E -P server.py
