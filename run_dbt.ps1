# Runs dbt against the camprobe database: checks the collector is fresh, then rebuilds and tests every model.
# Usage:  powershell -ExecutionPolicy Bypass -File C:\Users\gmjus\camprobe\run_dbt.ps1            (freshness + build)
#         powershell -ExecutionPolicy Bypass -File C:\Users\gmjus\camprobe\run_dbt.ps1 docs        (open the docs site)
#         powershell -ExecutionPolicy Bypass -File C:\Users\gmjus\camprobe\run_dbt.ps1 <any dbt args>
$ErrorActionPreference = "Continue"
$root = "C:\Users\gmjus\camprobe"
$env:PGPASSWORD = [Environment]::GetEnvironmentVariable("PGPASSWORD", "User")
$env:DBT_PROFILES_DIR = "$root\dbt"
$env:DBT_SEND_ANONYMOUS_USAGE_STATS = "false"
$dbt = "$root\.venv-dbt\Scripts\dbt.exe"
Set-Location "$root\dbt"
if ($args.Count -eq 0) {
    & $dbt source freshness
    & $dbt build
    exit $LASTEXITCODE
} elseif ($args.Count -eq 1 -and $args[0] -eq "docs") {
    & $dbt docs generate
    & $dbt docs serve --port 8781 --no-browser
} else {
    & $dbt @args
    exit $LASTEXITCODE
}
