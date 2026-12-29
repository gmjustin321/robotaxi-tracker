"""Daily visits to the public map, from Caddy's masked access log.

Run on the server:  bash docker/visits.sh   (or pipe the log files into this script)
Counts page loads of "/" (status 200), visitors as masked IP + browser,
and leaves out obvious bots, crawlers and scripts.
"""
import json, sys, re, collections, datetime

BOT = re.compile(r"bot|crawl|spider|slurp|curl|wget|python|go-http|httpx|java/|okhttp|"
                 r"headless|scan|preview|facebookexternalhit|monitor|uptime|zgrab|masscan", re.I)
TZ = datetime.timezone(datetime.timedelta(hours=-6))   # Austin (CST)

views = collections.Counter(); people = collections.defaultdict(set)
api = collections.Counter(); bots = collections.Counter(); refs = collections.Counter()
for line in sys.stdin:
    try:
        e = json.loads(line)
    except ValueError:
        continue
    r = e.get("request") or {}
    if r.get("method") != "GET":
        continue
    ua = " ".join((r.get("headers") or {}).get("User-Agent") or [""])
    day = datetime.datetime.fromtimestamp(e.get("ts", 0), TZ).strftime("%Y-%m-%d")
    uri = r.get("uri", "")
    if uri.split("?")[0] != "/" or e.get("status") != 200:
        if uri.startswith("/api/") and not BOT.search(ua):
            api[day] += 1
        continue
    if not ua or BOT.search(ua):
        bots[day] += 1
        continue
    views[day] += 1
    people[day].add((r.get("client_ip") or r.get("remote_ip"), ua))
    ref = " ".join((r.get("headers") or {}).get("Referer") or [""])
    host = re.sub(r"^https?://([^/]+).*", r"\1", ref) if ref else "(direct)"
    if "robotaxi-austin-pings" not in host:
        refs[host] += 1

days = sorted(set(views) | set(bots) | set(api))
if not days:
    print("No visits logged yet."); sys.exit()
print(f"{'day (Austin)':<13} {'page views':>10} {'visitors':>9} {'map API calls':>14} {'bot hits':>9}")
for d in days:
    print(f"{d:<13} {views[d]:>10} {len(people[d]):>9} {api[d]:>14} {bots[d]:>9}")
allp = set().union(*people.values()) if people else set()
print(f"{'total':<13} {sum(views.values()):>10} {len(allp):>9} {sum(api.values()):>14} {sum(bots.values()):>9}")
if refs:
    print("\nWhere visitors came from:")
    for h, n in refs.most_common(10):
        print(f"  {h:<40} {n}")
