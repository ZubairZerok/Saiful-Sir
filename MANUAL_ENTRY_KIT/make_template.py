"""Builds the Excel template for manual data entry (manual_entry_template.xlsx).

Sheets
  নির্দেশিকা      - entry rules (Bangla)
  দাম_এন্ট্রি      - price entry, one row per table row on the DAM 'commodity wise report' page
  উৎপাদন_BBS      - district crop area / production from BBS yearbooks
  তালিকা          - drop-down lists (district, commodity, price type exactly as written on the website)
Built-in checks: drop-downs, numeric limits, and a live 'average = (low+high)/2' check column
(on the DAM website the average equals the midpoint in 100% of rows, so a mismatch flags a typo).
"""
import json
import re
from pathlib import Path
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.formatting.rule import FormulaRule

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
xw = pd.read_csv(REPO / "PAPER_1_FINAL/data/raw/crosswalks/historical_district_bn_to_gadm.csv")
DISTRICTS = sorted(xw.district_name_bn.tolist())
COMMODITIES = ["পেঁয়াজ - দেশী", "পেঁয়াজ (নতুন)", "পেঁয়াজ - আমদানিকৃত", "আলু (দেশী)", "আলু (দেশী) - নতুন", "আলু (হল্যান্ড) - সাদা",
               "আলু (হল্যান্ড)", "আলু (হল্যান্ড) - লাল (পুরাতন)", "আলু (হল্যান্ড) - লাল", "মিষ্টি আলু",
               "বেগুন - উচ্চ মানসম্পন্ন", "বেগুন - সাধারণ মানসম্পন্ন"]
PTYPES = ["পাইকারী", "খুচরা", "উৎপাদক"]
DIVISIONS = ["ঢাকা", "চট্টগ্রাম", "রাজশাহী", "খুলনা", "বরিশাল", "সিলেট", "রংপুর", "ময়মনসিংহ"]
HEAD = PatternFill("solid", fgColor="12324F")
WARN = PatternFill("solid", fgColor="FCECEA")

wb = Workbook()
ins = wb.active
ins.title = "নির্দেশিকা"
lines = [
    "ম্যানুয়াল ডেটা এন্ট্রি নির্দেশিকা",
    "",
    "১. উৎস: https://market.dam.gov.bd/commodity_wise_report (কৃষি বিপণন অধিদপ্তর)।",
    "২. প্রতিবার একটি মাস: শুরুর তারিখ = মাসের ১ তারিখ, শেষের তারিখ = মাসের শেষ দিন। পণ্য ও মূল্যের ধরন বেছে 'Filter Data' চাপুন।",
    "৩. পর্দার টেবিলের প্রতিটি সারি এখানে একটি সারিতে লিখুন, ঠিক যেমন লেখা আছে, কোনো বানান বদলাবেন না।",
    "৪. 'মাস' কলামে YYYY-MM লিখুন (যেমন 2018-05)। এটা আপনার বেছে নেওয়া মাস।",
    "৫. দাম ইংরেজি অঙ্কে লিখুন, কমা ছাড়া (৪,২৫০.০০ হলে 4250)। ওয়েবসাইটে যেমন আছে, পাইকারি কুইন্টাল প্রতি, খুচরা কেজি প্রতি।",
    "৬. 'চেক' কলাম লাল হলে গড় ≠ (সর্বনিম্ন+সর্বোচ্চ)/২। আবার দেখে নিন, ওয়েবসাইটে গড় সবসময় মাঝামাঝি মান।",
    "৭. প্রতিটি পাতার স্ক্রিনশট বা PDF সংরক্ষণ করুন (Ctrl+P → Save as PDF), ফাইলের নাম 'উৎস ফাইল' কলামে লিখুন।",
    "৮. খালি ঘর খালিই রাখুন। কোনো সংখ্যা আন্দাজে বসাবেন না।",
    "৯. প্রতিদিন কাজ শেষে ফাইলটি নতুন নামে সংরক্ষণ করুন (যেমন entry_2026-12-05.xlsx)।",
    "১০. দ্বিতীয় এন্ট্রি: প্রতি ১০ মাসে ১ মাস আবার নতুন করে এন্ট্রি দিন (অথবা অন্য কাউকে দিয়ে দেওয়ান)। reconcile স্ক্রিপ্ট দুটো মিলিয়ে ভুলের হার বের করবে।",
]
for i, t in enumerate(lines, 1):
    ins.cell(row=i, column=1, value=t)
ins["A1"].font = Font(bold=True, size=14)
ins.column_dimensions["A"].width = 140

