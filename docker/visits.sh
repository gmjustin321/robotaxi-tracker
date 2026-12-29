#!/usr/bin/env bash
# Daily visits to the public map. Run from ~/camprobe on the server.
cd "$(dirname "$0")/.." && docker compose exec -T caddy sh -c 'cat /data/logs/access*.log 2>/dev/null' | python3 docker/visits.py
