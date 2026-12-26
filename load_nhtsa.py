"""Load NHTSA's crash reports for self-driving cars (ADS) into Postgres.

Source: NHTSA Standing General Order 2021-01 crash reporting, public CSV files updated on the 15th of each month
(https://www.nhtsa.gov/laws-regulations/standing-general-order-crash-reporting):
  SGO-2021-01_Incident_Reports_ADS.csv                     reports under the current (third amended) order
  Archive-2021-2025/SGO-2021-01_Incident_Reports_ADS.csv   reports under the earlier orders, 2021-2025

Each crash can have several reports (updates, and one per company involved). This keeps the latest version of each
report; dbt (stg_nhtsa_ads_crashes) turns them into one row per crash.

Left out on purpose: VIN, serial number, street address, coordinates, and the investigating officer's name, phone and
email (NHTSA redacts most of these anyway). Incident dates are month-level in the public files.

  python load_nhtsa.py                 download the latest files, then load (re-run safely: it replaces the table)
  python load_nhtsa.py --no-download   load files already in <data>/nhtsa
"""
import csv, datetime as dt, os, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collector

BASE = "https://static.nhtsa.gov/odi/ffdd/sgo-2021-01/"
FILES = {"current": "SGO-2021-01_Incident_Reports_ADS.csv",
         "archive": "Archive-2021-2025/SGO-2021-01_Incident_Reports_ADS.csv"}
DIR = os.path.join(collector.DATA, "nhtsa")

# table column -> CSV column (same name in both files unless noted)
COLS = {
    "report_id": "Report ID",
    "report_version": "Report Version",
    "reporting_entity": "Reporting Entity",
    "operating_entity": "Operating Entity",
    "report_type": "Report Type",
    "make": "Make",
    "model": "Model",
    "model_year": "Model Year",
    "driver_operator_type": "Driver / Operator Type",
    "automation_engaged": "Automation System Engaged?",
    "incident_date_raw": "Incident Date",
    "incident_time": "Incident Time (24:00)",
    "same_incident_id": "Same Incident ID",
    "city": "City",
    "state": "State",
    "roadway_type": "Roadway Type",
    "crash_with": "Crash With",
    "highest_injury": "Highest Injury Severity Alleged",
    "sv_precrash_movement": "SV Pre-Crash Movement",
    "cp_precrash_movement": "CP Pre-Crash Movement",
    "sv_precrash_speed_mph": "SV Precrash Speed (MPH)",
    "within_odd": "Within ODD?",
    "narrative": "Narrative",
    "narrative_cbi": "Narrative - CBI?",
}


def download():
    os.makedirs(DIR, exist_ok=True)
    for name, path in FILES.items():
        req = urllib.request.Request(BASE + path, headers={"User-Agent": "camprobe-research/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r, open(os.path.join(DIR, name + ".csv.part"), "wb") as f:
            f.write(r.read())
        os.replace(os.path.join(DIR, name + ".csv.part"), os.path.join(DIR, name + ".csv"))


def month(s):
    """'OCT-2026' -> date(2026, 10, 1)."""
    try:
        return dt.datetime.strptime(s.strip().title(), "%b-%Y").date()
    except ValueError:
        return None


def main():
    if "--no-download" not in sys.argv:
        download()
    latest = {}
    for name in FILES:
        with open(os.path.join(DIR, name + ".csv"), newline="", encoding="latin-1") as f:
            for r in csv.DictReader(f):
                row = {k: (r.get(c) or "").strip() or None for k, c in COLS.items()}
                row["report_version"] = int(row["report_version"] or 0)
                row["incident_month"] = month(row["incident_date_raw"] or "")
                row["source_file"] = name
                k = row["report_id"]
                if k and (k not in latest or row["report_version"] > latest[k]["report_version"]):
                    latest[k] = row
    cols = list(COLS) + ["incident_month", "source_file"]
    db = collector.DB()
    db.q("""CREATE TABLE IF NOT EXISTS nhtsa_ads_reports (
              report_id text PRIMARY KEY, report_version integer, reporting_entity text, operating_entity text,
              report_type text, make text, model text, model_year text, driver_operator_type text,
              automation_engaged text, incident_date_raw text, incident_time text, same_incident_id text,
              city text, state text, roadway_type text, crash_with text, highest_injury text,
              sv_precrash_movement text, cp_precrash_movement text, sv_precrash_speed_mph text, within_odd text,
              narrative text, narrative_cbi text, incident_month date, source_file text,
              loaded_at timestamptz DEFAULT now())""")
    db.q("TRUNCATE nhtsa_ads_reports")
    with db.conn.cursor() as cur:
        with cur.copy(f"COPY nhtsa_ads_reports ({', '.join(cols)}) FROM STDIN") as cp:
            for row in latest.values():
                cp.write_row([row[c] for c in cols])
    db.conn.commit()
    months = [r["incident_month"] for r in latest.values() if r["incident_month"]]
    print(f"{len(latest):,} reports loaded, incidents {min(months)} to {max(months)}")


if __name__ == "__main__":
    main()
