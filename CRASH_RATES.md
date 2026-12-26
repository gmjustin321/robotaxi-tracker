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
| Waymo | 35 | 68.6% | 2,417 | 70.5% | **0.97** | 0.78–1.13 |
| Zoox | 1 | 2.0% | 850 | 24.8% | **0.08** | 0.01–0.42 |
| Cybercab | 15 | 29.4% | 161 | 4.7% | **6.3** | 4.0–9.2 |
| Tesla Model Y | 11 | – | – | – | not measurable | |

1.0 = crashes in line with how often we see that company. The range covers the crash count only.

**What it suggests:** Waymo crashes about as often as its presence predicts. Cybercabs show up in about 6× more
crashes than their share of passes, and Zoox far fewer.

**What softens it:**
- **Most of these crashes are minor and often not the robotaxi's fault.** About half of Cybercab crashes (7 of 15)
  and two thirds of Waymo's (23 of 35) happened while the robotaxi was stopped, mostly rear-ended. Several Cybercab
  crashes are parking-lot or curb bumps at under 5 mph.
- **A pass is not a mile.** Companies that circle downtown, where the cameras are, get more passes per mile driven.
  This may explain part of Zoox's low ratio.
- **Detection differs by company.** Cybercab precision at 0.9 is uncertain (only 1 clear crop in the accuracy
  sample), and how many robotaxis the model misses (recall) isn't measured. If Cybercabs are missed more often than
  Waymos, the Cybercab ratio is too high.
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
