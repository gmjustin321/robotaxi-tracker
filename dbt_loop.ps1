# Keeps the dbt tables current for the map. Started by the Windows scheduled task "camprobe dbt build".
#  - every 2 minutes: rebuilds the two tables the map reads (fct_robotaxi_sightings, fct_robotaxi_passes)
#  - every hour: checks the collector is fresh, then rebuilds and tests everything (dbt build)
# Logs a short line per run to D:\camprobe_data\logs\dbt-<date>.log.
$ErrorActionPreference = "Continue"
$root = $PSScriptRoot
$logs = "D:\camprobe_data\logs"
$env:PGPASSWORD = [Environment]::GetEnvironmentVariable("PGPASSWORD", "User")
$env:DBT_PROFILES_DIR = "$root\dbt"
$env:DBT_SEND_ANONYMOUS_USAGE_STATS = "false"
$dbt = "$root\.venv-dbt\Scripts\dbt.exe"
Set-Location "$root\dbt"
$lastFull = [datetime]::MinValue

function Write-Run($what, $lines) {
    if (-not (Test-Path $logs)) { New-Item -ItemType Directory -Force $logs | Out-Null }
    $log = Join-Path $logs ("dbt-{0}.log" -f (Get-Date -Format "yyyy-MM-dd"))
    $keep = $lines | Where-Object { $_ -match 'Done\.|ERROR|FAIL|WARN |Got \d+ results|freshness of' }
    ("{0}  {1}" -f (Get-Date -Format s), $what) | Add-Content $log
    $keep | ForEach-Object { "    $_" } | Add-Content $log
}

while ($true) {
    if ((Get-Date) - $lastFull -ge [timespan]::FromMinutes(60)) {
        $out = (& $dbt source freshness 2>&1) + (& $dbt build 2>&1)
        Write-Run "hourly: freshness + build + tests" $out
        $lastFull = Get-Date
    } else {
        $out = & $dbt run --select fct_robotaxi_sightings fct_robotaxi_passes 2>&1
        Write-Run "refresh: sightings + passes" $out
    }
    Start-Sleep 120
}
