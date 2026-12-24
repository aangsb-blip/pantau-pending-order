"""uji_libur2.py - hari libur AS lain + Imlek: sepi atau normal? Rasio range D1 / median 20 hari (UTC)."""
import os, requests, numpy as np, pandas as pd
from datetime import date, timedelta
key = os.environ["TWELVEDATA_API_KEY"].strip()
j = requests.get("https://api.twelvedata.com/time_series", params={"symbol": "XAU/USD", "interval": "1day",
                 "outputsize": 5000, "timezone": "UTC", "apikey": key}, timeout=90).json()
d = pd.DataFrame(j["values"]); d["datetime"] = pd.to_datetime(d["datetime"]).dt.date
for c in ("high", "low"): d[c] = d[c].astype(float)
d = d.sort_values("datetime").reset_index(drop=True)
d["rg"] = d.high - d.low
d["rasio"] = d.rg / d.rg.shift(1).rolling(20).median()
d = d[d.datetime >= date(2015, 1, 1)].reset_index(drop=True)
r = d.set_index("datetime").rasio
def nth(y, m, wd, n):
    t = date(y, m, 1); t += timedelta((wd - t.weekday()) % 7); return t + timedelta(7 * (n - 1))
def last(y, m, wd):
    t = date(y, m + 1, 1) - timedelta(1); return t - timedelta((t.weekday() - wd) % 7)
def amati(t):
    t2 = t - timedelta(1) if t.weekday() == 5 else (t + timedelta(1) if t.weekday() == 6 else t)
    return t2
kat = {"MLK Day (Senin ke-3 Jan)": [], "Presidents Day (Senin ke-3 Feb)": [], "Memorial Day (Senin akhir Mei)": [],
       "Juneteenth (19 Jun, sejak 2022)": [], "Labor Day (Senin pertama Sep)": [], "Imlek: 5 hari dagang pertama": []}
for y in range(2015, 2027):
    kat["MLK Day (Senin ke-3 Jan)"].append(nth(y, 1, 0, 3))
    kat["Presidents Day (Senin ke-3 Feb)"].append(nth(y, 2, 0, 3))
    kat["Memorial Day (Senin akhir Mei)"].append(last(y, 5, 0))
    if y >= 2022: kat["Juneteenth (19 Jun, sejak 2022)"].append(amati(date(y, 6, 19)))
    kat["Labor Day (Senin pertama Sep)"].append(nth(y, 9, 0, 1))
IMLEK = ["2015-02-19","2016-02-08","2017-01-28","2018-02-16","2019-02-05","2020-01-25","2021-02-12","2022-02-01","2023-01-22","2024-02-10","2025-01-29","2026-02-17"]
tg = list(d.datetime)
for s in IMLEK:
    t = pd.Timestamp(s).date()
    kat["Imlek: 5 hari dagang pertama"] += [x for x in tg if x >= t][:5]
print(f"Semua hari: median {d.rasio.median():.2f}x | sempit {(d.rasio<0.7).mean()*100:.0f}% | liar {(d.rasio>1.5).mean()*100:.0f}%")
for k, L in kat.items():
    v = np.array([r[x] for x in L if x in r.index and not np.isnan(r[x])])
    hilang = sum(1 for x in L if x not in r.index)
    print(f"{k:34s} n={len(v):3d} (tidak ada data {hilang}) | median {np.median(v):.2f}x | sempit {(v<0.7).mean()*100:3.0f}% | liar {(v>1.5).mean()*100:3.0f}%")
