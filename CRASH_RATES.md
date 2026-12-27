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
| Waymo | 35 | 63.6% | 4,654 | 51.3% | **1.24** | 0.98–1.46 |
| Zoox | 1 | 1.8% | 2,270 | 25.0% | **0.07** | 0.01–0.38 |
| Avride | 4 | 7.3% | 534 | 5.9% | **1.24** | 0.49–2.93 |
| Cybercab | 15 | 27.3% | 1,619 | 17.8% | **1.53** | 0.97–2.26 |
| Tesla Model Y | 11 | – | – | – | not measurable | |

1.0 = crashes in line with how often we see that company. The range covers the crash count only.

**What it suggests:** Waymo and Cybercabs show up in more crashes than their share of passes (1.24× and 1.53×; both
ranges just touch 1), Avride about as many as its presence predicts (wide range: 4 crashes), and Zoox far fewer.

**Update (Dec 27, 2026):** passes now come from the retrained Waymo/Zoox/Avride scorer
([WAYMO_ZOOX_ACCURACY.md](WAYMO_ZOOX_ACCURACY.md)), which counts more Waymos and Zoox and splits out Avride (before,
Avrides were counted as Waymos). Pass days are Dec 20–27. Waymo moved from 1.33× to 1.26×, Cybercab from 0.97× to
1.16×. Detection is still not equal across companies: about 84% of Cybercabs vs about 60% of the others by day, so
Cybercab's pass share is still a bit high relative to the others and its ratio a bit low.

**Update 2 (Dec 27, 2026):** a second retrain evened detection out (about 72–78% of Waymo, Zoox and Avride counted by
day, against about 84% of Cybercabs; see WAYMO_ZOOX_ACCURACY.md). The others gained passes, so Cybercab's share fell
from 23.5% to 17.8% and its ratio rose from 1.16× to 1.53×; Waymo 1.26× → 1.24×, Zoox 0.09× → 0.07×.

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
  hand-checked test, with about 98% of its hits real; Waymo, Zoox and Avride about 72–78% by day. At night every
  company is counted less often (about 40–48%). A company we miss more often looks like it crashes more than it does.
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
