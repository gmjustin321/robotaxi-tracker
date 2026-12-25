"""LLM labeling layer: Claude looks at each saved crop and labels it, with a confidence.

  .venv\\Scripts\\python.exe -E -P llm_label.py --limit 30            label up to 30 crops (a test)
  .venv\\Scripts\\python.exe -E -P llm_label.py --limit 2000 --max-dollars 25

Which crops: saved crops with no human label and no LLM label yet, whose robotaxi score
(the higher of the roof-sensor and Cybercab scores) is at least --min (default 0.8), highest first.

Each answer is stored on the detection: llm_label (waymo / zoox / cybercab / other_robotaxi /
not_robotaxi / cant_tell), llm_kind (waymo / zoox / cybercab / other, for robotaxis), llm_conf (0-100,
the model's own estimate that its label is right), llm_reason, llm_model, llm_at.
The map trusts llm_conf >= 95 (see app/server.py LLM_CONF); everything below goes to the labeling page.
A human label always wins over the LLM's.

Needs Claude API credentials: ANTHROPIC_API_KEY in the Windows user environment (or an `ant auth login`
profile). Every call is billed to that account; the script prints the running cost and stops at --max-dollars.
"""
import argparse, base64, io, json, os, sys, threading, time
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import collector  # noqa: E402  (database connection and data folder)

MODEL = "claude-opus-5-5"
PRICE_IN, PRICE_OUT = 4.00 / 1e6, 20.00 / 1e6      # $ per token, Claude Opus 5.5 (Dec 2026)
COLS = ["llm_label text", "llm_kind text", "llm_conf real", "llm_reason text", "llm_model text", "llm_at timestamptz"]
KIND = {"waymo": "waymo", "zoox": "zoox", "cybercab": "cybercab", "other_robotaxi": "other"}

SYSTEM = """You label vehicle crops cut from public traffic-camera images in Austin, San Francisco and Los Angeles.
Each crop shows one vehicle that an automatic detector flagged as a possible robotaxi. Decide what it is.

Labels:
- waymo: Waymo robotaxi. Usually a white Jaguar I-Pace SUV, a Hyundai Ioniq 5, or a Zeekr/Ojai boxy van, with a
  large spinning sensor dome on the roof, smaller sensor pods on the front fenders and roof corners, often a
  small "waymo" wordmark.
- zoox: Zoox robotaxi. A boxy, symmetrical carriage-like pod with no hood, the same at front and back, sensor
  towers on all four roof corners, usually grey-green/white with dark glass. Also Zoox's Toyota Highlander test
  SUVs with a Zoox sensor rack.
- cybercab: Tesla Cybercab. A small two-door, two-seat coupe with a sloping teardrop roof, no side mirrors,
  a full-width light bar at front and rear, usually gold/champagne. No roof sensors.
- other_robotaxi: clearly a self-driving test or robotaxi vehicle (a roof-mounted sensor dome or lidar rack, extra
  sensor pods) that is not Waymo, Zoox or a Cybercab, e.g. a Hyundai Ioniq 5 with an Avride or Motional sensor kit.
- not_robotaxi: an ordinary vehicle. Includes roof racks, ski boxes, taxi signs, police light bars, delivery vans,
  and Tesla Model Y / Model 3 cars (Tesla's Model Y robotaxis can't be told apart from private ones here).
- cant_tell: too small, dark, blurred or cut off to decide.

Confidence: give the probability, 0 to 100, that your label is correct. Be calibrated: these crops are small and
often at night, so reserve 95 or more for crops where the deciding features are clearly visible. A label that
depends on guessing from a vague shape should be well below 95. For cant_tell, give your confidence that it really
cannot be decided.
Keep the reason to one short sentence naming what you saw."""

SCHEMA = {
    "type": "object",
    "properties": {
        "label": {"type": "string", "enum": ["waymo", "zoox", "cybercab", "other_robotaxi", "not_robotaxi", "cant_tell"]},
        "confidence": {"type": "integer", "description": "0 to 100"},
        "reason": {"type": "string"},
    },
    "required": ["label", "confidence", "reason"],
    "additionalProperties": False,
}


def add_columns(db):
    for col in COLS:
        db.q(f"ALTER TABLE detections ADD COLUMN IF NOT EXISTS {col}")
    db.conn.commit()


def image_b64(path):
    """The crop as JPEG, enlarged so its short side is at least 256 px (it adds no detail, but small images
    are easier for the model to look at)."""
    from PIL import Image
    im = Image.open(path).convert("RGB")
    short = min(im.size)
    if short < 256:
        s = 256 / short
        im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    buf = io.BytesIO(); im.save(buf, "JPEG", quality=92)
    return base64.standard_b64encode(buf.getvalue()).decode()


