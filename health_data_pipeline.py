"""
Wearable Health Data Pipeline
-----------------------------
Turns a record-level Apple Health (HealthKit) export into a clean daily dataset
and a data-quality report.

Input : data/health_data.csv   (public Kaggle Apple Health export; one person,
                                 a Zepp wrist band + an iPhone, Sep 2022 - Jul 2025)
Output: output/daily_summary.csv
        output/data_quality_report.txt
        output/dashboard_data.json
        output/health_dashboard.html  (built from dashboard_template.html)

Run:    python health_data_pipeline.py

Key decisions (explained in README.md):
1. Duplicates   - a record is a duplicate if type, source, start, end and value
                  all match. Re-synced records differ only in creation time.
2. Double count - the band and the phone both log steps, active energy and
                  distance. For each clock hour we keep the HIGHER of the two
                  sources, then add the hours up. This avoids counting the same
                  walk twice, but still credits the band on hours the phone was
                  left on a desk (and the other way round).
3. Heart rate   - readings are first averaged into 5-minute blocks, because the
                  band samples far more often during workouts. Daily median and a
                  resting proxy (5th percentile) are taken over those blocks, only
                  on days with 8+ hours covered; thin days are blanked and flagged.
4. Sleep        - only the band's "Asleep" stages (Core, Deep, REM). Overlapping
                  intervals are merged and the night is credited to the date
                  you wake up. Under 3 hours counts as partial, not a night. The phone only logs "In bed", which is not sleep.
5. Privacy      - the device owner's name in the source field is replaced with
                  a neutral label, and the participant gets a study ID (P01).
"""

from pathlib import Path
import json
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "health_data.csv"
OUT = ROOT / "output"

KEY = ["type", "sourceName", "m_startDate", "m_startTime", "m_endDate", "m_endTime", "value"]
SUM_TYPES = {"StepCount": "steps", "ActiveEnergyBurned": "active_energy_kcal",
             "DistanceWalkingRunning": "distance_km", "FlightsClimbed": "flights_climbed"}
ASLEEP = {"AsleepCore", "AsleepDeep", "AsleepREM", "AsleepUnspecified", "Asleep"}
MIN_HR_HOURS = 8          # a heart-rate day needs 8+ hours of 5-minute coverage
MIN_SLEEP_MIN = 180       # a "night" needs 3+ hours of band sleep; shorter = nap/partial
MIN_DAYS_MONTH = 10       # monthly chart points need 10+ usable days


def load():
    df = pd.read_csv(RAW, low_memory=False)
    n_raw = len(df)
    n_exact = int(df.duplicated().sum())
    df = df.drop_duplicates(subset=KEY)
    n_key = n_raw - len(df)
    # neutral source labels (the export names the owner's phone)
    df["source"] = np.where(df["sourceName"].str.contains("iPhone", na=False), "iPhone", "Zepp band")
    fmt = "%Y-%m-%d %I:%M:%S %p"
    df["start"] = pd.to_datetime(df["m_startDate"] + " " + df["m_startTime"], format=fmt)
    df["end"] = pd.to_datetime(df["m_endDate"] + " " + df["m_endTime"], format=fmt)
    df["num"] = pd.to_numeric(df["value"], errors="coerce")
    return df, {"rows_loaded": n_raw, "exact_row_duplicates": n_exact,
                "duplicates_removed": n_key, "rows_after_cleaning": len(df)}


def additive_metric(df, htype):
    """Hourly max across sources, summed to days. Returns daily reconciled, daily naive, per-source daily."""
    d = df[df["type"] == htype].copy()
    d["hour"] = d["start"].dt.floor("h")
    per_hour = d.groupby(["hour", "source"])["num"].sum().unstack()
    reconciled = per_hour.max(axis=1).groupby(per_hour.index.date).sum()
    naive = d.groupby(d["start"].dt.date)["num"].sum()
    by_source = d.groupby([d["start"].dt.date, "source"])["num"].sum().unstack()
    return reconciled, naive, by_source


