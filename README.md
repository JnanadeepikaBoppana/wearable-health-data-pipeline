# Wearable Health Data Pipeline

A Python pipeline that turns a raw Apple Health export (1,072,129 records from a wrist band and an iPhone, Sep 2022 – Jul 2025) into a clean, documented daily dataset. It also produces a data-quality report and an interactive dashboard.

**What it shows:** how to clean messy wearable data for a study, so the numbers reflect what actually happened rather than how the devices logged it.

## Key results

| Check | Result |
|---|---|
| Records processed | 1,072,129 |
| Re-synced duplicates removed | 2,501 (only 17 were identical in every column; the rest were re-synced copies with a new creation time) |
| Steps if band + phone are simply added | 8,352,315 |
| Steps after hour-by-hour reconciliation | 5,424,000 (35.1% of the summed total was double counting) |
| Steps if you trust the phone alone | 4,509,019 (misses 16.9% of real steps from hours the phone wasn't carried) |
| Active energy double counting removed | 20.3% |
| Typical daily heart rate | 69 bpm time-weighted, vs 88 bpm from a plain average of readings |
| Coverage | steps 86% of days · heart rate 54% · full nights of sleep 35% |

**The main finding:** adding both devices overstates activity, but the obvious fix of keeping only the phone swings too far the other way. Reconciling hour by hour avoids both errors.

## How the pipeline works

1. **Duplicates:** a record is a duplicate if type, source, start, end and value all match.
2. **Double counting:** the band and the phone both log steps, active energy and distance. For each clock hour the pipeline keeps the higher of the two sources, then adds the hours up.
3. **Heart rate:** the band samples far more often during workouts, so a plain average over-weights exercise. Readings are averaged into 5-minute blocks first. Daily median and a resting proxy (5th percentile of blocks) are only reported for days with 8+ hours of coverage.
4. **Sleep:** only the band's sleep stages (Core, Deep, REM) count. Overlapping intervals are merged and credited to the wake-up date. Under 3 hours is stored as partial sleep, not a night. The phone's "In bed" records are not sleep.
5. **Flags, not silent fixes:** thin heart-rate days, partial nights, nights over 12 hours and months with fewer than 10 usable days are flagged or left out of charts.
6. **Privacy:** the owner's name in the device field is replaced with a neutral label, and the person gets a study ID (P01).

## Files

| File | What it is |
|---|---|
| `health_data_pipeline.py` | The full pipeline. Run `python health_data_pipeline.py` |
| `dashboard_template.html` | Dashboard layout; the pipeline fills in the data |
| `output/daily_summary.csv` | One row per day: steps (reconciled, naive, phone-only), active energy, distance, flights, heart rate, sleep, quality flags |
| `output/data_quality_report.txt` | Duplicates, double counting, coverage and notes |
| `output/health_dashboard.html` | Interactive dashboard (opens in any browser, works offline) |

Raw data is not included. Download the public Apple Health export from Kaggle and save it as `data/health_data.csv`.

Requirements: Python 3.10+, pandas, numpy.

## Limits

- One person's data, so this demonstrates methods, not health findings about a population.
- Hourly max is an estimate. If the band and phone split one hour's walking between them, it can slightly undercount.
- The resting proxy is not a clinical resting heart rate. The export has only 34 true resting-heart-rate records.
- This is a public Kaggle dataset. I did not collect it, recruit the participant, or own the data.

## Changes from the first version (Dec 2026)

The first version had issues that this rebuild fixes:

- **Steps:** it kept one source per day (the phone when present). That undercounted days when the band logged more because the phone was left behind.
- **Active energy:** it added band and phone together, which is the same double counting the project set out to fix.
- **Heart rate:** a plain average of readings inflated the typical day (88 vs 69 bpm). The resting proxy (daily minimum) came from days with as few as one reading.
- **Duplicates:** they were described as "exact duplicates", but they were re-synced copies.
- **Owner's name:** it was left in the source field.

*Analysis and dashboard by Jnana Deepika Boppana.*
