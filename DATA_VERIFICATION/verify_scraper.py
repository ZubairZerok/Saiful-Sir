#!/usr/bin/env python3
"""Independent, cell-by-cell verification of the DAM scraper output.

Question: does every row of
    DAM_EXPANDED_2026/master/DAM_ALL_COMMODITIES_EXPANDED_2000_2026.csv
come from a real server response saved by the scraper, with every value copied correctly,
and is any server row missing or invented?

Method (nothing from the scraper's own parsing is reused):
  * Historical part (2000-2024, market.dam.gov.bd): re-parse all 300 saved HTML responses
    (raw_html_monthly/) with lxml (the scraper used BeautifulSoup), convert Bengali digits
    independently, and match against (a) the 300 per-month slice CSVs, (b) the combined
    historical CSV, (c) the master CSV - as multisets over every field.
  * API part (2025-2026, moa-services.com): re-read all saved JSON responses
    (dam_output/raw_json/ for the 11 onion/potato commodities, DAM_EXPANDED_2026/raw_json/
    for brinjal) and match every row and every price field against the master CSV.
  * Internal checks: the month echoed inside each HTML file, the year column of each row,
    the commodity-name mapping, the price-type mapping, duplicates, avg vs (low+high)/2.
Outputs go to DATA_VERIFICATION/output/.
"""
import collections
import glob
import json
import os
import re
import unicodedata
from pathlib import Path

import lxml.html
import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
EXP = REPO / "DAM_EXPANDED_2026"
OUT = REPO / "DATA_VERIFICATION" / "output"
OUT.mkdir(parents=True, exist_ok=True)
MASTER = EXP / "master" / "DAM_ALL_COMMODITIES_EXPANDED_2000_2026.csv"
REPORT = []

BN = {ord(a): b for a, b in zip("০১২৩৪৫৬৭৮৯", "0123456789")}


def say(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    REPORT.append(s)


def t(s):
    """normalise text: NFKC, collapse whitespace"""
    if s is None or (isinstance(s, float) and np.isnan(s)):
        return ""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(s))).strip()


def num(s):
    s = t(s).translate(BN).replace(",", "").replace(" ", "")
    if s == "":
        return None
    try:
        return round(float(s), 4)
    except ValueError:
        return "NONNUM:" + s


def f4(x):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return None
    return round(float(x), 4)


# Independent commodity dictionary: exact raw names shown by the website -> DAM commodity id.
# Built from the website's own commodity list (common_dropdowns.json, commodityNameList).
def dam_commodity_names():
    d = json.load(open(REPO / "common_dropdowns.json", encoding="utf-8"))["data"]["commodityNameList"]
    return {int(x["value"]): (t(x["text_bn"]), t(x["text_en"])) for x in d}


# ======================================================================================
# PART A - historical HTML
# ======================================================================================
def parse_html(path):
    raw = open(path, "rb").read()
    doc = lxml.html.fromstring(raw.decode("utf-8"))
    df_ = doc.xpath('//input[@name="date_from"]/@value')
    de_ = doc.xpath('//input[@name="date_end"]/@value')
    tables = doc.xpath("//table")
    rows, bad = [], 0
    header = None
    if tables:
        for i, tr in enumerate(tables[0].xpath(".//tr")):
            cells = [t(c.text_content()) for c in tr.xpath("./th|./td")]
            if i == 0:
                header = cells
                continue
            if not cells:
                continue
            if len(cells) != 10:
                bad += 1
                continue
            rows.append(cells)
    return dict(date_from=df_[0] if df_ else None, date_end=de_[0] if de_ else None, header=header,
                n_tables=len(tables), rows=rows, bad_rows=bad, size=len(raw))


