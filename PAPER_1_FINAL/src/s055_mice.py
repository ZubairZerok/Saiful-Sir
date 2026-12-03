"""Step 5.5 - Multiple Imputation by Chained Equations (MICE) for missing wholesale prices.

WHAT IS IMPUTED (and what is deliberately not)
  A cell = one market x commodity series in one month. A cell is an imputation TARGET only if
    (1) it lies inside the series' own active span (between its first and last observed month),
    (2) the month is not a national reporting gap (months in which DAM reported nothing at all,
        e.g. 2023-08..2025-05): with no market observed there is nothing to condition on,
    (3) it belongs to a run of at most MAX_RUN consecutive missing months of that series,
    (4) the commodity was actually traded that month: at least MIN_MARKETS other markets reported it
        (otherwise "missing" usually means the variety is out of season, e.g. new potato in October,
        which is not missing data but a non-existent price),
    (5) the price is missing OR was removed by the cleaning rules (zero, inverted, outlier, ...).
  Everything else stays missing. This follows the brief's own rule for controls (interpolate only gaps
  of <= 3 months) and the MI literature: imputation is credible only where the data carry information.

IMPUTATION MODEL (chained equations, run separately for onion and potato)
  Variables: ln price; its 1- and 2-month lags and leads in the same series (themselves partly missing,
  so they are imputed in the chain); the national median ln price of the commodity that month; the
  series' average premium over the national median; ln retail price in the same market-month; the
  district's temperature and rainfall z-scores; the pre-harvest exposure ph_any (the analysis variable
  must be in the imputation model, otherwise its effect is biased towards zero); calendar-month sine and
  cosine. Estimator: Bayesian ridge regression with posterior draws (sklearn IterativeImputer with
  sample_posterior=True), M = 20 completed datasets, 15 chain iterations each.

ANALYSIS AND POOLING
  Model 1 and Model 2 are re-estimated on each completed dataset (same FE and district clustering) and
  combined with Rubin's rules; degrees of freedom follow Barnard & Rubin (1999) with complete-data
  df = G - 1. A masking test hides 5% of observed prices, imputes them, and reports the error.
"""
import json
import warnings
import numpy as np
import pandas as pd
import pyfixest as pf
from scipy import stats
from sklearn.experimental import enable_iterative_imputer  # noqa: F401
from sklearn.impute import IterativeImputer
from sklearn.linear_model import BayesianRidge
from config import *

warnings.filterwarnings("ignore")
M = 20
MAX_RUN = 3
MIN_MARKETS = 10
OUT = INTER / "mice"
OUT.mkdir(exist_ok=True)


def build_grid(p, w):
    gap = set(pd.read_csv(INTER / "price_coverage_by_month.csv").query("primary_obs == 0").ym)
    d = p[~p.imported & p.ph_any.notna()].copy()          # domestic varieties, all cleaning tiers
    d["y_obs"] = np.where(d.tier_primary, d.ln_price, np.nan)
    obs = d[d.tier_primary]
    span = obs.groupby("mc_id").ym.agg(["min", "max"])
    meta = d.drop_duplicates("mc_id").set_index("mc_id")[["market_key", "gadm_name_2", "commodity_id", "crop", "source"]]
    rows = []
    for mc, (a, z) in span.iterrows():
        for ym in pd.period_range(a, z, freq="M").astype(str):
            if ym not in gap:
                rows.append((mc, ym))
    g = pd.DataFrame(rows, columns=["mc_id", "ym"]).join(meta, on="mc_id")
    g = g.merge(d[["mc_id", "ym", "y_obs", "ln_retail", "tier_primary"]], on=["mc_id", "ym"], how="left")
    g["row_exists"] = g.tier_primary.notna()
    g["year"], g["month"] = g.ym.str[:4].astype(int), g.ym.str[5:7].astype(int)
    g = g.sort_values(["mc_id", "ym"]).reset_index(drop=True)
    # missing runs within series
    miss = g.y_obs.isna()
    run_id = (miss != miss.groupby(g.mc_id).shift()).groupby(g.mc_id).cumsum()
    g["run_len"] = miss.groupby([g.mc_id, run_id]).transform("sum").where(miss, 0)
    # national median and number of reporting markets per commodity-month (observed only)
    nat = obs.groupby(["commodity_id", "ym"]).ln_price.agg(nat="median", n_mk="size").reset_index()
    g = g.merge(nat, on=["commodity_id", "ym"], how="left")
    g["n_mk"] = g.n_mk.fillna(0)
    prem = (g.y_obs - g.nat).groupby(g.mc_id).mean().rename("premium")
    g = g.join(prem, on="mc_id")
    g["reason"] = np.select(
        [g.y_obs.notna(), g.run_len > MAX_RUN, g.n_mk < MIN_MARKETS],
        ["observed", f"gap_longer_than_{MAX_RUN}", f"fewer_than_{MIN_MARKETS}_markets_reported"], "TARGET")
    # exposure and weather
    g["season"] = np.where(g.month >= g.crop.map(MKT_YEAR_START), g.year, g.year - 1)
    e = pd.read_csv(INTER / "preharvest_exposure_district_crop_season.csv")[["gadm_name_2", "crop", "season", "ph_any"] + [
        "ph_excess_rain", "ph_drought", "ph_heatwave", "ph_cold"]]
    g = g.merge(e, on=["gadm_name_2", "crop", "season"], how="left")
    g = g.merge(w[["gadm_name_2", "ym", "z_temp", "z_precip"]], on=["gadm_name_2", "ym"], how="left")
    g["msin"], g["mcos"] = np.sin(2 * np.pi * g.month / 12), np.cos(2 * np.pi * g.month / 12)
    return g