def heart_rate(df):
    """Time-weighted: readings -> 5-minute bins (median per bin) -> daily stats over bins.
    The band samples far more often during workouts, so a plain average of readings
    over-weights exercise. Binning gives every 5 minutes of the day equal weight."""
    h = df[df["type"] == "HeartRate"][["start", "num"]].dropna()
    bins = h.set_index("start")["num"].resample("5min").median().dropna()
    g = bins.groupby(bins.index.date)
    out = pd.DataFrame({"hr_readings": h.groupby(h["start"].dt.date).size(),
                        "hr_hours_covered": g.size() * 5 / 60,
                        "hr_median": g.median(), "hr_resting_proxy_p5": g.quantile(0.05), "hr_max": g.max()})
    thin = out["hr_hours_covered"] < MIN_HR_HOURS
    out.loc[thin, ["hr_median", "hr_resting_proxy_p5", "hr_max"]] = np.nan
    return out, int(thin.sum())


def sleep(df):
    s = df[(df["type"] == "SleepAnalysis") & (df["source"] == "Zepp band") & (df["value"].isin(ASLEEP))]
    s = s.sort_values("start")[["start", "end"]]
    merged = []
    for st, en in s.itertuples(index=False):
        if merged and st <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], en)
        else:
            merged.append([st, en])
    m = pd.DataFrame(merged, columns=["start", "end"])
    m["minutes"] = (m["end"] - m["start"]).dt.total_seconds() / 60
    # credit each sleep block to the date it ends (the wake-up date)
    m["wake_date"] = m["end"].dt.date
    return m.groupby("wake_date")["minutes"].sum()