def ask(client, row):
    det, path, cam, street, local, night, box_w = row
    context = (f"Camera {cam} ({street or 'street unknown'}), local time {local:%a %I:%M %p} "
               f"({'night' if night else 'daytime'}). The vehicle is {box_w} px wide in the original camera image.")
    r = client.beta.messages.create(
        model=MODEL, max_tokens=4000, system=SYSTEM,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",   # a declined request is re-run on a fallback model
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": image_b64(path)}},
            {"type": "text", "text": context + " What is it?"}]}])
    cost = r.usage.input_tokens * PRICE_IN + r.usage.output_tokens * PRICE_OUT
    if r.stop_reason in ("refusal", "max_tokens"):
        return det, None, cost, r.stop_reason, r.model
    text = next(b.text for b in r.content if b.type == "text")
    out = json.loads(text)
    if out.get("label") not in SCHEMA["properties"]["label"]["enum"] or not isinstance(out.get("confidence"), int):
        return det, None, cost, "bad output", r.model
    out["confidence"] = max(0, min(100, out["confidence"]))
    return det, out, cost, r.stop_reason, r.model


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=30, help="most crops to label in this run (default 30)")
    ap.add_argument("--min", type=float, default=0.8, help="only crops whose robotaxi score is at least this")
    ap.add_argument("--max", type=float, default=None, help="only crops whose robotaxi score is below this")
    ap.add_argument("--when", choices=("all", "night", "day"), default="all", help="night = 6 pm to 7 am at the camera")
    ap.add_argument("--order", choices=("score", "random"), default="score", help="highest score first, or a random sample")
    ap.add_argument("--max-dollars", type=float, default=5.0, help="stop once the estimated cost reaches this")
    ap.add_argument("--workers", type=int, default=4, help="requests at once")
    ap.add_argument("--ids", default=None, help="a JSON file with an \"ids\" list (e.g. accuracy_sample.json): "
                    "label only those crops, in random order; --min/--max/--when/--limit are ignored")
    a = ap.parse_args()

    import anthropic
    db = collector.DB()
    add_columns(db)
    score = "greatest(d.av_score, coalesce(d.cybercab_score, 0))"
    local = ("(d.captured_at AT TIME ZONE CASE WHEN c.city = 'Austin' THEN 'America/Chicago' "
             "ELSE 'America/Los_Angeles' END)")
    night = f"(extract(hour FROM {local}) >= 18 OR extract(hour FROM {local}) < 7)"
    where, args = f"d.crop_path IS NOT NULL AND d.label IS NULL AND d.llm_label IS NULL AND {score} >= %s", [a.min]
    if a.max is not None:
        where += f" AND {score} < %s"; args.append(a.max)
    if a.when != "all":
        where += f" AND {'' if a.when == 'night' else 'NOT '}{night}"
    order = "random()" if a.order == "random" else f"{score} DESC"
    if a.ids:
        ids = json.load(open(a.ids))["ids"]
        where, args = "d.crop_path IS NOT NULL AND d.label IS NULL AND d.llm_label IS NULL AND d.id = ANY(%s)", [ids]
        order, a.limit, a.min = "random()", len(ids), 0.0
    rows = db.q(f"SELECT d.id, d.crop_path, d.camera_id, c.street, {local}, {night}, d.box_w "
                f"FROM detections d JOIN cameras c ON c.id = d.camera_id "
                f"WHERE {where} ORDER BY {order} LIMIT %s", args + [a.limit]).fetchall()
    rows = [(r[0], os.path.join(collector.DATA, r[1]), *r[2:]) for r in rows if os.path.exists(os.path.join(collector.DATA, r[1]))]
    print(f"{len(rows)} crops to label with {MODEL} (score >= {a.min}); stopping at ${a.max_dollars:.2f}", flush=True)
    if not rows:
        return
    client = anthropic.Anthropic(max_retries=4)
    spent, done, counts, lock, stop = 0.0, 0, {}, threading.Lock(), threading.Event()

    def work(row):
        if stop.is_set():
            return None
        return ask(client, row)

    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        futs = [pool.submit(work, r) for r in rows]
        for f in as_completed(futs):
            try:
                res = f.result()
            except anthropic.AuthenticationError:
                stop.set(); sys.exit("No valid Claude API credentials: set ANTHROPIC_API_KEY (see COLLECTOR.md).")
            except anthropic.BadRequestError as e:   # the request itself is wrong: every other one would fail too
                stop.set(); [x.cancel() for x in futs]; sys.exit(f"Request rejected, stopping: {e.message}")
            except anthropic.APIStatusError as e:
                print(f"  API error {e.status_code}: {e.message}", flush=True); continue
            except Exception as e:
                print(f"  error: {e!r}", flush=True); continue
            if res is None:
                continue
            det, out, cost, why, served = res
            with lock:
                spent += cost; done += 1
                if out:
                    db.q("UPDATE detections SET llm_label=%s, llm_kind=%s, llm_conf=%s, llm_reason=%s, llm_model=%s, "
                         "llm_at=now() WHERE id=%s",
                         (out["label"], KIND.get(out["label"]), out["confidence"], out["reason"][:300], served, det))
                    db.conn.commit()
                    k = out["label"] + (" (95+)" if out["confidence"] >= 95 else "")
                    counts[k] = counts.get(k, 0) + 1
                else:
                    print(f"  detection {det}: no label ({why})", flush=True)
                if done % 10 == 0 or done == len(rows):
                    print(f"  {done}/{len(rows)} labeled, about ${spent:.2f} so far", flush=True)
                if spent >= a.max_dollars and not stop.is_set():
                    stop.set(); print(f"  reached ${a.max_dollars:.2f}; stopping", flush=True)
                    for x in futs:
                        x.cancel()
    print(f"done: {done} crops, about ${spent:.2f} (${spent / max(done, 1):.4f} a crop)")
    for k, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {n:5d}  {k}")


if __name__ == "__main__":
    main()