def part_a(cid_names):
    say("\n" + "=" * 90 + "\nPART A - HISTORICAL WEB DATA (market.dam.gov.bd), 2000-2024\n" + "=" * 90)
    files = sorted(glob.glob(str(EXP / "raw_html_monthly" / "dam_raw_*.html")))
    say(f"Saved HTML responses: {len(files)} (expected 300 = 25 years x 12 months)")
    truth, fchk = [], []
    for f in files:
        m = re.search(r"dam_raw_(\d{4})_(\d{2})\.html", f)
        y, mo = int(m.group(1)), int(m.group(2))
        p = parse_html(f)
        last = pd.Period(f"{y}-{mo:02d}").days_in_month
        echo_ok = p["date_from"] == f"{y}-{mo:02d}-01" and p["date_end"] == f"{y}-{mo:02d}-{last:02d}"
        years = collections.Counter(num(r[6]) for r in p["rows"])
        fchk.append(dict(file=os.path.basename(f), year=y, month=mo, echoed_from=p["date_from"], echoed_to=p["date_end"],
                         echo_matches_filename=echo_ok, n_tables=p["n_tables"], header=" | ".join(p["header"] or []),
                         n_rows=len(p["rows"]), malformed_rows=p["bad_rows"],
                         rows_with_wrong_year=sum(v for k, v in years.items() if k != y), bytes=p["size"]))
        for r in p["rows"]:
            truth.append(dict(ym=f"{y}-{mo:02d}", div=r[0], dist=r[1], upz=r[2], mkt=r[3], comm_raw=r[4], ptype_raw=r[5],
                              year_cell=num(r[6]), low=num(r[7]), high=num(r[8]), avg=num(r[9])))
    fchk = pd.DataFrame(fchk)
    fchk.to_csv(OUT / "A1_html_file_checks.csv", index=False)
    truth = pd.DataFrame(truth)
    say(f"A1. Month written INSIDE each HTML (the form echo) equals the file's month: {int(fchk.echo_matches_filename.sum())}/{len(fchk)}")
    say(f"    HTML files with exactly one table and the expected 10-column header: "
        f"{int(((fchk.n_tables == 1) & fchk.header.str.count(r'\|').eq(9)).sum())}/{len(fchk)}")
    say(f"    Malformed table rows (not 10 cells): {int(fchk.malformed_rows.sum())}")
    say(f"    Rows whose 'year' cell differs from the requested year: {int(fchk.rows_with_wrong_year.sum())}")
    say(f"    Months whose HTML returned zero rows: {int((fchk.n_rows == 0).sum())} -> "
        + ", ".join(f"{a}-{b:02d}" for a, b in fchk[fchk.n_rows == 0][['year', 'month']].values))
    say(f"    Total data rows in the 300 HTML responses: {len(truth):,}")
    nonnum = truth[["low", "high", "avg"]].map(lambda v: isinstance(v, str)).any(axis=1)
    say(f"    Rows with a non-numeric price cell: {int(nonnum.sum())}")

    # ---------- A2: commodity and price-type mapping -------------------------------------
    raw_names = truth.comm_raw.value_counts()
    ptypes = truth.ptype_raw.value_counts()
    say(f"\nA2. Distinct commodity names on the website pages: {len(raw_names)}")
    by_bn = collections.defaultdict(list)
    for k, (bn, en) in cid_names.items():
        by_bn[re.sub(r"[\s\-]", "", bn)].append(k)
    mp = []
    for name, n in raw_names.items():
        key = re.sub(r"[\s\-]", "", name)
        ids = by_bn.get(key, [])
        mp.append(dict(raw_name=name, rows=n, ids_in_dam_dropdown=";".join(map(str, ids))))
    mp = pd.DataFrame(mp)
    say(mp.to_string(index=False))
    say(f"    Distinct price-type labels: {dict(ptypes)}")

    # ---------- A3: compare to the 300 slice CSVs (scraper stage 1) ------------------------
    say("\nA3. HTML vs. the scraper's 300 per-month slice CSVs (every row, every field)")
    sl = []
    for f in sorted(glob.glob(str(EXP / "clean_parts" / "monthly_slices" / "dam_monthly_*.csv"))):
        d = pd.read_csv(f, encoding="utf-8-sig", dtype=str, keep_default_na=False)
        if len(d):
            d["file_ym"] = re.search(r"(\d{4})_(\d{2})", f).group(0).replace("_", "-")
            sl.append(d)
    sl = pd.concat(sl, ignore_index=True)
    say(f"    Slice rows: {len(sl):,}   HTML rows: {len(truth):,}")
    KEYF = ["ym", "div", "dist", "upz", "mkt", "comm_raw", "ptype_raw", "low", "high", "avg"]
    s2 = pd.DataFrame(dict(ym=sl.file_ym, div=sl.division_name_bn.map(t), dist=sl.district_name_bn.map(t),
                           upz=sl.upazila_name_bn.map(t), mkt=sl.market_name_bn.map(t), comm_raw=sl.commodity_name_raw_bn.map(t),
                           ptype_raw=sl.price_type_raw_bn.map(t), low=sl.price_low.map(num), high=sl.price_high.map(num),
                           avg=sl.price_avg.map(num), date_ok=(sl.price_date.str[:7] == sl.file_ym),
                           commodity_id=sl.commodity_id.astype(int), price_type=sl.price_type))
    say(f"    Slice rows whose price_date month != file month: {int((~s2.date_ok).sum())}")
    ca = collections.Counter(map(tuple, truth[KEYF].astype(str).values))
    cb = collections.Counter(map(tuple, s2[KEYF].astype(str).values))
    only_html, only_slice = ca - cb, cb - ca
    say(f"    Rows in HTML but not in slices (dropped by scraper): {sum(only_html.values()):,}")
    say(f"    Rows in slices but not in HTML (INVENTED): {sum(only_slice.values()):,}")
    pd.DataFrame([k + (v,) for k, v in only_html.items()], columns=KEYF + ["n"]).to_csv(OUT / "A3_in_html_not_in_slices.csv", index=False)
    pd.DataFrame([k + (v,) for k, v in only_slice.items()], columns=KEYF + ["n"]).to_csv(OUT / "A3_in_slices_not_in_html.csv", index=False)
    if only_html:
        oh = pd.DataFrame([k + (v,) for k, v in only_html.items()], columns=KEYF + ["n"])
        say("    Dropped rows by commodity name:\n" + oh.groupby("comm_raw").n.sum().to_string())

    # mapping actually used by the scraper
    used = s2.groupby(["comm_raw", "commodity_id"]).size().rename("rows").reset_index()
    used["dam_dropdown_ids"] = used.comm_raw.map(lambda x: ";".join(map(str, by_bn.get(re.sub(r"[\s\-]", "", x), []))))
    used["dam_dropdown_names_for_assigned_id"] = used.commodity_id.map(lambda k: " / ".join(cid_names.get(k, ("?", "?"))))
    used.to_csv(OUT / "A3_commodity_mapping_used.csv", index=False)
    say("    Commodity mapping applied by the scraper (raw website name -> id):\n" + used.to_string(index=False))
    pt = s2.groupby(["ptype_raw", "price_type"]).size()
    say("    Price-type mapping applied:\n" + pt.to_string())

    # ---------- A4: combined historical CSV (after the scraper's drop_duplicates) ---------
    say("\nA4. Slices vs. combined historical CSV (clean_parts/dam_historical_monthly_2000_2024.csv)")
    hc = pd.read_csv(EXP / "clean_parts" / "dam_historical_monthly_2000_2024.csv", encoding="utf-8-sig", dtype=str, keep_default_na=False)
    h2 = pd.DataFrame(dict(ym=hc.price_date.str[:7], div=hc.division_name_bn.map(t), dist=hc.district_name_bn.map(t),
                           upz=hc.upazila_name_bn.map(t), mkt=hc.market_name_bn.map(t), comm_raw=hc.commodity_name_raw_bn.map(t),
                           ptype_raw=hc.price_type_raw_bn.map(t), low=hc.price_low.map(num), high=hc.price_high.map(num),
                           avg=hc.price_avg.map(num)))
    cc = collections.Counter(map(tuple, h2[KEYF].astype(str).values))
    d_drop, d_new = cb - cc, cc - cb
    say(f"    Combined rows: {len(hc):,}; removed vs slices: {sum(d_drop.values()):,}; added (INVENTED): {sum(d_new.values()):,}")
    dd = pd.DataFrame([k + (v,) for k, v in d_drop.items()], columns=KEYF + ["n"])
    dd.to_csv(OUT / "A4_rows_removed_by_drop_duplicates.csv", index=False)
    if len(dd):
        exact = sum(v - 1 for k, v in cb.items() if v > 1)
        say(f"    Of these, exact duplicates (identical in every field, incl. price): {exact:,}; "
            f"the rest share location/commodity/type/month/avg but differ in low or high, "
            f"or differ only in the raw commodity name")

    # ---------- A5: master historical segment ---------------------------------------------
    say("\nA5. Combined historical CSV vs. MASTER (historical segment)")
    m = pd.read_csv(MASTER, encoding="utf-8-sig", dtype=str, keep_default_na=False)
    mh = m[m.source_system == "market_dam_web_historical"]
    ptmap = {"wholesale": "পাইকারী", "retail": "খুচরা", "grower": "উৎপাদক"}
    m2 = pd.DataFrame(dict(ym=mh.price_date.str[:7], div=mh.division_name_bn.map(t), dist=mh.district_name_bn.map(t),
                           upz=mh.upazila_name_bn.map(t), mkt=mh.market_name_bn.map(t), commodity_id=mh.commodity_id.astype(int),
                           price_type=mh.price_type, low=mh.standardized_price_low.map(num), high=mh.standardized_price_high.map(num),
                           avg=mh.standardized_price_avg.map(num)))
    # the type-specific columns must equal the standardized ones
    cons = 0
    for p, (a, b, c) in {"wholesale": ("wholesale_price_low", "wholesale_price_high", "wholesale_price_avg"),
                         "retail": ("retail_price_low", "retail_price_high", "retail_price_avg"),
                         "grower": ("grower_price_low", "grower_price_high", "grower_price_avg")}.items():
        s = mh[mh.price_type == p]
        cons += int((s[a].map(num).astype(str) != s.standardized_price_low.map(num).astype(str)).sum()
                    + (s[b].map(num).astype(str) != s.standardized_price_high.map(num).astype(str)).sum()
                    + (s[c].map(num).astype(str) != s.standardized_price_avg.map(num).astype(str)).sum())
    say(f"    Master historical rows: {len(mh):,}; cells where type-specific price != standardized price: {cons}")
    hc2 = h2.assign(commodity_id=hc.commodity_id.astype(int), price_type=hc.price_type)
    K2 = ["ym", "div", "dist", "upz", "mkt", "commodity_id", "price_type", "low", "high", "avg"]
    c1 = collections.Counter(map(tuple, hc2[K2].astype(str).values))
    c2 = collections.Counter(map(tuple, m2[K2].astype(str).values))
    say(f"    Rows in combined CSV missing from master: {sum((c1 - c2).values()):,}; rows in master not in combined CSV (INVENTED): {sum((c2 - c1).values()):,}")

    # ---------- A6: END-TO-END - master vs the raw HTML -----------------------------------
    say("\nA6. END-TO-END: every master historical row vs. the raw HTML")
    # truth with the scraper's own id mapping attached (raw name -> id is 1:1 in practice, checked above)
    name2id = used.groupby("comm_raw").commodity_id.agg(lambda s: sorted(set(s)))
    truth["commodity_id"] = truth.comm_raw.map(lambda x: name2id.get(x, [None])[0])
    truth["price_type"] = truth.ptype_raw.map({"পাইকারী": "wholesale", "পাইকারি": "wholesale", "খুচরা": "retail", "উৎপাদক": "grower"})
    ct = collections.Counter(map(tuple, truth[K2].astype(str).values))
    inv, miss = c2 - ct, ct - c2
    say(f"    Master historical rows found in the raw HTML (all fields equal): {sum((c2 & ct).values()):,} of {len(m2):,}")
    say(f"    Master rows NOT found in any HTML (INVENTED or altered): {sum(inv.values()):,}")
    say(f"    HTML rows NOT in master (lost): {sum(miss.values()):,}")
    pd.DataFrame([k + (v,) for k, v in inv.items()], columns=K2 + ["n"]).to_csv(OUT / "A6_master_rows_not_in_html.csv", index=False)
    pd.DataFrame([k + (v,) for k, v in miss.items()], columns=K2 + ["n"]).to_csv(OUT / "A6_html_rows_not_in_master.csv", index=False)

    # ---------- A7: plausibility of the source numbers themselves -------------------------
    say("\nA7. Arithmetic inside the source pages")
    tr = truth[~nonnum].copy()
    ok = tr.low.notna() & tr.high.notna() & tr.avg.notna()
    mid = (tr.loc[ok, "low"].astype(float) + tr.loc[ok, "high"].astype(float)) / 2
    diff = (tr.loc[ok, "avg"].astype(float) - mid).abs()
    say(f"    Rows where the website's 'average' = (low+high)/2 within 0.01: {int((diff <= 0.01).sum()):,}/{int(ok.sum()):,}")
    say(f"    Rows with low > high on the website itself: {int((tr.loc[ok, 'low'].astype(float) > tr.loc[ok, 'high'].astype(float)).sum())}")
    say(f"    Rows with a zero price on the website itself: {int(((tr.loc[ok, ['low', 'high']].astype(float)) == 0).any(axis=1).sum())}")
    return truth, fchk


