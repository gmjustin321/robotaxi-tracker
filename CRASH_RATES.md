# Robotaxi crashes per pass seen (Austin)

NHTSA publishes every crash a self-driving car (ADS) is involved in, but not how much each company drives. Our
cameras count how often each company's robotaxis pass. Together they give a crash rate per company that neither
source has alone.

## Data

| Side | Source | Grain | Covers |
|---|---|---|---|
| Crashes | [NHTSA Standing General Order crash reports](https://www.nhtsa.gov/laws-regulations/standing-general-order-crash-reporting) (ADS files, `load_nhtsa.py`) | one report per company per crash, **month** only, no location | Jul 2021 – Nov 2026 (Dec 15, 2026 release) |
| Exposure | our camera passes at the 0.9 cutoff (`fct_robotaxi_passes`) | one robotaxi passing one camera | Dec 20, 2026 onward |

Models: `stg_nhtsa_ads_reports` → `fct_av_crashes` (one row per Austin crash per company) →
`agg_av_crash_rates` (per kind and month) and `agg_av_crash_vs_exposure` (shares). The server reloads NHTSA's
files on the 16th of each month and rebuilds these models.

Austin: 350 crashes since 2021 (Waymo 222, Tesla 50, Avride 34, Cruise 23, Zoox 6, other 15).

## First result: share of crashes vs share of passes

The crash months (Aug–Oct 2026) and the camera days (Dec 20–26) don't overlap yet, so this compares shares and
assumes each company's mix of activity didn't change much in between.

| Kind | Crashes Aug–Oct 2026 | Share of crashes | Camera passes | Share of passes | Crashes ÷ pass share | 95% range |
|---|---|---|---|---|---|---|
| Waymo | 35 | 68.6% | 2,511 | 51.8% | **1.33** | 1.06–1.54 |
| Zoox | 1 | 2.0% | 870 | 17.9% | **0.11** | 0.02–0.58 |
| Cybercab | 15 | 29.4% | 1,470 | 30.3% | **0.97** | 0.62–1.42 |
| Tesla Model Y | 11 | – | – | – | not measurable | |

1.0 = crashes in line with how often we see that company. The range covers the crash count only.

**What it suggests:** Waymo shows up in somewhat more crashes than its share of passes (1.3×), Cybercabs about as
many as their presence predicts, and Zoox far fewer.

**Correction (Dec 26, 2026):** the first version of this table said Cybercabs were in about 6× more crashes. That
came from our detector missing about 9 in 10 Cybercabs, so their share of passes was far too low (161 passes).
After retraining the Cybercab scorer on real camera crops ([CYBERCAB_RETRAIN.md](CYBERCAB_RETRAIN.md)) the same
days give 1,470 Cybercab passes, and the ratio falls to about 1×.

**What softens it:**
- **Most of these crashes are minor and often not the robotaxi's fault.** About half of Cybercab crashes (7 of 15)
  and two thirds of Waymo's (23 of 35) happened while the robotaxi was stopped, mostly rear-ended. Several Cybercab
  crashes are parking-lot or curb bumps at under 5 mph.
- **A pass is not a mile.** Companies that circle downtown, where the cameras are, get more passes per mile driven.
  This may explain part of Zoox's low ratio.
- **Detection differs by company.** The retrained Cybercab scorer finds about 84% of Cybercab sightings in a
  hand-checked test, with about 98% of its hits real. Waymo and Zoox recall at night is weaker and not fully
  measured. A company we miss more often looks like it crashes more than it does.
- **Fleets change.** Tesla's Austin crashes jumped in October 2026 (19, up from 1–5 a month), likely more Cybercabs on
  the road. If the fleet grew after October, December's pass share overstates its Aug–Oct share and the real ratio
  is even higher; if it shrank, lower.
- **Tesla Model Y robotaxis** look like ordinary cars to the detector, so they get no rate.

## When the real rate appears

`agg_av_crash_rates` gives crashes per 1,000 passes once a month is complete on both sides: NHTSA's newest month
still fills in, so a month counts only once the month after it appears, and the cameras need at least 10 days in
the month (`crash_rate_min_days`).
- **December 2026:** after NHTSA's Feb 15, 2027 release
- **January 2027:** after the Mar 15 release

Over time this becomes a monthly crash-rate trend per company.
