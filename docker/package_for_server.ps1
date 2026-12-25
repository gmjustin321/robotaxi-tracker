# Packs everything the cloud server needs into D:\camprobe_data\export:
#   camprobe-code.tar.gz   the code, models and container files (about 600 MB)
#   camprobe.dump          the database: cameras, frames, detections, your labels, Census blocks (about 300 MB)
#   images.tar.gz          only with -Images: the saved crops and frames (several GB), for photos on the map
# dbt's tables are left out: the server rebuilds them within a few minutes.
param([switch]$Images)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$out = "D:\camprobe_data\export"
New-Item -ItemType Directory -Force $out | Out-Null

Write-Host "1/3 code and models"
tar -czf "$out\camprobe-code.tar.gz" -C $root --exclude=.venv --exclude=.venv-dbt --exclude=__pycache__ `
    --exclude=*.jpg --exclude=*.png --exclude=retrain_cache.npz --exclude=dbt/target --exclude=dbt/logs --exclude=.env `
    Dockerfile Dockerfile.dbt docker-compose.yml .dockerignore .env.example requirements-docker.txt docker `
    collector.py llm_label.py accuracy_test.py retrain.py load_census.py yolo11s.pt probe.npz cybercab_probe.npz `
    brand_probe.npz weights app dbt COLLECTOR.md

Write-Host "2/3 database"
$env:PGPASSWORD = [Environment]::GetEnvironmentVariable("PGPASSWORD", "User")
& "C:\Program Files\PostgreSQL\19\bin\pg_dump.exe" -h localhost -U postgres -d camprobe -Fc `
    --exclude-schema "analytics*" -f "$out\camprobe.dump"

if ($Images) {
    Write-Host "3/3 images (this takes a while)"
    tar -czf "$out\images.tar.gz" -C D:\camprobe_data crops frames
} else { Write-Host "3/3 images skipped (add -Images to include them)" }

Get-ChildItem $out | ForEach-Object { "{0,-22} {1,8:N0} MB" -f $_.Name, ($_.Length / 1MB) }
