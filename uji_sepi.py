"""uji_sepi.py - Hari sepi: sideways atau searah pelan? Efisiensi arah = |close-open| / (high-low)."""
import os, requests, numpy as np, pandas as pd
from datetime import date, timedelta
key = os.environ["TWELVEDATA_API_KEY"].strip()
j = requests.get("https://api.twelvedata.com/time_series", params={"symbol": "XAU/USD", "interval": "1day",
                 "outputsize": 5000, "timezone": "UTC", "apikey": key}, timeout=90).json()
d = pd.DataFrame(j["values"]); d["datetime"] = pd.to_datetime(d["datetime"]).dt.date
for c in ("open", "high", "low", "close"): d[c] = d[c].astype(float)
d = d.sort_values("datetime").reset_index(drop=True)
d["rg"] = d.high - d.low
d["rasio"] = d.rg / d.rg.shift(1).rolling(20).median()
d["efis"] = (d.close - d.open).abs() / d.rg
# arah searah tren 5 hari sebelumnya?
d["tren5"] = np.sign(d.close.shift(1) - d.close.shift(6))
d["searah"] = np.sign(d.close - d.open) == d.tren5
d = d[d.datetime >= date(2015, 1, 1)].dropna().reset_index(drop=True)
def nth(y, m, wd, n):
    t = date(y, m, 1); t += timedelta((wd - t.weekday()) % 7); return t + timedelta(7 * (n - 1))
def last(y, m, wd):
    t = date(y, m + 1, 1) - timedelta(1); return t - timedelta((t.weekday() - wd) % 7)
lib = set()
for y in range(2015, 2027):
    j4 = date(y, 7, 4); j4 = j4 - timedelta(1) if j4.weekday() == 5 else (j4 + timedelta(1) if j4.weekday() == 6 else j4)
    lib |= {nth(y, 1, 0, 3), nth(y, 2, 0, 3), last(y, 5, 0), j4, nth(y, 9, 0, 1), nth(y, 11, 3, 4)}
    if y >= 2022:
        t = date(y, 6, 19); lib.add(t - timedelta(1) if t.weekday() == 5 else (t + timedelta(1) if t.weekday() == 6 else t))
def ringkas(nama, x):
    e = x.efis
    print(f"{nama:34s} n={len(x):4d} | efisiensi median {e.median()*100:3.0f}% | sideways (<30%) {(e<0.3).mean()*100:3.0f}% | "
          f"searah (>=60%) {(e>=0.6).mean()*100:3.0f}% | ikut tren 5 hari {x.searah.mean()*100:3.0f}% | gerak bersih median {(x.close-x.open).abs().median()*10:4.0f} pip")
print("Efisiensi arah = |close-open| / range harian. 100% = lurus searah, 0% = balik ke harga pembukaan.\n")
ringkas("Semua hari", d)
ringkas("Hari normal (rasio 0,7-1,5x)", d[(d.rasio >= 0.7) & (d.rasio <= 1.5)])
ringkas("Hari sempit (rasio < 0,7x)", d[d.rasio < 0.7])
ringkas("Hari liar (rasio > 1,5x)", d[d.rasio > 1.5])
ringkas("Libur AS", d[d.datetime.isin(lib)])
