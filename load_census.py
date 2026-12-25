"""Load US Census jobs and home locations per census block for the Austin area into Postgres.

Source: the Census Bureau's LEHD LODES 8 data for Texas (https://lehd.ces.census.gov/data/lodes/LODES8/tx/),
downloaded to D:\\camprobe_data\\census and checked against the published SHA-256 checksums:
  tx_xwalk.csv                   every census block with its internal point (lat/lon) and county
  tx_wac_S000_JT00_2024.csv      jobs located in each block (column C000), 2024
  tx_rac_S000_JT00_2024.csv      workers who live in each block (C000), 2024

The census population count per block needs a Census API key, so "residents" here means workers who
live in the block, a close stand-in for where people live.

  python load_census.py        (re-run safely: it replaces the table)
"""
import csv, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collector

SRC = os.path.join(collector.DATA, "census")
YEAR = 2024
COUNTIES = {"48453", "48491", "48209"}   # Travis, Williamson, Hays


def counts(path):
    out = {}
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out[r[next(iter(r))]] = int(r["C000"])
    return out


def main():
    jobs = counts(os.path.join(SRC, f"tx_wac_S000_JT00_{YEAR}.csv"))
    homes = counts(os.path.join(SRC, f"tx_rac_S000_JT00_{YEAR}.csv"))
    rows = []
    with open(os.path.join(SRC, "tx_xwalk.csv"), newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["cty"] in COUNTIES:
                g = r["tabblk2020"]
                j, h = jobs.get(g, 0), homes.get(g, 0)
                if j or h:
                    rows.append((g, r["cty"], float(r["blklatdd"]), float(r["blklondd"]), j, h, YEAR))
    db = collector.DB()
    db.q("""CREATE TABLE IF NOT EXISTS census_blocks (
              geoid text PRIMARY KEY, county text, lat double precision, lon double precision,
              jobs integer, resident_workers integer, year integer)""")
    db.q("TRUNCATE census_blocks")
    with db.conn.cursor() as cur:
        with cur.copy("COPY census_blocks (geoid, county, lat, lon, jobs, resident_workers, year) FROM STDIN") as cp:
            for r in rows:
                cp.write_row(r)
    db.conn.commit()
    print(f"{len(rows):,} blocks loaded: {sum(r[4] for r in rows):,} jobs, {sum(r[5] for r in rows):,} resident workers")


if __name__ == "__main__":
    main()
