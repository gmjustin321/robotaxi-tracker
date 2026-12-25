# Stops the camprobe collector started by the scheduled task, until the next logon or until you start it again with:
#   Start-ScheduledTask -TaskName "camprobe collector"
Stop-ScheduledTask -TaskName "camprobe collector" -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
    Where-Object { $_.CommandLine -match 'run_forever\.ps1' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match 'collector\.py"? run' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; "stopped collector process $($_.ProcessId)" }
