#!/bin/sh
# Creates (or updates) camprobe_map, a database user that can only read, for the public map.
# Run on the server from the camprobe folder: sh docker/create_map_user.sh
set -e
. ./.env
[ -n "$MAP_DB_PASSWORD" ] || { echo "set MAP_DB_PASSWORD in .env first"; exit 1; }
docker compose exec -T db psql -U postgres -d camprobe -v ON_ERROR_STOP=1 -q -v pw="$MAP_DB_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE camprobe_map LOGIN PASSWORD %L', :'pw')
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'camprobe_map') \gexec
SELECT format('ALTER ROLE camprobe_map LOGIN PASSWORD %L', :'pw') \gexec
GRANT CONNECT ON DATABASE camprobe TO camprobe_map;
DO $$ DECLARE s text; BEGIN
  FOR s IN SELECT nspname FROM pg_namespace WHERE nspname = 'public' OR nspname LIKE 'analytics%' LOOP
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO camprobe_map', s);
    EXECUTE format('GRANT SELECT ON ALL TABLES IN SCHEMA %I TO camprobe_map', s);
    -- dbt rebuilds tables every few minutes; new ones get the same read-only access
    EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA %I GRANT SELECT ON TABLES TO camprobe_map', s);
  END LOOP; END $$;
SQL
echo "camprobe_map: read-only access to public and analytics schemas"
