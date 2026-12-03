"""OPTIONAL - re-download ERA5-Land monthly means from the OFFICIAL Copernicus Climate Data Store and compare
them with the grids used in the pipeline (read from the Open-Meteo open-data mirror of the same ERA5-Land archive).

Purpose: answers "is the weather data from the official source?". Needs a free CDS account:
  1. register at https://cds.climate.copernicus.eu, accept the ERA5-Land licence on the dataset page,
  2. put your personal access token in ~/.cdsapirc:
         url: https://cds.climate.copernicus.eu/api
         key: <your-token>
  3. pip install cdsapi xarray netCDF4 ; python s01b_era5_official_cds.py
NOTE: written without access to a CDS key, so it has not been run in this environment. The request follows the
CDS form for dataset 'reanalysis-era5-land-monthly-means'; if the CDS changes field names, copy the request
from the dataset's 'Show API request' button.

Units in the monthly-means product: 2m_temperature in K (monthly mean); total_precipitation in metres per day
(mean daily accumulation) -> mm/month = tp * 1000 * days in month.
"""
import numpy as np
import pandas as pd
from config import *

OUT = RAW / "weather" / "official_cds"


def download():
    import cdsapi
    OUT.mkdir(parents=True, exist_ok=True)
    c = cdsapi.Client()
    for y0 in range(1991, 2027, 6):
        years = [str(y) for y in range(y0, min(y0 + 6, 2027))]
        fn = OUT / f"era5land_monthly_{years[0]}_{years[-1]}.nc"
        if fn.exists():
            continue
        c.retrieve("reanalysis-era5-land-monthly-means", {
            "product_type": ["monthly_averaged_reanalysis"],
            "variable": ["2m_temperature", "total_precipitation"],
            "year": years, "month": [f"{m:02d}" for m in range(1, 13)], "time": ["00:00"],
            "area": [26.7, 88.0, 20.5, 92.7],           # N, W, S, E (Bangladesh box)
            "data_format": "netcdf", "download_format": "unarchived"}, str(fn))


def compare():
    import xarray as xr
    ds = xr.open_mfdataset(sorted(map(str, OUT.glob("*.nc"))), combine="by_coords")
    tcol = "valid_time" if "valid_time" in ds.dims else "time"
    t2m = ds["t2m"] - 273.15
    days = pd.DatetimeIndex(ds[tcol].values).days_in_month.values
    tp = ds["tp"] * 1000 * xr.DataArray(days, dims=[tcol])
    z = np.load(RAW / "weather" / "era5land_t2m_monthly_grid.npz")
    months = [str(m) for m in z["months"]]
    rows = []
    for i, m in enumerate(months):
        if m not in set(pd.DatetimeIndex(ds[tcol].values).strftime("%Y-%m")):
            continue
        off = t2m.sel({tcol: m}).squeeze()
        mir = z["tmean"][i]
        lat, lon = z["lat"], z["lon"]
        o = off.interp(latitude=xr.DataArray(lat, dims="y"), longitude=xr.DataArray(lon, dims="x"), method="nearest").values
        ok = ~np.isnan(o) & ~np.isnan(mir)
        rows.append(dict(month=m, cells=int(ok.sum()), mean_abs_diff_c=float(np.abs(o[ok] - mir[ok]).mean())))
    r = pd.DataFrame(rows)
    r.to_csv(INTER / "era5land_official_vs_mirror.csv", index=False)
    print(r.describe())


if __name__ == "__main__":
    download()
    compare()
