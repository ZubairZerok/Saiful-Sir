"""Step 8 - Validate the gridded weather (ERA5-Land temperature, ERA5 and CHIRPS rainfall) against
ground observations from Bangladesh Meteorological Department synoptic stations, as distributed by
NOAA NCEI in the Global Surface Summary of the Day (GSOD).

1. Daily station records 1991-2025 (42 Bangladesh stations) -> monthly values
   temperature: mean of daily TEMP if >= 20 valid days; rainfall: sum of daily PRCP if >= 25 valid days
   (GSOD rainfall has many missing/zero-coded days, so it is the weaker check).
2. Each station is placed in its GADM district; station month vs the district's ERA5 value.
3. Reported per station and pooled: correlation of levels, correlation of anomalies (each series minus
   its own calendar-month mean), mean bias, and agreement of shock classification (|z| > 1.5 with z
   computed on each series' own calendar-month mean and SD over the common months), with Cohen's kappa.

Raw GSOD files are re-downloadable (P1_GSOD_CACHE, default: download on demand); the monthly station
file is stored in data/raw/stations/ so the step runs offline.
"""
import glob
import os
import subprocess
import numpy as np
import pandas as pd
import geopandas as gpd
from config import *

ST = RAW / "stations"
CACHE = os.environ.get("P1_GSOD_CACHE", str(ST / "gsod_cache"))
MONTHLY = ST / "gsod_monthly_bangladesh.csv"


def download():
    st = pd.read_csv(ST / "isd_stations_bangladesh.csv", dtype=str)
    for y in range(1991, 2026):
        os.makedirs(f"{CACHE}/{y}", exist_ok=True)
        for i in st.id:
            fn = f"{CACHE}/{y}/{i}.csv"
            if not os.path.exists(fn):
                subprocess.run(["curl", "-sSLf", "-m", "60", "-o", fn,
                                f"https://www.ncei.noaa.gov/data/global-summary-of-the-day/access/{y}/{i}.csv"])


def build_monthly():
    files = glob.glob(f"{CACHE}/*/*.csv")
    if not files:
        download()
        files = glob.glob(f"{CACHE}/*/*.csv")
    parts = []
    for f in files:
        d = pd.read_csv(f, usecols=["STATION", "DATE", "LATITUDE", "LONGITUDE", "NAME", "TEMP", "PRCP"], dtype={"STATION": str})
        parts.append(d)
    d = pd.concat(parts, ignore_index=True)
    d["temp_c"] = np.where(d.TEMP > 900, np.nan, (d.TEMP - 32) * 5 / 9)
    d["prcp_mm"] = np.where(d.PRCP > 99, np.nan, d.PRCP * 25.4)
    d["ym"] = d.DATE.str[:7]
    m = d.groupby(["STATION", "ym"]).agg(name=("NAME", "first"), lat=("LATITUDE", "median"), lon=("LONGITUDE", "median"),
                                         temp_c=("temp_c", "mean"), n_temp=("temp_c", "count"),
                                         prcp_mm=("prcp_mm", "sum"), n_prcp=("prcp_mm", "count")).reset_index()
    m.loc[m.n_temp < 20, "temp_c"] = np.nan
    m.loc[m.n_prcp < 25, "prcp_mm"] = np.nan
    m.round(3).to_csv(MONTHLY, index=False)
    return m


def zscore(s, month):
    g = s.groupby(month)
    return (s - g.transform("mean")) / g.transform("std")


def kappa(a, b):
    a, b = np.asarray(a), np.asarray(b)
    po = (a == b).mean()
    pe = sum((a == k).mean() * (b == k).mean() for k in np.unique(np.concatenate([a, b])))
    return (po - pe) / (1 - pe) if pe < 1 else np.nan


def main():
    m = pd.read_csv(MONTHLY, dtype={"STATION": str}) if MONTHLY.exists() else build_monthly()
    g = gpd.read_file(RAW / "geo" / "gadm41_BGD_2.json")[["NAME_2", "geometry"]].rename(columns={"NAME_2": "gadm_name_2"})
    loc = m.groupby("STATION").agg(name=("name", "first"), lat=("lat", "median"), lon=("lon", "median")).reset_index()
    pts = gpd.GeoDataFrame(loc, geometry=gpd.points_from_xy(loc.lon, loc.lat), crs=4326)
    j = gpd.sjoin_nearest(pts.to_crs(32646), g.to_crs(32646), how="left", max_distance=20000)[["STATION", "name", "lat", "lon", "gadm_name_2"]]
    m = m.merge(j[["STATION", "gadm_name_2"]], on="STATION")
    w = pd.read_csv(INTER / "weather_district_monthly.csv")
    x = m.merge(w[["gadm_name_2", "ym", "tmean_c", "precip_mm", "precip_chirps_mm"]], on=["gadm_name_2", "ym"], how="inner")
    x["month"] = x.ym.str[5:7].astype(int)
    rows = []
    for (sid, nm, dist), s in x.groupby(["STATION", "name", "gadm_name_2"]):
        for var, a, b in (("temperature", "temp_c", "tmean_c"), ("rainfall_ERA5", "prcp_mm", "precip_mm"),
                          ("rainfall_CHIRPS", "prcp_mm", "precip_chirps_mm")):
            q = s[[a, b, "month"]].dropna()
            if len(q) < 36 or q.month.nunique() < 12:
                continue
            an = q[a] - q.groupby("month")[a].transform("mean")
            bn = q[b] - q.groupby("month")[b].transform("mean")
            za, zb = zscore(q[a], q.month), zscore(q[b], q.month)
            ca = np.where(za > 1.5, 1, np.where(za < -1.5, -1, 0))
            cb = np.where(zb > 1.5, 1, np.where(zb < -1.5, -1, 0))
            rows.append(dict(station=sid, name=nm, district=dist, variable=var, months=len(q),
                             corr_levels=q[a].corr(q[b]), corr_anomalies=an.corr(bn), mean_bias_station_minus_grid=(q[a] - q[b]).mean(),
                             shock_agreement=(ca == cb).mean(), shock_kappa=kappa(ca, cb)))
    r = pd.DataFrame(rows)
    r.round(4).to_csv(MODELS / "weather_validation_by_station.csv", index=False)
    summ = r.groupby("variable").agg(stations=("station", "nunique"), station_months=("months", "sum"),
                                     median_corr_levels=("corr_levels", "median"), median_corr_anomalies=("corr_anomalies", "median"),
                                     median_bias=("mean_bias_station_minus_grid", "median"), median_shock_agreement=("shock_agreement", "median"),
                                     median_kappa=("shock_kappa", "median")).reset_index()
    summ.round(4).to_csv(MODELS / "weather_validation_summary.csv", index=False)
    log = ["# Step 8 - weather validation against BMD stations (NOAA GSOD)", "",
           f"Stations with data: {m.STATION.nunique()}; stations matched to districts with >= 36 months: {r.station.nunique()}",
           "", "```", summ.round(3).to_string(index=False), "```",
           "corr_levels includes the seasonal cycle; corr_anomalies removes it and is the relevant check for shocks.",
           "shock_agreement: share of months in which station and grid give the same class (shock up / none / shock down)."]
    (INTER / "s08_weather_validation_log.md").write_text("\n".join(log), encoding="utf-8")
    print("\n".join(log))


if __name__ == "__main__":
    main()
