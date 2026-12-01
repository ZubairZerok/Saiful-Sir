#!/usr/bin/env python3
"""Live re-check: re-send a random sample of the saved API requests to moa-services.com today and
compare the server's answer with the saved JSON, value by value. Read-only POSTs, the same request
the scraper made (payload taken from the saved file). Uses the token stored in the scraper."""
import glob, json, random, re, sys, time
from pathlib import Path
import requests
REPO = Path(__file__).resolve().parents[1]
src = (REPO / "dam_11_commodity_extractor_FINAL.py").read_text(encoding="utf-8")
TOKEN = re.search(r'return "(eyJ[^"]+)"', src).group(1)
URL = "https://moa-services.com/agri-service/crop-price-info/reports/price-report/market-monthly-price-report"
H = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json", "Content-Type": "application/json",
     "Referer": "https://moa-services.com/market-directory/mothly-average-market-price-report", "User-Agent": "Mozilla/5.0"}
F = ["w_lowestPrice", "w_highestPrice", "w_avgPrice", "r_lowestPrice", "r_highestPrice", "r_avgPrice", "price_date", "cpi_market_commodity_price_id"]
files = [f for f in glob.glob(str(REPO / "dam_output/raw_json/*/*.json")) if json.load(open(f))["response"].get("success")]
random.seed(20261201)
sample = random.sample(files, int(sys.argv[1]) if len(sys.argv) > 1 else 40)
tot = same = rows = 0
out = []
allrows = []
for f in sample:
    saved = json.load(open(f))
    try:
        r = requests.post(URL, json=saved["payload"], headers=H, timeout=60)
        live = r.json()
    except Exception as e:
        out.append(f"{f}: request failed {e!r}"); continue
    a = {x["price_date"]: x for x in saved["response"]["data"]}
    b = {x["price_date"]: x for x in (live.get("data") or [])}
    common = set(a) & set(b)
    for d in set(a) | set(b):
        for k in F:
            allrows.append(dict(file=f"{Path(f).parent.name}/{Path(f).name}", date=d, field=k, in_saved=d in a, in_live=d in b,
                                saved=a.get(d, {}).get(k), live=b.get(d, {}).get(k)))
    diff = [(d, k, a[d].get(k), b[d].get(k)) for d in common for k in F if str(a[d].get(k)) != str(b[d].get(k))]
    tot += 1; rows += len(common); same += (not diff)
    out.append(f"{Path(f).parent.name}/{Path(f).name}: saved {len(a)} rows, live {len(b)} rows, common {len(common)}, "
               f"cells differing {len(diff)}" + (f" e.g. {diff[:2]}" if diff else ""))
    time.sleep(0.5)
rep = "\n".join(out) + f"\n\nSUMMARY: {tot} saved responses re-requested live; {same} identical in every compared field; {rows} price rows compared."
import pandas as pd
D = pd.DataFrame(allrows); D.to_csv(REPO / "DATA_VERIFICATION/output/D_live_api_recheck_cells.csv", index=False)
c = D[D.in_saved & D.in_live]; c = c.assign(differs=c.saved.astype(str) != c.live.astype(str))
rep += "\n\nCells compared (rows present in both): " + str(len(c)) + "\nDiffering cells by field:\n" + c.groupby("field").differs.agg(["sum", "size"]).to_string()
rep += "\nDiffering cells by price month:\n" + c[c.differs].date.str[:7].value_counts().to_string()
rep += "\nRows saved but no longer returned by the server: " + str(D[D.in_saved & ~D.in_live].drop_duplicates(["file", "date"]).shape[0]) + " " + str(D[D.in_saved & ~D.in_live].drop_duplicates(["file", "date"])[["file", "date"]].values.tolist())
rep += "\nRows returned live but not in saved file, by month: " + str(D[~D.in_saved & D.in_live].drop_duplicates(["file", "date"]).date.str[:7].value_counts().to_dict())
(REPO / "DATA_VERIFICATION/output/D_live_api_recheck.txt").write_text(rep, encoding="utf-8")
print(rep)