# ======================================================================================
# PART B - API JSON
# ======================================================================================
def part_b(cid_names):
    say("\n" + "=" * 90 + "\nPART B - RECENT API DATA (moa-services.com), 2025-2026\n" + "=" * 90)
    rows, nfiles, status = [], 0, collections.Counter()
    for f in glob.glob(str(REPO / "dam_output" / "raw_json" / "*" / "*.json")):
        nfiles += 1
        d = json.load(open(f, encoding="utf-8"))
        mk, cm = int(Path(f).parent.name), int(Path(f).stem)
        pl = d.get("payload", {})
        assert int(pl["market_id"][0]) == mk and int(pl["commodity_id"]) == cm, f
        r = d.get("response", {})
        status[(d.get("http_status"), bool(r.get("success")))] += 1
        for x in r.get("data") or []:
            rows.append(dict(src="11", market_id=mk, commodity_id=int(x["commodity_id"]), file_commodity=cm, date=x["price_date"],
                             wl=f4(x.get("w_lowestPrice") and float(x["w_lowestPrice"])), wh=f4(x.get("w_highestPrice") and float(x["w_highestPrice"])),
                             wa=f4(x.get("w_avgPrice") and float(x["w_avgPrice"])), rl=f4(x.get("r_lowestPrice") and float(x["r_lowestPrice"])),
                             rh=f4(x.get("r_highestPrice") and float(x["r_highestPrice"])), ra=f4(x.get("r_avgPrice") and float(x["r_avgPrice"]))))
    say(f"B1. Onion/potato JSON responses: {nfiles:,}; (http status, success) counts: {dict(status)}")
    nb, bstatus = 0, collections.Counter()
    for f in glob.glob(str(EXP / "raw_json" / "*" / "*" / "*.json")):
        nb += 1
        d = json.load(open(f, encoding="utf-8"))
        mk, cm = int(Path(f).parent.parent.name), int(Path(f).parent.name)
        bstatus[bool(d.get("success"))] += 1
        for x in d.get("data") or []:
            rows.append(dict(src="brinjal", market_id=mk, commodity_id=int(x["commodity_id"]), file_commodity=cm, date=x["price_date"],
                             wl=f4(x.get("w_lowestPrice") and float(x["w_lowestPrice"])), wh=f4(x.get("w_highestPrice") and float(x["w_highestPrice"])),
                             wa=f4(x.get("w_avgPrice") and float(x["w_avgPrice"])), rl=f4(x.get("r_lowestPrice") and float(x["r_lowestPrice"])),
                             rh=f4(x.get("r_highestPrice") and float(x["r_highestPrice"])), ra=f4(x.get("r_avgPrice") and float(x["r_avgPrice"]))))
    say(f"    Brinjal JSON responses: {nb:,}; success counts: {dict(bstatus)}")
    j = pd.DataFrame(rows)
    say(f"    Rows inside the JSON responses: {len(j):,} (onion/potato {int((j.src == '11').sum()):,}, brinjal {int((j.src == 'brinjal').sum()):,})")
    say(f"    JSON rows whose commodity_id differs from the commodity requested: {int((j.commodity_id != j.file_commodity).sum())}")
    dup = j.duplicated(["market_id", "commodity_id", "date"], keep=False)
    say(f"    Same market+commodity+date appearing more than once in the JSON: {int(dup.sum())} rows")

    m = pd.read_csv(MASTER, encoding="utf-8-sig", dtype=str, keep_default_na=False)
    ma = m[m.source_system == "moa_api_recent"]
    mm = pd.DataFrame(dict(market_id=ma.market_id.astype(float).astype(int), commodity_id=ma.commodity_id.astype(int), date=ma.price_date,
                           wl=ma.wholesale_price_low.map(num), wh=ma.wholesale_price_high.map(num), wa=ma.wholesale_price_avg.map(num),
                           rl=ma.retail_price_low.map(num), rh=ma.retail_price_high.map(num), ra=ma.retail_price_avg.map(num)))
    say(f"\nB2. MASTER API rows: {len(mm):,}")
    K = ["market_id", "commodity_id", "date"]
    V = ["wl", "wh", "wa", "rl", "rh", "ra"]
    x = mm.merge(j, on=K, how="outer", suffixes=("_m", "_j"), indicator=True)
    say(f"    Master rows with a matching JSON row (same market, commodity, date): {int((x._merge == 'both').sum()):,}")
    say(f"    Master rows with NO JSON row (INVENTED): {int((x._merge == 'left_only').sum()):,}")
    say(f"    JSON rows missing from master (lost): {int((x._merge == 'right_only').sum()):,}")
    b = x[x._merge == "both"].copy()
    res = []
    for v in V:
        a_, j_ = b[f"{v}_m"].map(lambda z: None if z is None or z == "" else float(z)), b[f"{v}_j"]
        eq = [(p is None and (q is None or q != q)) or (p is not None and q == q and q is not None and abs(p - q) < 1e-6) for p, q in zip(a_, j_)]
        eq = np.array(eq)
        blank_m = a_.isna().values
        res.append(dict(field=v, rows=len(b), identical=int(eq.sum()), blank_in_master_but_present_in_json=int((blank_m & b[f"{v}_j"].notna().values).sum()),
                        different_value=int((~eq & ~blank_m).sum())))
        b[f"{v}_ok"] = eq
    res = pd.DataFrame(res)
    say(res.to_string(index=False))
    for src in ("11", "brinjal"):
        s = b[b.src == src]
        say(f"    [{src}] rows {len(s):,}: all six price fields identical in {int(s[[f'{v}_ok' for v in V]].all(axis=1).sum()):,}")
    bad = b[~b[[f"{v}_ok" for v in V]].all(axis=1)]
    bad.drop(columns="_merge").to_csv(OUT / "B2_api_rows_with_differences.csv", index=False)
    x[x._merge != "both"].to_csv(OUT / "B2_api_rows_unmatched.csv", index=False)
    # the audited tier file used in the paper
    ff = pd.read_csv(REPO / "DAM_ANALYSIS_READY_2026/07_outputs/FULL_FLAGGED/DAM_ALL_11_FULL_FLAGGED.csv", dtype=str, keep_default_na=False)
    f2 = pd.DataFrame(dict(market_id=ff.market_id.astype(int), commodity_id=ff.commodity_id.astype(int), date=ff.price_date,
                           wl=ff.wholesale_price_low.map(num), wh=ff.wholesale_price_high.map(num), wa=ff.wholesale_price_avg.map(num),
                           rl=ff.retail_price_low.map(num), rh=ff.retail_price_high.map(num), ra=ff.retail_price_avg.map(num)))
    j11 = j[j.src == "11"].drop(columns=["src", "file_commodity"])
    y = f2.merge(j11, on=K, how="outer", suffixes=("_f", "_j"), indicator=True)
    yb = y[y._merge == "both"]
    same = np.ones(len(yb), bool)
    for v in V:
        p_, q_ = yb[f"{v}_f"], yb[f"{v}_j"]
        same &= np.array([(p is None and (q is None or q != q)) or (p is not None and q is not None and q == q and abs(p - q) < 1e-6) for p, q in zip(p_, q_)])
    say(f"\nB3. Paper-1 audited file DAM_ALL_11_FULL_FLAGGED.csv ({len(f2):,} rows) vs JSON: matched {int((y._merge == 'both').sum()):,}, "
        f"not in JSON {int((y._merge == 'left_only').sum())}, JSON not in file {int((y._merge == 'right_only').sum())}, all prices identical {int(same.sum()):,}")
    return j, b


