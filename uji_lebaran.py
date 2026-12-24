"""uji_lebaran.py - Apakah Idul Fitri / Idul Adha membuat emas sepi? Rasio range D1 / median 20 hari (UTC)."""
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
tg = list(d.datetime)
FITRI = ["2015-07-17","2016-07-06","2017-06-25","2018-06-15","2019-06-04","2020-05-24","2021-05-13","2022-05-02","2023-04-21","2024-04-10","2025-03-30","2026-03-20"]
ADHA  = ["2015-09-24","2016-09-12","2017-09-01","2018-08-21","2019-08-11","2020-07-31","2021-07-20","2022-07-09","2023-06-28","2024-06-16","2025-06-06","2026-05-27"]
def hari_dagang(t, n):
    """n=0: hari itu kalau hari dagang; n=1: hari dagang pertama sesudahnya; -1: terakhir sebelumnya"""
    if n == 0: return t if t in tg else None
    if n > 0: s = [x for x in tg if x > t]; return s[0] if s else None
    s = [x for x in tg if x < t]; return s[-1] if s else None
print(f"Data D1 {tg[0]} s/d {tg[-1]} | semua hari: median {d.rasio.median():.2f}x, sempit<0,7x {(d.rasio<0.7).mean()*100:.0f}%")
r = d.set_index("datetime").rasio
for nama, L in (("Idul Fitri", FITRI), ("Idul Adha", ADHA)):
    print(f"\n{nama}:")
    kumpul = {k: [] for k in ("sebelum", "hari H", "sesudah")}
    for s in L:
        t = pd.Timestamp(s).date()
        a, h, b = hari_dagang(t, -1), hari_dagang(t, 0), hari_dagang(t, 1)
        row = []
        for k, x in (("sebelum", a), ("hari H", h), ("sesudah", b)):
            if x is not None and not np.isnan(r.get(x, np.nan)):
                kumpul[k].append(r[x]); row.append(f"{k} {x:%d %b} {r[x]:.2f}x")
            else:
                row.append(f"{k} (libur akhir pekan)")
        print(f"  {s}: " + " | ".join(row))
    for k, v in kumpul.items():
        v = np.array(v)
        if len(v): print(f"  RATA {k:8s}: n={len(v):2d} median {np.median(v):.2f}x | sempit {(v<0.7).mean()*100:.0f}% | liar {(v>1.5).mean()*100:.0f}%")