def features(g, ycol):
    f = g.copy()
    grp = f.groupby("mc_id")[ycol]
    for k in (1, 2):
        f[f"lag{k}"], f[f"lead{k}"] = grp.shift(k), grp.shift(-k)
    f["base"] = f.nat + f.premium
    return f


COLS = ["y", "lag1", "lead1", "lag2", "lead2", "base", "nat", "ln_retail", "z_temp", "z_precip", "ph_any", "msin", "mcos"]


def impute_once(g, seed, posterior=True, ycol="y_obs"):
    out = pd.Series(np.nan, index=g.index)
    for crop, sub in g.groupby("crop"):
        f = features(sub, ycol).rename(columns={ycol: "y"})
        use = f[f.reason.isin(["observed", "TARGET", "MASKED"])]
        X = use[COLS].to_numpy(float)
        imp = IterativeImputer(estimator=BayesianRidge(), sample_posterior=posterior, max_iter=15, random_state=seed,
                               skip_complete=True, tol=1e-3)
        Xc = imp.fit_transform(X)
        out.loc[use.index] = Xc[:, 0]
    return out


def fit(d, xs):
    d = d.copy()
    for fe in ("mc_id", "cym_id"):
        pass
    while True:  # drop singletons as in the main models
        n = len(d)
        for fe in ("mc_id", "cym_id"):
            d = d[d.groupby(fe)[fe].transform("size") > 1]
        if len(d) == n:
            break
    f = pf.feols(f"ln_price ~ {' + '.join(xs)} | mc_id + cym_id", d, vcov={"CRV1": "gadm_name_2"}, fixef_rm="none")
    return f.coef(), np.asarray(f._vcov), f._N, d.gadm_name_2.nunique()


def rubin(qs, us, G):
    qs, us = np.array(qs), np.array(us)
    m = len(qs)
    qbar = qs.mean(0)
    ubar = us.mean(0)
    b = qs.var(0, ddof=1)
    t = ubar + (1 + 1 / m) * b
    lam = (1 + 1 / m) * b / t                                     # fraction of missing information (approx.)
    nu_old = (m - 1) / np.maximum(lam, 1e-12) ** 2
    nu_com = G - 1
    nu_obs = (nu_com + 1) / (nu_com + 3) * nu_com * (1 - lam)
    nu = 1 / (1 / nu_old + 1 / nu_obs)                            # Barnard-Rubin
    se = np.sqrt(t)
    p = 2 * stats.t.sf(np.abs(qbar / se), nu)
    return qbar, se, p, nu, lam, np.sqrt(ubar)


