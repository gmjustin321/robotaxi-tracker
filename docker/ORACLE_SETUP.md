# Moving the robotaxi tracker to Oracle's free server

Everything runs in four containers on one server: **db** (Postgres), **collector**, **dbt** and **map**.
Your PC only packs things up once. Commands marked **PC** go in PowerShell on your computer, **server**
in the SSH window. `<IP>` is the server's public IP address from the Oracle console.

## 1. Create the server (Oracle console, once)

1. Sign up for **Oracle Cloud Free Tier**. It asks for a card to check identity; Always Free resources
   aren't charged. Your **home region** can't be changed later: pick one near Texas if offered.
2. **PC**: make an SSH key for the server:
   `ssh-keygen -t ed25519 -f $HOME\.ssh\oracle_camprobe`
3. Console → Compute → Instances → **Create instance**:
   - Shape: **Ampere VM.Standard.A1.Flex**, as many OCPUs / GB as Always Free allows (at least 2 / 12)
   - Image: **Canonical Ubuntu 24.04** (the aarch64 build that appears for the Ampere shape)
   - Networking: new virtual cloud network with a **public subnet**, **assign a public IPv4 address**
   - SSH keys: upload `C:\Users\<you>\.ssh\oracle_camprobe.pub`
   - Boot volume: **100 GB** (Always Free includes 200 GB in total)

   "Out of capacity" is common for free Ampere servers: try another availability domain, or again later.
4. **PC**: connect: `ssh -i $HOME\.ssh\oracle_camprobe ubuntu@<IP>`
5. **server**: install Docker, then log out and back in:
   `sudo apt update && sudo apt install -y docker.io docker-compose-v2 && sudo usermod -aG docker ubuntu`

## 2. Build it (server, about 15-25 minutes)

**PC**: `powershell -ExecutionPolicy Bypass -File C:\Users\gmjus\camprobe\docker\package_for_server.ps1`
then `scp -i $HOME\.ssh\oracle_camprobe D:\camprobe_data\export\camprobe-code.tar.gz ubuntu@<IP>:~`

**server**:
```
mkdir -p camprobe && tar -xzf camprobe-code.tar.gz -C camprobe && cd camprobe
cp .env.example .env && sed -i "s/^PGPASSWORD=.*/PGPASSWORD=$(openssl rand -hex 24)/" .env
docker compose build
```

## 3. Switch over (about 30 minutes without collecting)

1. **PC**: stop collecting here, so the cameras aren't polled twice:
   ```
   Disable-ScheduledTask -TaskName "camprobe collector"; Disable-ScheduledTask -TaskName "camprobe dbt build"
   powershell -ExecutionPolicy Bypass -File C:\Users\gmjus\camprobe\stop_collector.ps1; Stop-ScheduledTask -TaskName "camprobe dbt build"
   ```
2. **PC**: pack a fresh copy of the database (add `-Images` to bring the saved photos too, several GB) and send it:
   `powershell -ExecutionPolicy Bypass -File C:\Users\gmjus\camprobe\docker\package_for_server.ps1`
   `scp -i $HOME\.ssh\oracle_camprobe D:\camprobe_data\export\camprobe.dump ubuntu@<IP>:~`
3. **server**: load it: `sh docker/import_data.sh ~/camprobe.dump` (add `~/images.tar.gz` if you sent images)
4. **server**: measure how fast the server is, on 50 Austin cameras:
   `docker compose run --rm collector python -E collector.py run --once --only ATX- --limit 50`
   The cycle line ends with the seconds it took. A full Austin cycle takes about that × 8 (386 cameras).
   Austin's cameras take a new picture every 5 minutes, so `CAMPROBE_INTERVAL=150` (2.5 min) catches every one:
   unchanged pictures are skipped cheaply. That needs about 4 cores; on 2 cores use 600 (10 min, every second picture).
5. **server**: start everything: `docker compose up -d`, then check: `docker compose ps` and
   `docker compose logs --tail 20 collector`

## 4. Look at the map

The map is private by default (`MAP_BIND=127.0.0.1`). Open it through an SSH tunnel:
**PC**: `ssh -i $HOME\.ssh\oracle_camprobe -L 8791:localhost:8780 ubuntu@<IP>` → http://localhost:8791

