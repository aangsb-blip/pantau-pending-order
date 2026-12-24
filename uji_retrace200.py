"""uji_retrace200.py - Retrace sudah 200 pip: berhenti di situ atau lanjut ke 270?
Tren diukur dengan ambang balik 300 pip (M1, Twelve Data). Retrace = jarak dari ujung tren (B) ke titik terdalam
sebelum B tertembus lagi. Tanda 'pantul': setelah retrace >= 200, harga memantul X pip dari titik terdalam."""
import numpy as np, pandas as pd
from uji_retrace import ambil
P = 0.1
df = ambil(); h, l, t = df.high.values, df.low.values, df.datetime.values
print(f"\nData M1: {df.datetime.iloc[0]} s/d {df.datetime.iloc[-1]} ({len(df)} bar)")
eps = []          # (leg, kedalaman maks, hasil)
pant = {30: [], 50: [], 80: []}   # per X: list hasil setelah pantul (True = tetap sampai 270)
dir_, A, B = 0, None, None
hi, lo, ihi, ilo = h[0], l[0], 0, 0
for i in range(1, len(df)):
    if dir_ == 0:
        if h[i] > hi: hi, ihi = h[i], i
        if l[i] < lo: lo, ilo = l[i], i
        if hi - lo >= 300 * P:
            dir_ = 1 if ihi > ilo else -1
            A, B = (lo, hi) if dir_ == 1 else (hi, lo)
            m = B; pts = {x: None for x in pant}
        continue
    if dir_ == 1:
        if h[i] > B:
            d = (B - m) / P
            if d >= 50: eps.append(((B - A) / P, d, "baru"))
            for x, v in pts.items():
                if v is not None: pant[x].append(v)
            B = h[i]; m = B; pts = {x: None for x in pant}; continue
        m = min(m, l[i]); dep = (B - m) / P; naik_balik = (h[i] - m) / P
    else:
        if l[i] < B:
            d = (m - B) / P
            if d >= 50: eps.append(((A - B) / P, d, "baru"))
            for x, v in pts.items():
                if v is not None: pant[x].append(v)
            B = l[i]; m = B; pts = {x: None for x in pant}; continue
        m = max(m, h[i]); dep = (m - B) / P; naik_balik = (m - l[i]) / P
    # tanda pantul setelah retrace >= 200 dan belum 270
    for x in pant:
        if pts[x] is None and 200 <= dep < 270 and naik_balik >= x:
            pts[x] = "tunggu"
    for x in pant:
        if pts[x] == "tunggu" and dep >= 270:
            pts[x] = True
    if dep >= 300:   # tren berbalik
        eps.append((abs(B - A) / P, dep, "balik"))
        for x, v in pts.items():
            if v is not None: pant[x].append(True if v in (True, "tunggu") and dep >= 270 else v)
        A, B = B, m; dir_ = -dir_; m = B; pts = {x: None for x in pant}
e = pd.DataFrame(eps, columns=["leg", "dalam", "hasil"])
e = e[e.leg >= 300]
print(f"Retrace >= 50 pip dalam tren >= 300 pip: {len(e)}")
for a in (150, 200, 230, 250):
    s = e[e.dalam >= a]
    print(f"  sudah {a} pip (n={len(s):3d}): lanjut >=270 {(s.dalam>=270).mean()*100:3.0f}% | >=300 (tren balik) {(s.dalam>=300).mean()*100:3.0f}% | berhenti < 270 lalu tren lanjut {(s.dalam<270).mean()*100:3.0f}%")
s = e[(e.dalam >= 200)]
print("  sebaran kedalaman retrace yang sudah >=200: " + ", ".join(f"{q}%: {s.dalam.quantile(q/100):.0f}" for q in (25, 50, 75)))
print("\nSetelah retrace 200-270 memantul X pip dari titik terdalam, apakah masih sampai 270?")
for x, v in pant.items():
    v = [z for z in v if z != None]
    tetap = sum(1 for z in v if z is True); berhenti = sum(1 for z in v if z == "tunggu")
    n = tetap + berhenti
    if n: print(f"  pantul {x:2d} pip: n={n:3d} | tetap ke 270 {tetap/n*100:3.0f}% | berhenti (tren lanjut) {berhenti/n*100:3.0f}%")
