#!/bin/sh
# Run once on the server, in the camprobe folder, BEFORE the first "docker compose up -d":
#   sh docker/import_data.sh ~/camprobe.dump [~/images.tar.gz]
# Loads your PC's database into the server's Postgres, fixes the Windows-style image paths, and
# (optionally) unpacks the saved images. Then start everything with: docker compose up -d
set -e
dump="$1"; images="$2"
[ -f "$dump" ] || { echo "usage: sh docker/import_data.sh camprobe.dump [images.tar.gz]"; exit 1; }
docker compose up -d --wait db
if [ "$(docker compose exec -T db psql -U postgres -d camprobe -tAc "select to_regclass('public.detections') is not null")" = "t" ]; then
    echo "the server's database already has data: not importing over it"; exit 1
fi
echo "loading the database (a few minutes)"
docker compose exec -T db pg_restore -U postgres -d camprobe --no-owner --exit-on-error < "$dump"
echo "converting image paths to Linux style"
docker compose exec -T db psql -U postgres -d camprobe -q -c \
  "UPDATE detections SET crop_path = replace(crop_path, chr(92), '/') WHERE strpos(crop_path, chr(92)) > 0;
   UPDATE frames SET saved_path = replace(saved_path, chr(92), '/') WHERE strpos(saved_path, chr(92)) > 0;"
if [ -n "$images" ]; then
    echo "unpacking images"
    docker compose run --rm --no-deps -v "$(cd "$(dirname "$images")" && pwd)":/import:ro collector \
        tar -xzf "/import/$(basename "$images")" -C /data
fi
docker compose exec -T db psql -U postgres -d camprobe -tAc \
  "select 'imported: ' || (select count(*) from cameras) || ' cameras, ' || (select count(*) from frames) || ' frames, ' || (select count(*) from detections) || ' detections'"
echo "done. Start everything with: docker compose up -d"