To label crops there, set `CAMPROBE_READ_ONLY=0` in `.env` and run `docker compose up -d map`. Keep it
private while labeling is on.

**Making it public** (only when you decide to): in `.env` set `MAP_BIND=0.0.0.0` and `CAMPROBE_READ_ONLY=1`,
run `docker compose up -d map`, and in the Oracle console add an ingress rule to the subnet's security list
for TCP port 8780 from 0.0.0.0/0. The map is then at `http://<IP>:8780`. If it doesn't load, also run
`sudo iptables -I INPUT 6 -p tcp --dport 8780 -j ACCEPT && sudo netfilter-persistent save`.

## Everyday commands (server, in ~/camprobe)

| What | Command |
|---|---|
| Status | `docker compose ps` |
| Collector log | `docker compose logs -f --tail 50 collector` |
| Restart all | `docker compose restart` |
| Update code | copy a new camprobe-code.tar.gz, unpack it over the folder, `docker compose up -d --build` |
| Back up the database | `docker compose exec -T db pg_dump -U postgres -Fc camprobe > ~/backup.dump` |
| Disk space | `df -h /` (with the daily cleanup, images level off around 7-10 GB) |
| What the cleanup would delete | `docker compose exec collector python -E collector.py cleanup --dry-run` |
| Last cleanups | `docker compose logs collector | grep cleanup` |
| Claude labeling | add `ANTHROPIC_API_KEY=...` to `.env` yourself, then `docker compose run --rm -e ANTHROPIC_API_KEY collector python -E llm_label.py --min 0.8 --limit 100 --max-dollars 1` |

Everything restarts by itself after a crash or a server reboot (`restart: unless-stopped`).
Old raw images and rows are deleted once a day (retention settings in `.env`; rules in COLLECTOR.md), so the
free 47 GB disk doesn't fill up. Summaries, labels and robotaxi sightings are kept forever.
To go back to your PC: `Enable-ScheduledTask` both tasks and `Start-ScheduledTask` them.

## 5. Make the map public (Caddy + free HTTPS)

Live at https://robotaxi-austin-pings.duckdns.org since Dec 25, 2026. What it took:

1. **DuckDNS** (duckdns.org, you sign in): make a subdomain and set its **current ip** to the server's public IP.
   Never share the DuckDNS token; it isn't needed, because the server's IP doesn't change.
2. **Oracle security list** (console → Networking → your VCN → Default Security List → Security rules →
   Add Ingress Rules): source `0.0.0.0/0`, TCP, destination ports `80,443`.
3. **Server firewall**: allow 80 and 443 (Oracle's Ubuntu image allows only 22), live and in `/etc/iptables/rules.v4`.
4. **`.env`**: `COMPOSE_PROFILES=public`, `SITE_DOMAIN=<name>.duckdns.org`, `MAP_DB_USER=camprobe_map`,
   `MAP_DB_PASSWORD=<openssl rand -hex 24>`; then `sh docker/create_map_user.sh` and `docker compose up -d`.

How it's protected:
- Only Caddy faces the internet (ports 80/443). It gets and renews the certificate itself, redirects http to
  https, adds security headers, and refuses the labeling paths. The map (8780) and Postgres (5432) are closed outside.
- The map connects as `camprobe_map`, which can only read.
- Public mode (`CAMPROBE_READ_ONLY=1`): only the time ranges and cutoffs the page offers, answers cached for 60 s,
  generic errors, and photos limited to robotaxi sightings and camera snapshots (ordinary-car crops stay private).

To take it offline again: remove `COMPOSE_PROFILES=public` from `.env`, then `docker compose stop caddy`.

## Visits to the public map

Caddy keeps an access log at `/data/logs/access.log` inside its container (5 x 10 MB, oldest dropped).
Visitor IPs are cut to their first half before saving (IPv4 /16, IPv6 /32) and cookies are never logged,
so no one can be identified. For daily page views, visitors, map API calls and bot hits:

```bash
cd ~/camprobe && bash docker/visits.sh
```

A "visitor" is a masked IP plus browser, so people on the same network may count as one.
Bots, crawlers and scripts (curl, python and similar) are counted separately. Logging started Dec 29, 2026.