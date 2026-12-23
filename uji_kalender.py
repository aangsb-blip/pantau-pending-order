"""uji_kalender.py - Apakah hari-hari tertentu (libur, sebelum FOMC, NFP) berulang jadi sepi/liar tiap tahun?
Data D1 XAU/USD Twelve Data (UTC). Ukuran: range hari itu / median range 20 hari sebelumnya."""
import os, time, requests, numpy as np, pandas as pd
from datetime import date, timedelta

key = os.environ["TWELVEDATA_API_KEY"].strip()
j = requests.get("https://api.twelvedata.com/time_series", params={"symbol": "XAU/USD", "interval": "1day",
                 "outputsize": 5000, "timezone": "UTC", "apikey": key}, timeout=90).json()
d = pd.DataFrame(j["values"]); d["datetime"] = pd.to_datetime(d["datetime"]).dt.date
for c in ("open", "high", "low", "close"): d[c] = d[c].astype(float)
d = d.sort_values("datetime").reset_index(drop=True)
d["rg"] = d.high - d.low
d["rasio"] = d.rg / d.rg.shift(1).rolling(20).median()
d = d[d.datetime >= date(2015, 1, 1)].reset_index(drop=True)
print(f"Data D1: {d.datetime.iloc[0]} s/d {d.datetime.iloc[-1]} ({len(d)} hari)")
idx = {t: i for i, t in enumerate(d.datetime)}
TH = range(2015, 2027)

def easter(y):
    a=y%19;b=y//100;c=y%100;dd=b//4;e=b%4;f=(b+8)//25;g=(b-f+1)//3;h=(19*a+b-dd-g+15)%30;i=c//4;k=c%4
    l=(32+2*e+2*i-h-k)%7;m=(a+11*h+22*l)//451;mo=(h+l-7*m+114)//31;da=((h+l-7*m+114)%31)+1
    return date(y,mo,da)
def nth_wd(y, m, wd, n):
    t = date(y, m, 1); t += timedelta((wd - t.weekday()) % 7); return t + timedelta(7 * (n - 1))
def last_wd(y, m, wd):
    t = date(y, m + 1, 1) - timedelta(1) if m < 12 else date(y, 12, 31)
    return t - timedelta((t.weekday() - wd) % 7)
def geser(t, n):  # hari dagang ke-n dari t (n bisa negatif) di data
    if t in idx:
        i = idx[t] + n
    else:
        later = [x for x in d.datetime if x > t]
        if not later: return None
        i = idx[later[0]] + (n if n < 0 else n - 1) + (0 if n < 0 else 1) - 1 if False else idx[later[0]] + n - (1 if n > 0 else 0)
    return d.datetime.iloc[i] if 0 <= i < len(d) else None

FOMC = ["2022-01-26","2022-03-16","2022-05-04","2022-06-15","2022-07-27","2022-09-21","2022-11-02","2022-12-14",
        "2023-02-01","2023-03-22","2023-05-03","2023-06-14","2023-07-26","2023-09-20","2023-11-01","2023-12-13",
        "2024-01-31","2024-03-20","2024-05-01","2024-06-12","2024-07-31","2024-09-18","2024-11-07","2024-12-18",
        "2025-01-29","2025-03-19","2025-05-07","2025-06-18","2025-07-30","2025-09-17","2025-10-29","2025-12-10",
        "2026-01-28","2026-03-18","2026-04-29","2026-06-17","2026-07-29","2026-09-16","2026-10-28","2026-12-09"]
FOMC = [pd.Timestamp(x).date() for x in FOMC]

kat = {}
def tambah(nama, t):
    if t is not None and t in idx: kat.setdefault(nama, []).append(t)
for y in TH:
    for t in (date(y,12,24), date(y,12,26), date(y,12,27), date(y,12,28), date(y,12,29), date(y,12,30), date(y,12,31)):
        tambah("1 Libur Natal-Tahun Baru (24-31 Des)", t)
    for t in (date(y,1,2), date(y,1,3)): tambah("2 Awal Januari (2-3 Jan)", t)
    for t in (date(y,12,15), date(y,12,16), date(y,12,17), date(y,12,18)): tambah("3 Pertengahan Des (15-18 Des)", t)
    tg = nth_wd(y, 11, 3, 4); tambah("4 Thanksgiving AS (Kamis)", tg); tambah("5 Jumat setelah Thanksgiving", tg + timedelta(1))
    e = easter(y); tambah("6 Jumat Agung (Good Friday)", e - timedelta(2)); tambah("7 Senin Paskah", e + timedelta(1))
    j4 = date(y,7,4); j4 = j4 - timedelta(1) if j4.weekday() == 5 else (j4 + timedelta(1) if j4.weekday() == 6 else j4)
    tambah("8 Hari Kemerdekaan AS (4 Jul)", j4)
    for m in range(1, 13):
        nfp = nth_wd(y, m, 4, 1)
        tambah("9 NFP (perkiraan Jumat pertama)", nfp); tambah("10 Kamis sebelum NFP", nfp - timedelta(1))
for f in FOMC:
    if f not in idx: continue
    i = idx[f]
    tambah("11 FOMC: 2 hari sebelum keputusan", d.datetime.iloc[i-2]); tambah("12 FOMC: 1 hari sebelum keputusan", d.datetime.iloc[i-1])
    tambah("13 FOMC: hari keputusan", f)
    if i + 1 < len(d): tambah("14 FOMC: sehari sesudah (pagi Asia ikut)", d.datetime.iloc[i+1])
for t in d.datetime:
    tambah("00 SEMUA HARI", t)
    if t.weekday() == 0: tambah("15 Senin", t)
    if t.weekday() == 4: tambah("16 Jumat", t)

print(f"\n{'Kategori':42s} {'n':>4s} {'median':>7s} {'%sempit':>8s} {'%liar':>6s}   (rasio = range / median 20 hari; sempit < 0,7x, liar > 1,5x)")
for k in sorted(kat, key=lambda s: int(s.split()[0])):
    r = d.set_index("datetime").loc[kat[k], "rasio"].dropna()
    print(f"{k:42s} {len(r):4d} {r.median():6.2f}x {(r<0.7).mean()*100:7.0f}% {(r>1.5).mean()*100:5.0f}%")

print("\nPer tahun - Libur Natal-Tahun Baru (median rasio):")
for y in TH:
    r = d.set_index("datetime").loc[[t for t in kat["1 Libur Natal-Tahun Baru (24-31 Des)"] if t.year == y], "rasio"].dropna()
    if len(r): print(f"  {y}: {r.median():.2f}x (n={len(r)})")
print("\nPer tahun - FOMC 1 hari sebelum vs hari keputusan vs sesudah (median):")
for y in range(2022, 2027):
    a = [d.set_index("datetime").loc[[t for t in kat[k] if t.year == y], "rasio"].median() for k in ("12 FOMC: 1 hari sebelum keputusan", "13 FOMC: hari keputusan", "14 FOMC: sehari sesudah (pagi Asia ikut)")]
    print(f"  {y}: sebelum {a[0]:.2f}x | keputusan {a[1]:.2f}x | sesudah {a[2]:.2f}x")
