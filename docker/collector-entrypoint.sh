#!/bin/sh
# Start the collector: make sure the database and tables exist, load the camera list the first time,
# then collect forever. Settings come from docker-compose.yml / .env.
set -e
python -E collector.py init
if [ "$(python -E -c 'import collector; print(collector.DB().q("SELECT count(*) FROM cameras").fetchone()[0])')" = "0" ]; then
    echo "first start: loading the camera list and street names (takes a few minutes)"
    python -E collector.py cameras
    python -E collector.py geocode
fi
exec python -E collector.py run --interval "${CAMPROBE_INTERVAL:-180}" ${CAMPROBE_ONLY:+--only "$CAMPROBE_ONLY"}
