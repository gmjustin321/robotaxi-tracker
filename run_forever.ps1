# Keeps the camprobe collector running: starts it, and if it ever exits, waits a minute and starts it again.
# Started by the Windows scheduled task "camprobe collector" (see COLLECTOR.md). Output goes to D:\camprobe_data\logs.
$ErrorActionPreference = "Continue"
$py   = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$logs = "D:\camprobe_data\logs"
$env:CAMPROBE_DATA = "D:\camprobe_data"
Set-Location $PSScriptRoot

function Get-OtherCollector {
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.CommandLine -match 'collector\.py"? run' }
}

while ($true) {
    if (-not (Test-Path $logs)) { New-Item -ItemType Directory -Force $logs | Out-Null }
    $log = Join-Path $logs ("collector-{0}.log" -f (Get-Date -Format "yyyy-MM-dd"))
    $other = Get-OtherCollector
    if ($other) {
        # Another copy is already running (for example one started by hand); don't collect twice.
        "{0}  another collector is running (process {1}); checking again in 5 minutes" -f (Get-Date -Format s), ($other.ProcessId -join ',') | Add-Content $log
        Start-Sleep 300
        continue
    }
    "{0}  starting collector" -f (Get-Date -Format s) | Add-Content $log
    cmd /c "`"$py`" -E -P -u -X utf8 collector.py run >> `"$log`" 2>&1"
    "{0}  collector exited with code {1}; restarting in 60 seconds" -f (Get-Date -Format s), $LASTEXITCODE | Add-Content $log
    Start-Sleep 60
}
