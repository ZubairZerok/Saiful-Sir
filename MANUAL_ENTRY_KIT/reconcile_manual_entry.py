#!/usr/bin/env python3
"""Double-entry check: compares what was typed by hand (manual_entry_*.xlsx, sheet 'দাম_এন্ট্রি') with an
independent second copy of the same DAM pages, and lists every disagreement for re-checking on the website.

Second copy = the saved server responses (DAM_EXPANDED_2026/raw_html_monthly/*.html), parsed independently.
A disagreement is not automatically a typing error: open the website / screenshot and decide which is right.

    python reconcile_manual_entry.py path/to/manual_entry.xlsx [more files ...]

Output (next to the first input file): reconcile_report.xlsx with sheets
    summary, number_mismatch, typed_not_in_source, source_not_typed, check_column_failed
"""
import re
import sys
import glob
import unicodedata
from pathlib import Path
import numpy as np
import pandas as pd
import lxml.html

REPO = Path(__file__).resolve().parents[1]
BN = {ord(a): b for a, b in zip("০১২৩৪৫৬৭৮৯", "0123456789")}
K = ["ym", "district", "upazila", "market", "commodity", "ptype"]


def t(s):
    if s is None or (isinstance(s, float) and np.isnan(s)):
        return ""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(s))).strip()


def num(s):
    s = t(s).translate(BN).replace(",", "").replace(" ", "")
    try:
        return round(float(s), 2) if s else np.nan
    except ValueError:
        return np.nan


def load_source(months):
    rows = []
    for ym in sorted(months):
        f = REPO / "DAM_EXPANDED_2026" / "raw_html_monthly" / f"dam_raw_{ym[:4]}_{ym[5:7]}.html"
        if not f.exists():
            continue
        doc = lxml.html.fromstring(f.read_bytes().decode("utf-8"))
        for tr in doc.xpath("//table[1]//tr")[1:]:
            c = [t(x.text_content()) for x in tr.xpath("./th|./td")]
            if len(c) == 10:
                rows.append(dict(ym=ym, division=c[0], district=c[1], upazila=c[2], market=c[3], commodity=c[4], ptype=c[5],
                                 low=num(c[7]), high=num(c[8]), avg=num(c[9])))
    return pd.DataFrame(rows)


def main(files):
    man = []
    for f in files:
        d = pd.read_excel(f, sheet_name="দাম_এন্ট্রি", dtype=str)
        d["file"] = Path(f).name
        d["excel_row"] = d.index + 2
        man.append(d)
    m = pd.concat(man, ignore_index=True)
    m = m[m.iloc[:, 0].notna()]
    m = pd.DataFrame(dict(ym=m.iloc[:, 0].map(t), division=m.iloc[:, 1].map(t), district=m.iloc[:, 2].map(t), upazila=m.iloc[:, 3].map(t),
                          market=m.iloc[:, 4].map(t), commodity=m.iloc[:, 5].map(t), ptype=m.iloc[:, 6].map(t),
                          low=m.iloc[:, 8].map(num), high=m.iloc[:, 9].map(num), avg=m.iloc[:, 10].map(num), file=m.file, excel_row=m.excel_row))
    src = load_source(set(m.ym))
    commodities = set(m.commodity)
    ptypes = set(m.ptype)
    src = src[src.commodity.isin(commodities) & src.ptype.isin(ptypes)]
    m["k"] = m.groupby(K).cumcount()
    src["k"] = src.groupby(K).cumcount()
    x = m.merge(src, on=K + ["k"], how="outer", suffixes=("_typed", "_source"), indicator=True)
    both = x[x._merge == "both"].copy()
    diff = np.zeros(len(both), bool)
    for v in ("low", "high", "avg"):
        a, b = both[f"{v}_typed"], both[f"{v}_source"]
        diff |= ~((a.isna() & b.isna()) | (np.abs(a - b) < 0.005))
    mism = both[diff]
    check = m[(np.abs(m.avg - (m.low + m.high) / 2) > 0.01)]
    summ = pd.DataFrame({"item": ["rows typed", "rows matched to a source row", "matched rows with all three prices equal",
                                  "matched rows with a number difference", "typed rows with no source row (check names/month)",
                                  "source rows not typed (in the typed months/commodities/types)", "typed rows failing avg=(low+high)/2",
                                  "error rate (number differences / matched rows)"],
                         "value": [len(m), len(both), int((~diff).sum()), int(diff.sum()), int((x._merge == "left_only").sum()),
                                   int((x._merge == "right_only").sum()), len(check),
                                   f"{diff.mean():.2%}" if len(both) else "n/a"]})
    out = Path(files[0]).with_name("reconcile_report.xlsx")
    with pd.ExcelWriter(out) as w:
        summ.to_excel(w, sheet_name="summary", index=False)
        mism.drop(columns="_merge").to_excel(w, sheet_name="number_mismatch", index=False)
        x[x._merge == "left_only"].drop(columns="_merge").to_excel(w, sheet_name="typed_not_in_source", index=False)
        x[x._merge == "right_only"].drop(columns="_merge").to_excel(w, sheet_name="source_not_typed", index=False)
        check.to_excel(w, sheet_name="check_column_failed", index=False)
    print(summ.to_string(index=False))
    print("report:", out)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
