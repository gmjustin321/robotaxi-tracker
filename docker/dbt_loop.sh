#!/bin/sh
# Same schedule as dbt_loop.ps1 on Windows: refresh the map's two tables every 2 minutes,
# and check freshness + rebuild + test everything once an hour.
last_full=0
while true; do
    now=$(date +%s)
    if [ $((now - last_full)) -ge 3600 ]; then
        echo "$(date -Is) hourly: freshness + build + tests"
        dbt source freshness 2>&1 | grep -E "Done\.|ERROR|WARN |freshness of" || true
        dbt build 2>&1 | grep -E "Done\.|ERROR|FAIL|WARN " || true
        last_full=$now
    else
        echo "$(date -Is) refresh: sightings + passes"
        dbt run --select fct_robotaxi_sightings fct_robotaxi_passes 2>&1 | grep -E "Done\.|ERROR" || true
    fi
    sleep 120
done
