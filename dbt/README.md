# camprobe dbt project

Turns the collector's raw tables (`public.cameras`, `public.frames`, `public.detections`) into tested,
ready-to-query tables. One definition of a robotaxi "pass", shared by the map, analysis and reports.

## Layers

| Layer | Schema | Models | Built as |
|---|---|---|---|
| Staging: clean names, local time zone | `analytics_staging` | `stg_cameras`, `stg_frames`, `stg_detections` | views |
| Intermediate: the rules | `analytics_intermediate` | `int_detection_kind` (trust order: your label > Claude at 95%+ > scores) | views |
| Marts: answers | `analytics_marts` | `fct_robotaxi_sightings` and `fct_robotaxi_passes` (one row per sighting / pass, for each of the map's cutoffs 0.8, 0.9, 0.95; the map reads these), `dim_cameras`, `agg_camera_hourly`, `agg_area_daily` (share of traffic), `fct_llm_vs_human` (Claude's accuracy vs your labels) | tables |

The rules' numbers (cutoff 0.9, Claude trust 95, Zoox cut 0.35, 4-minute pass gap, night 18:00-07:00)
are `vars` in `dbt_project.yml`. Override one for a single run to compare, e.g.
`run_dbt.ps1 build --vars "{pass_cutoff: 0.8}"`.

## Tests (run on every build)

- Keys unique and not null; every frame and pass points to a real camera; allowed values for area, label, kind.
- `assert_scores_between_0_and_1`: model scores are probabilities.
- `assert_passes_not_more_than_sightings`: deduplication never adds passes.
- `assert_no_cybercab_passes_outside_austin` (warning): Cybercabs only run in Austin, so this flags false matches.
- Source freshness: warns if the newest frame is over 15 minutes old, errors after 60 (collector stopped).

## Running it

```powershell
powershell -ExecutionPolicy Bypass -File C:\Users\gmjus\camprobe\run_dbt.ps1          # freshness check + build + tests
powershell -ExecutionPolicy Bypass -File C:\Users\gmjus\camprobe\run_dbt.ps1 docs     # docs site with lineage graph, http://127.0.0.1:8781
```

The Windows scheduled task "camprobe dbt build" keeps `dbt_loop.ps1` running (starts at logon, restarted within
5 minutes if it stops). The loop rebuilds `fct_robotaxi_sightings` and `fct_robotaxi_passes` every 2 minutes, so
the map's live "spotted" bubbles stay current, and once an hour runs the freshness check plus a full `dbt build`
with tests. It logs a short line per run to `D:\camprobe_data\logs\dbt-<date>.log`.

The map (`app/server.py`) reads its passes and sightings from these two marts. Its cutoff buttons must be one of
`map_cutoffs` (0.8, 0.9, 0.95). The vehicle filter keeps passes of that company from the all-robotaxi count, so the
per-company numbers always add up to the total. Labels set in the map show in the counts after the next refresh. dbt 1.10 + dbt-postgres 1.9 are installed in `C:\Users\gmjus\camprobe\.venv-dbt`
(the newest dbt couldn't be installed here: one of its parts downloads from GitHub during install and failed a
certificate check). The full rebuild takes about 4 seconds, so every model is rebuilt each run.

Example query: robotaxi share of Austin traffic by hour of day

```sql
SELECT local_hour, sum(passes) AS passes,
       round(100.0 * sum(passes) / sum(moving_vehicles), 2) AS share_pct
FROM analytics_marts.agg_camera_hourly
WHERE area = 'Austin'
GROUP BY local_hour ORDER BY local_hour;
```