def main():
    cid_names = dam_commodity_names()
    truth, fchk = part_a(cid_names)
    j, b = part_b(cid_names)
    (OUT / "VERIFICATION_REPORT.txt").write_text("\n".join(REPORT), encoding="utf-8")




# ======================================================================================
# PART C - independent witnesses: website option list, annual-average pages, blanks
# ======================================================================================
def part_c(truth):
    say("\n" + "=" * 90 + "\nPART C - INDEPENDENT CROSS-CHECKS\n" + "=" * 90)
    # C1: the website's own commodity id list (inside every saved page) vs the scraper's mapping
    used = pd.read_csv(OUT / "A3_commodity_mapping_used.csv")
    opts = {}
    for f in glob.glob(str(EXP / "raw_html_monthly" / "dam_raw_*.html")):
        doc = lxml.html.fromstring(open(f, "rb").read().decode("utf-8"))
        for v in doc.xpath('//select[@name="Commodity_id[]"]/option/@value'):
            if "|" in v:
                k, n = v.split("|", 1)
                opts.setdefault(t(n), set()).add(int(k))
    used["website_option_id"] = used.comm_raw.map(lambda n: ";".join(map(str, sorted(opts.get(t(n), [])))))
    used["agrees"] = used.website_option_id == used.commodity_id.astype(str)
    say("C1. Raw commodity name -> id used by the scraper vs. the id the WEBSITE ITSELF gives that name "
        "(drop-down list stored in each saved page):")
    say(used[["comm_raw", "commodity_id", "website_option_id", "agrees", "rows"]].to_string(index=False))
    used.to_csv(OUT / "C1_commodity_mapping_vs_website.csv", index=False)

    # C2: blanks written as 'nan' - re-match end-to-end treating 'nan' as empty
    m = pd.read_csv(MASTER, encoding="utf-8-sig", dtype=str, keep_default_na=False)
    mh = m[m.source_system == "market_dam_web_historical"]
    fix = lambda s: "" if t(s).lower() == "nan" else t(s)
    m2 = pd.DataFrame(dict(ym=mh.price_date.str[:7], div=mh.division_name_bn.map(fix), dist=mh.district_name_bn.map(fix),
                           upz=mh.upazila_name_bn.map(fix), mkt=mh.market_name_bn.map(fix), commodity_id=mh.commodity_id.astype(int),
                           price_type=mh.price_type, low=mh.standardized_price_low.map(num), high=mh.standardized_price_high.map(num),
                           avg=mh.standardized_price_avg.map(num)))
    K2 = ["ym", "div", "dist", "upz", "mkt", "commodity_id", "price_type", "low", "high", "avg"]
    ct = collections.Counter(map(tuple, truth[K2].astype(str).values))
    c2 = collections.Counter(map(tuple, m2[K2].astype(str).values))
    blank_rows = int((truth["div"] == "").sum())
    say(f"\nC2. Source rows whose division/district/upazila cells are EMPTY on the website: {blank_rows:,}; the master writes these as the text 'nan'.")
    say(f"    Re-matching with 'nan' read as empty: master rows equal to an HTML row in every field: {sum((c2 & ct).values()):,} of {len(m2):,}; "
        f"invented: {sum((c2 - ct).values())}; lost: {sum((ct - c2).values())}")

    # C3: annual-average pages (separate download, never used by the CSV)
    rows = []
    for f in glob.glob(str(EXP / "raw_html" / "hist_*.html")):
        p = parse_html(f)
        for r in p["rows"]:
            rows.append(dict(div=r[0], dist=r[1], upz=r[2], mkt=r[3], comm_raw=r[4], ptype_raw=r[5], year=num(r[6]),
                             a_low=num(r[7]), a_high=num(r[8]), a_avg=num(r[9])))
    ann = pd.DataFrame(rows)
    say(f"\nC3. Independent annual-average pages: {len(glob.glob(str(EXP / 'raw_html' / 'hist_*.html')))} files, {len(ann):,} market-year rows")
    tr = truth.copy()
    tr["year"] = tr.ym.str[:4].astype(float)
    for c in ("low", "high", "avg"):
        tr[c] = tr[c].astype(float)
    G = ["div", "dist", "upz", "mkt", "comm_raw", "ptype_raw", "year"]
    mo = tr.groupby(G).agg(m_avg=("avg", "mean"), m_low=("low", "mean"), m_high=("high", "mean"), n_months=("avg", "size")).reset_index()
    x = ann.merge(mo, on=G, how="outer", indicator=True)
    say(f"    market-years in annual pages: {len(ann):,}; in monthly pages: {len(mo):,}; present in both: {int((x._merge == 'both').sum()):,}; "
        f"only annual: {int((x._merge == 'left_only').sum()):,}; only monthly: {int((x._merge == 'right_only').sum()):,}")
    b = x[x._merge == "both"].copy()
    b["rel_diff"] = (b.m_avg - b.a_avg.astype(float)).abs() / b.a_avg.astype(float).abs().clip(lower=1e-9)
    for lab, s in (("all market-years", b), ("market-years with 12 monthly values", b[b.n_months == 12])):
        say(f"    {lab}: n = {len(s):,}; mean of monthly averages within 0.5% of the website's annual average: "
            f"{(s.rel_diff <= .005).mean():.1%}; within 5%: {(s.rel_diff <= .05).mean():.1%}; median gap {100 * s.rel_diff.median():.3f}%")
    exact1 = b[b.n_months == 1]
    say(f"    market-years with exactly ONE monthly value: n = {len(exact1):,}; monthly value equals the annual value exactly: "
        f"{(exact1.rel_diff < 1e-6).mean():.1%}")
    b.to_csv(OUT / "C3_monthly_vs_annual_pages.csv", index=False)
    return b


def main2():
    cid_names = dam_commodity_names()
    truth, fchk = part_a(cid_names)
    part_b(cid_names)
    part_c(truth)
    (OUT / "VERIFICATION_REPORT.txt").write_text("\n".join(REPORT), encoding="utf-8")


main = main2
if __name__ == "__main__":
    main()