ls = wb.create_sheet("তালিকা")
for c, (title, vals) in enumerate((("বিভাগ", DIVISIONS), ("জেলা", DISTRICTS), ("পণ্যদ্রব্য", COMMODITIES), ("মূল্যের ধরণ", PTYPES)), 1):
    ls.cell(row=1, column=c, value=title).font = Font(bold=True)
    for r, v in enumerate(vals, 2):
        ls.cell(row=r, column=c, value=v)
    ls.column_dimensions[chr(64 + c)].width = 30

ws = wb.create_sheet("দাম_এন্ট্রি", 1)
cols = ["মাস (YYYY-MM)", "বিভাগ", "জেলা", "উপজেলা", "মার্কেট", "পণ্যদ্রব্য", "মূল্যের ধরণ", "বছর", "সর্বনিম্ন মূল্য", "সর্বোচ্চ মূল্য",
        "গড় মূল্য", "চেক", "উৎস ফাইল (স্ক্রিনশট/PDF)", "এন্ট্রিকারী", "এন্ট্রির তারিখ", "মন্তব্য"]
widths = [14, 12, 16, 18, 22, 28, 12, 8, 14, 14, 12, 14, 26, 14, 14, 30]
for c, (h, wd) in enumerate(zip(cols, widths), 1):
    cell = ws.cell(row=1, column=c, value=h)
    cell.font = Font(bold=True, color="FFFFFF")
    cell.fill = HEAD
    cell.alignment = Alignment(wrap_text=True, vertical="center")
    ws.column_dimensions[cell.column_letter].width = wd
ws.freeze_panes = "A2"
N = 20000
for r in range(2, N + 2):
    ws.cell(row=r, column=12, value=f'=IF(OR(I{r}="",J{r}="",K{r}=""),"",IF(ABS(K{r}-(I{r}+J{r})/2)<=0.01,"ঠিক","মিলছে না"))')
    ws.cell(row=r, column=8, value=f'=IF(A{r}="","",VALUE(LEFT(A{r},4)))')


def dv_list(rng, src):
    dv = DataValidation(type="list", formula1=src, allow_blank=True, showErrorMessage=True,
                        errorTitle="তালিকার বাইরে", error="তালিকা থেকে বেছে নিন (ওয়েবসাইটে যেমন লেখা)।")
    ws.add_data_validation(dv)
    dv.add(rng)


dv_list(f"B2:B{N + 1}", f"তালিকা!$A$2:$A${len(DIVISIONS) + 1}")
dv_list(f"C2:C{N + 1}", f"তালিকা!$B$2:$B${len(DISTRICTS) + 1}")
dv_list(f"F2:F{N + 1}", f"তালিকা!$C$2:$C${len(COMMODITIES) + 1}")
dv_list(f"G2:G{N + 1}", f"তালিকা!$D$2:$D${len(PTYPES) + 1}")
num = DataValidation(type="decimal", operator="between", formula1="0", formula2="200000", allow_blank=True, showErrorMessage=True,
                     errorTitle="সংখ্যা ভুল", error="০ থেকে ২,০০,০০০-এর মধ্যে ইংরেজি অঙ্কে লিখুন।")
ws.add_data_validation(num)
num.add(f"I2:K{N + 1}")
ym = DataValidation(type="textLength", operator="equal", formula1="7", allow_blank=True, showErrorMessage=True,
                    errorTitle="মাসের ফরম্যাট", error="YYYY-MM লিখুন, যেমন 2018-05")
ws.add_data_validation(ym)
ym.add(f"A2:A{N + 1}")
ws.conditional_formatting.add(f"L2:L{N + 1}", FormulaRule(formula=[f'L2="মিলছে না"'], fill=WARN))
ws.conditional_formatting.add(f"I2:J{N + 1}", FormulaRule(formula=["AND($I2<>\"\",$J2<>\"\",$I2>$J2)"], fill=WARN))

pr = wb.create_sheet("উৎপাদন_BBS", 2)
pcols = ["জেলা", "ফসল (পেঁয়াজ/আলু)", "অর্থবছর (যেমন 2018-19)", "জমির পরিমাণ (একর)", "উৎপাদন (মেট্রিক টন)", "উৎস (বইয়ের নাম, সাল, পৃষ্ঠা)", "এন্ট্রিকারী", "মন্তব্য"]
for c, h in enumerate(pcols, 1):
    cell = pr.cell(row=1, column=c, value=h)
    cell.font = Font(bold=True, color="FFFFFF")
    cell.fill = HEAD
    pr.column_dimensions[cell.column_letter].width = 22
dvp = DataValidation(type="list", formula1=f"তালিকা!$B$2:$B${len(DISTRICTS) + 1}", allow_blank=True)
pr.add_data_validation(dvp)
dvp.add("A2:A5000")
wb.save(HERE / "manual_entry_template.xlsx")
print("saved", HERE / "manual_entry_template.xlsx")
