"""
uji_tren.py - Seberapa jauh sebuah tren XAUUSD berjalan sebelum berubah arah?
Tren = gelombang zigzag M1. Tren dianggap BERUBAH ARAH kalau harga balik >= AMBANG pip dari ujungnya.
Diuji beberapa ambang (200/300/500 pip) karena definisi "berubah arah" menentukan hasil.
Data: Twelve Data XAU/USD 1min (~2 bulan). 1 pip = 0,1.
"""
import numpy as np, pandas as pd
from uji_retrace import ambil, zigzag, sesi

PIP = 0.1

def main():
    df = ambil()
    print(f"\nData M1: {df.datetime.iloc[0]} s/d {df.datetime.iloc[-1]} ({len(df)} bar)")
    atr_d = (df.set_index("datetime").resample("1D").agg({"high": "max", "low": "min"}).dropna()
             .eval("high-low"))
    print(f"Range harian rata-rata: {atr_d.mean()/PIP:.0f} pip (median {atr_d.median()/PIP:.0f})\n")
    for amb in (200, 300, 500):
        sw = zigzag(df.high.values, df.low.values, amb * PIP)
        rows = []
        for k in range(len(sw) - 1):
            (i0, p0, t0), (i1, p1, t1) = sw[k], sw[k + 1]
            rows.append(dict(pip=abs(p1 - p0) / PIP, arah="NAIK" if t1 == 1 else "TURUN",
                             jam=(df.datetime.iloc[i1] - df.datetime.iloc[i0]).total_seconds() / 3600,
                             mulai=df.datetime.iloc[i0], sesi=sesi(df.datetime.iloc[i0].hour)))
        t = pd.DataFrame(rows)
        q = t.pip.quantile([.25, .5, .75, .9]).round(0)
        print(f"=== Tren berubah arah kalau balik >= {amb} pip  ({len(t)} tren) ===")
        print(f"Rata-rata {t.pip.mean():.0f} pip | median {q[.5]:.0f} | 25% {q[.25]:.0f} | 75% {q[.75]:.0f} | 90% {q[.9]:.0f} | terpanjang {t.pip.max():.0f}")
        for batas in (500, 1000, 1500, 2000):
            print(f"  >= {batas:4d} pip: {(t.pip >= batas).mean()*100:4.0f}%  ({(t.pip >= batas).sum()} tren)")
        print(f"  < 1000 pip: {(t.pip < 1000).mean()*100:.0f}%")
        print(f"  durasi median {t.jam.median():.1f} jam | naik: median {t[t.arah=='NAIK'].pip.median():.0f} pip, turun: median {t[t.arah=='TURUN'].pip.median():.0f} pip")
        print("  per sesi mulai (median pip): " + ", ".join(f"{s} {x.pip.median():.0f} (n={len(x)})" for s, x in t.groupby("sesi")))
        big = t.sort_values("pip", ascending=False).head(5)
        print("  5 tren terbesar: " + "; ".join(f"{r.mulai:%d %b %H:%M} {r.arah} {r.pip:.0f}" for r in big.itertuples()))
        print("  PELUANG BERSYARAT (kalau tren sudah lewat X, berapa persen yang sampai Y):")
        for a in (300, 400, 500, 600, 700, 800, 900, 1000, 1200):
            n = (t.pip >= a).sum()
            if n == 0: continue
            print(f"    lewat {a:4d} (n={n:3d}): " + " | ".join(f">={b} {((t.pip >= b).sum()/n)*100:3.0f}%" for b in (a+100, a+200, a+300, a+500, 1000, 1500) if b > a))
        print()

if __name__ == "__main__":
    main()
