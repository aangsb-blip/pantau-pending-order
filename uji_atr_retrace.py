"""uji_atr_retrace.py - 'ATR retrace': ukuran retrace wajar R, lalu 'terpakai %' = kedalaman retrace sekarang / R.
Apakah persen terpakai bisa memberi tahu kapan retrace selesai? Data M1 Twelve Data, tren ambang balik 300 pip."""
import os, requests, numpy as np, pandas as pd
from uji_retrace import ambil
P = 0.1
df = ambil(); h, l, t = df.high.values, df.low.values, df.datetime.values
key = os.environ["TWELVEDATA_API_KEY"].strip()
j = requests.get("https://api.twelvedata.com/time_series", params={"symbol": "XAU/USD", "interval": "1day",
                 "outputsize": 120, "timezone": "UTC", "apikey": key}, timeout=90).json()
dd = pd.DataFrame(j["values"]); dd["datetime"] = pd.to_datetime(dd["datetime"])
for c in ("high", "low", "close"): dd[c] = dd[c].astype(float)
dd = dd.sort_values("datetime").reset_index(drop=True)
tr = pd.concat([dd.high - dd.low, (dd.high - dd.close.shift()).abs(), (dd.low - dd.close.shift()).abs()], axis=1).max(axis=1)
dd["atr"] = tr.rolling(14).mean().shift(1)              # ATR D1 hari-hari sebelumnya
atr_map = dict(zip(dd.datetime.dt.date, dd.atr))
print(f"\nData M1: {df.datetime.iloc[0]} s/d {df.datetime.iloc[-1]} ({len(df)} bar)")
hari_utc = (df.datetime - pd.Timedelta(hours=8)).dt.date.values

# --- kumpulkan episode retrace: (i_mulai, B, arah, kedalaman maks, hasil, jalur kedalaman per bar) ---
eps = []
dir_, A, B, iB = 0, None, None, 0
hi, lo, ihi, ilo = h[0], l[0], 0, 0
for i in range(1, len(df)):
    if dir_ == 0:
        if h[i] > hi: hi, ihi = h[i], i
        if l[i] < lo: lo, ilo = l[i], i
        if hi - lo >= 300 * P:
            dir_ = 1 if ihi > ilo else -1
            A, B, iB = (lo, hi, ihi) if dir_ == 1 else (hi, lo, ilo); m = B; jalur = []
        continue
    baru = h[i] > B if dir_ == 1 else l[i] < B
    if baru:
        d = abs(B - m) / P
        if d >= 50 and abs(B - A) / P >= 300: eps.append(dict(i=iB, iakhir=i, leg=abs(B - A) / P, dalam=d, hasil="lanjut", jalur=jalur))
        B, iB = (h[i] if dir_ == 1 else l[i]), i; m = B; jalur = []; continue
    m = min(m, l[i]) if dir_ == 1 else max(m, h[i])
    dep = abs(B - m) / P; jalur.append(dep)
    if dep >= 300:
        if abs(B - A) / P >= 300: eps.append(dict(i=iB, iakhir=i, leg=abs(B - A) / P, dalam=dep, hasil="balik", jalur=jalur))
        A, B, iB = B, m, i; dir_ = -dir_; m = B; jalur = []
e = pd.DataFrame(eps)
print(f"Episode retrace >= 50 pip dalam tren >= 300 pip: {len(e)} (lanjut {(e.hasil=='lanjut').sum()}, balik {(e.hasil=='balik').sum()})")

# --- ukuran wajar R per episode, hanya dari data SEBELUM episode ---
R = {"Median 20 retrace terakhir": [], "Rata-rata 20 retrace terakhir": [], "0,25 x ATR D1": [], "50% panjang tren": [], "Tetap 150 pip": []}
selesai = []   # (iakhir, dalam) retrace 'lanjut' yang sudah selesai
for k, r in e.iterrows():
    lalu = [d for ia, d in selesai if ia <= r.i][-20:]
    R["Median 20 retrace terakhir"].append(np.median(lalu) if len(lalu) >= 10 else np.nan)
    R["Rata-rata 20 retrace terakhir"].append(np.mean(lalu) if len(lalu) >= 10 else np.nan)
    a = atr_map.get(hari_utc[r.i]); R["0,25 x ATR D1"].append(0.25 * a / P if a and not np.isnan(a) else np.nan)
    R["50% panjang tren"].append(0.5 * r.leg)
    R["Tetap 150 pip"].append(150.0)
    if r.hasil == "lanjut": selesai.append((r.iakhir, r.dalam))
for k, v in R.items(): e[k] = v
ok = e.dropna()
print(f"Episode yang punya semua ukuran: {len(ok)}")

print("\n1) Seberapa rapat retrace yang SELESAI (tren lanjut) berkumpul di sekitar 100% terpakai?")
print("   (makin kecil 'lebar' makin bisa dipercaya; lebar = jarak persentil 25-75 dari kedalaman akhir/R)")
for k in R:
    x = ok[ok.hasil == "lanjut"]; q = x.dalam / x[k]
    print(f"   {k:30s} median akhir {q.median()*100:4.0f}% | p25-p75 {q.quantile(.25)*100:4.0f}-{q.quantile(.75)*100:4.0f}% | lebar {(q.quantile(.75)/q.quantile(.25)):.2f}x | R median {x[k].median():.0f} pip")

print("\n2) Saat retrace sudah terpakai X%, berapa persen yang masih lanjut lebih dalam?")
print("   kolom: n | lewat 100% | lewat 150% | tren BALIK (300 pip)")
for k in R:
    print(f"   {k}")
    for p in (50, 80, 100, 120, 150):
        ada = ok[ok.dalam >= p / 100 * ok[k]]
        if len(ada) < 10: continue
        print(f"     terpakai {p:3d}%: n={len(ada):3d} | >100% {(ada.dalam >= ada[k]).mean()*100:3.0f}% | >150% {(ada.dalam >= 1.5*ada[k]).mean()*100:3.0f}% | balik {(ada.hasil=='balik').mean()*100:3.0f}%")
