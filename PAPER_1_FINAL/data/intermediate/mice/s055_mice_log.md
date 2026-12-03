# Step 5.5 - MICE log

Cells in the active span of each domestic market x commodity series (national gap months excluded):
```
reason
gap_longer_than_3                 53084
observed                          34535
TARGET                             1332
fewer_than_10_markets_reported     1016
```
Removed-by-cleaning cells among targets: 253; truly unreported: 1,079

Masking test (5% of observed prices hidden and re-imputed):
```
                          method  RMSE_log_points  MAE_percent    n
        MICE (chained equations)           0.0878       6.1808 1550
national median + series premium           0.1175       8.5471 1541
last observation carried forward           0.3007      22.5588 1491
```

Completed datasets: M = 20; imputed cells per dataset: 1,332; analysis N per dataset: 35,618

Observed vs imputed distribution:
```
                set     n  mean_ln_price  sd_ln_price
           observed 34535         2.8286       0.6228
imputed (all draws) 26640         2.8218       0.5967
```

Rubin-pooled estimates vs complete-case on the same grid:
```
        model           term  mi_coef   mi_se    mi_p    mi_df  frac_missing_info  mi_n_obs  cc_coef   cc_se    cc_p  cc_n_obs  m
  M1_baseline         ph_any -0.00146 0.00167 0.38778 60.09009            0.01562     35618 -0.00122 0.00169 0.47537     34286 20
M2_decomposed ph_excess_rain -0.00204 0.00254 0.42659 60.69150            0.00641     35618 -0.00188 0.00257 0.46786     34286 20
M2_decomposed     ph_drought  0.01183 0.00972 0.22806 59.31830            0.02683     35618  0.01273 0.01018 0.21565     34286 20
M2_decomposed    ph_heatwave  0.00793 0.00309 0.01265 60.33204            0.01197     35618  0.00838 0.00311 0.00913     34286 20
M2_decomposed        ph_cold -0.00334 0.00551 0.54648 60.83445            0.00414     35618 -0.00327 0.00563 0.56399     34286 20
```