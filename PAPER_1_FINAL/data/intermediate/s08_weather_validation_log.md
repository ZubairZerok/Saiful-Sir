# Step 8 - weather validation against BMD stations (NOAA GSOD)

Stations with data: 36; stations matched to districts with >= 36 months: 35

```
       variable  stations  station_months  median_corr_levels  median_corr_anomalies  median_bias  median_shock_agreement  median_kappa
rainfall_CHIRPS        34            3387               0.917                  0.756      -20.995                   0.882         0.402
  rainfall_ERA5        34            3387               0.896                  0.692        7.577                   0.875         0.376
    temperature        35            4815               0.988                  0.837        0.427                   0.906         0.543
```
corr_levels includes the seasonal cycle; corr_anomalies removes it and is the relevant check for shocks.
shock_agreement: share of months in which station and grid give the same class (shock up / none / shock down).