def main():
    OUT.mkdir(exist_ok=True)
    df, dq = load()
    first, last = df["start"].min().normalize(), df["start"].max().normalize()
    days = pd.date_range(first, last, freq="D").date
    daily = pd.DataFrame(index=pd.Index(days, name="date"))

    recon = {}
    for htype, col in SUM_TYPES.items():
        r, n, src = additive_metric(df, htype)
        daily[col] = r
        if htype in ("StepCount", "ActiveEnergyBurned"):
            daily[col + "_naive_allsources"] = n
        recon[col] = {"naive": float(n.sum()), "reconciled": float(r.sum()),
                      "sources": {k: float(v) for k, v in src.sum().items()},
                      "days_both_sources": int(src.notna().all(axis=1).sum()) if src.shape[1] > 1 else 0}
    daily["steps_phone_only"] = additive_metric(df, "StepCount")[2].get("iPhone")

    hr, thin_days = heart_rate(df)
    daily = daily.join(hr)
    sl = sleep(df)
    daily["sleep_minutes"] = sl.where(sl >= MIN_SLEEP_MIN)
    daily["sleep_partial_minutes"] = sl.where(sl < MIN_SLEEP_MIN)

    daily["flag_low_hr_coverage"] = daily["hr_readings"].notna() & daily["hr_median"].isna()
    daily["flag_long_sleep_gt12h"] = daily["sleep_minutes"] > 720
    daily.insert(0, "participant_id", "P01")
    daily = daily.round(2)
    daily.to_csv(OUT / "daily_summary.csv")

    n_days = len(daily)
    step_days = int(daily["steps"].notna().sum())
    hr_days = int(daily["hr_median"].notna().sum())
    sleep_days = int(daily["sleep_minutes"].notna().sum())
    st = recon["steps"]
    en = recon["active_energy_kcal"]
    phone_only = float(daily["steps_phone_only"].sum())

    lines = [
        "=" * 64, "DATA-QUALITY REPORT  ·  Wearable Health Data Pipeline", "=" * 64,
        f"Rows loaded:                      {dq['rows_loaded']:,}",
        f"Duplicate records removed:        {dq['duplicates_removed']:,}",
        f"  (same type, source, start, end and value; only {dq['exact_row_duplicates']:,} were",
        "   identical in every column - the rest were re-synced copies)",
        f"Records after cleaning:           {dq['rows_after_cleaning']:,}",
        "",
        "DOUBLE COUNTING BETWEEN BAND AND PHONE (hourly-max method)",
        f"  Steps   naive (both summed):    {st['naive']:,.0f}",
        f"          reconciled:             {st['reconciled']:,.0f}",
        f"          double count removed:   {1 - st['reconciled'] / st['naive']:.1%}",
        f"          phone-only total:       {phone_only:,.0f}  "
        f"(would miss {1 - phone_only / st['reconciled']:.1%} of reconciled steps)",
        f"  Active energy naive:            {en['naive']:,.0f} kcal",
        f"          reconciled:             {en['reconciled']:,.0f} kcal",
        f"          double count removed:   {1 - en['reconciled'] / en['naive']:.1%}",
        f"  Days with both sources logging steps: {st['days_both_sources']}",
        "",
        "COVERAGE",
        f"  Observation window:             {n_days} days ({days[0]} -> {days[-1]})",
        f"  Days with step data:            {step_days} ({step_days / n_days:.0%})",
        f"  Days with usable heart rate:    {hr_days} ({hr_days / n_days:.0%})",
        f"    (days with under {MIN_HR_HOURS} h of heart-rate coverage blanked: {thin_days})",
        f"  Nights with 3h+ band sleep:     {sleep_days} ({sleep_days / n_days:.0%})",
        f"    (shorter sleep records kept separately as partial: {int(daily['sleep_partial_minutes'].notna().sum())})",
        f"  Nights over 12 h (flagged):     {int(daily['flag_long_sleep_gt12h'].sum())}",
        "",
        "NOTES",
        "  RestingHeartRate has only 34 records, so a resting proxy is used:",
        "  the 5th percentile of each day's 5-minute heart-rate blocks.",
        "  All records are in one time zone (+05:30), so no time-zone shifting was needed.",
        "  Sleep uses the band's sleep stages only; the phone's 'In bed' records are not sleep.",
    ]
    (OUT / "data_quality_report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # data for the dashboard: monthly aggregates + headline numbers
    m = daily.copy()
    m.index = pd.to_datetime(m.index)
    monthly = m.resample("MS").agg({"steps": "mean", "hr_median": "mean", "hr_resting_proxy_p5": "mean",
                                    "sleep_minutes": "mean", "steps_naive_allsources": "mean",
                                    "steps_phone_only": "mean"})
    counts = m.resample("MS").agg({"steps": "count", "hr_median": "count", "sleep_minutes": "count"})
    for col, cnt in (("steps", "steps"), ("steps_naive_allsources", "steps"), ("steps_phone_only", "steps"),
                     ("hr_median", "hr_median"), ("hr_resting_proxy_p5", "hr_median"), ("sleep_minutes", "sleep_minutes")):
        monthly.loc[counts[cnt] < MIN_DAYS_MONTH, col] = np.nan
    monthly["sleep_h"] = monthly["sleep_minutes"] / 60
    monthly = monthly.drop(columns="sleep_minutes")
    dash = {
        "dq": dq, "days": n_days, "window": [str(days[0]), str(days[-1])],
        "step_days": step_days, "hr_days": hr_days, "sleep_days": sleep_days,
        "steps": st, "energy": en, "phone_only_steps": phone_only,
        "monthly": [{"m": i.strftime("%Y-%m"), **{k: (None if pd.isna(v) else round(float(v), 1)) for k, v in r.items()}}
                    for i, r in monthly.iterrows()],
    }
    dash["monthly"] = [r for r in dash["monthly"] if any(r[k] is not None for k in ("steps", "hr_median", "sleep_h"))]
    (OUT / "dashboard_data.json").write_text(json.dumps(dash, indent=1), encoding="utf-8")
    template = ROOT / "dashboard_template.html"
    if template.exists():
        html = template.read_text(encoding="utf-8").replace("__DATA__", json.dumps(dash))
        (OUT / "health_dashboard.html").write_text(html, encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