def main():
    p = pd.read_csv(FINAL / "paper_1_panel.csv", low_memory=False)
    w = pd.read_csv(INTER / "weather_district_monthly_anomalies.csv")
    g = build_grid(p, w)
    acc = g.reason.value_counts()
    log = ["# Step 5.5 - MICE log", "", "Cells in the active span of each domestic market x commodity series (national gap months excluded):",
           "```", acc.to_string(), "```",
           f"Removed-by-cleaning cells among targets: {int((g.reason.eq('TARGET') & g.row_exists).sum()):,}; truly unreported: "
           f"{int((g.reason.eq('TARGET') & ~g.row_exists).sum()):,}"]

    # ---------- masking test: hide 5% of observed values that look like targets (internal, traded months) ----------
    rng = np.random.default_rng(SEED)
    cand = g.index[(g.reason == "observed") & (g.n_mk >= MIN_MARKETS)]
    mask = rng.choice(cand, size=int(0.05 * len(cand)), replace=False)
    gm = g.copy()
    gm.loc[mask, "y_obs"] = np.nan
    gm.loc[mask, "reason"] = "MASKED"
    gm["premium"] = (gm.y_obs - gm.nat).groupby(gm.mc_id).transform("mean")
    pred = impute_once(gm, seed=1, posterior=False)
    truth = g.loc[mask, "y_obs"]
    err = pred.loc[mask] - truth
    naive = (g.loc[mask, "nat"] + gm.loc[mask, "premium"]) - truth
    carry = gm.groupby("mc_id").y_obs.ffill().loc[mask] - truth
    mt = pd.DataFrame({"method": ["MICE (chained equations)", "national median + series premium", "last observation carried forward"],
                       "RMSE_log_points": [np.sqrt(np.nanmean(err ** 2)), np.sqrt(np.nanmean(naive ** 2)), np.sqrt(np.nanmean(carry ** 2))],
                       "MAE_percent": [100 * np.nanmean(np.abs(np.expm1(err))), 100 * np.nanmean(np.abs(np.expm1(naive))),
                                       100 * np.nanmean(np.abs(np.expm1(carry)))],
                       "n": [int(err.notna().sum()), int(naive.notna().sum()), int(carry.notna().sum())]})
    mt.to_csv(OUT / "masking_test.csv", index=False)
    log += ["", "Masking test (5% of observed prices hidden and re-imputed):", "```", mt.round(4).to_string(index=False), "```"]

    # ---------- M completed datasets ----------
    base_cols = ["mc_id", "ym", "market_key", "gadm_name_2", "commodity_id", "crop", "ph_any", "ph_excess_rain", "ph_drought",
                 "ph_heatwave", "ph_cold"]
    tgt = g.reason.eq("TARGET")
    draws, res1, res2 = [], [], []
    for k in range(M):
        yk = impute_once(g, seed=1000 + k)
        d = g[g.reason.isin(["observed", "TARGET"])][base_cols].copy()
        d["ln_price"] = np.where(g.loc[d.index, "reason"] == "observed", g.loc[d.index, "y_obs"], yk.loc[d.index])
        d["cym_id"] = d.commodity_id.astype(str) + "|" + d.ym
        draws.append(pd.DataFrame({"mc_id": g.loc[tgt, "mc_id"], "ym": g.loc[tgt, "ym"], "imputation": k + 1,
                                   "ln_price_imputed": yk.loc[tgt].round(5)}))
        res1.append(fit(d, ["ph_any"]))
        res2.append(fit(d, ["ph_excess_rain", "ph_drought", "ph_heatwave", "ph_cold"]))
    pd.concat(draws).to_csv(OUT / "imputed_values_long.csv", index=False)

    # complete-case benchmark on the same grid
    cc = g[g.reason == "observed"][base_cols].assign(ln_price=g.loc[g.reason == "observed", "y_obs"])
    cc["cym_id"] = cc.commodity_id.astype(str) + "|" + cc.ym
    rows = []
    for name, res, xs in (("M1_baseline", res1, ["ph_any"]), ("M2_decomposed", res2, ["ph_excess_rain", "ph_drought", "ph_heatwave", "ph_cold"])):
        qs = [r[0][xs].to_numpy() for r in res]
        us = [np.diag(r[1]) for r in res]
        q, se, pv, nu, lam, se_within = rubin(qs, us, res[0][3])
        c_b, c_v, c_n, c_g = fit(cc, xs)
        for i, x in enumerate(xs):
            rows.append(dict(model=name, term=x, mi_coef=q[i], mi_se=se[i], mi_p=pv[i], mi_df=nu[i], frac_missing_info=lam[i],
                             mi_n_obs=res[0][2], cc_coef=c_b[x], cc_se=np.sqrt(np.diag(c_v))[i],
                             cc_p=2 * stats.t.sf(abs(c_b[x] / np.sqrt(np.diag(c_v))[i]), c_g - 1), cc_n_obs=c_n, m=M))
    r = pd.DataFrame(rows)
    r.to_csv(MODELS / "mice_results.csv", index=False)
    imp = pd.concat(draws)
    obsd = g.loc[g.reason == "observed", "y_obs"]
    diag = pd.DataFrame({"set": ["observed", "imputed (all draws)"], "n": [len(obsd), len(imp)],
                         "mean_ln_price": [obsd.mean(), imp.ln_price_imputed.mean()], "sd_ln_price": [obsd.std(), imp.ln_price_imputed.std()]})
    diag.to_csv(OUT / "distribution_check.csv", index=False)
    log += ["", f"Completed datasets: M = {M}; imputed cells per dataset: {int(tgt.sum()):,}; analysis N per dataset: {res1[0][2]:,}",
            "", "Observed vs imputed distribution:", "```", diag.round(4).to_string(index=False), "```",
            "", "Rubin-pooled estimates vs complete-case on the same grid:", "```", r.round(5).to_string(index=False), "```"]
    (OUT / "s055_mice_log.md").write_text("\n".join(log), encoding="utf-8")
    print("\n".join(log))


if __name__ == "__main__":
    main()
