"""cek_harga.py - harga XAU/USD Twelve Data (WITA) untuk dibandingkan dengan chart broker."""
import numpy as np, pandas as pd
import uji_retrace as U
U.HALAMAN = 1
df = U.ambil()
x = df[df.datetime >= "2026-12-22 20:00"].copy()
print(f"\nData: {x.datetime.iloc[0]} s/d {x.datetime.iloc[-1]} ({len(x)} bar M1, WITA)")
for a, b in (("2026-12-22 20:00", "2026-12-23 08:00"), ("2026-12-23 08:00", "2026-12-24 08:00")):
    y = x[(x.datetime >= a) & (x.datetime < b)]
    if len(y):
        ih, il = y.high.idxmax(), y.low.idxmin()
        print(f"{a[5:16]} - {b[5:16]}: high {y.high.max():.2f} ({x.datetime[ih]:%d %H:%M}) | low {y.low.min():.2f} ({x.datetime[il]:%d %H:%M}) | range {(y.high.max()-y.low.min())*10:.0f} pip")
print("\nPer 30 menit (WITA): open high low close | range pip")
r = x.set_index("datetime").resample("30min").agg(dict(open="first", high="max", low="min", close="last")).dropna()
for t, v in r.iterrows():
    print(f"  {t:%d %H:%M}  {v.open:8.2f} {v.high:8.2f} {v.low:8.2f} {v.close:8.2f} | {(v.high-v.low)*10:4.0f}")
print("\nSwing >= 50 pip (WITA):")
sw = U.zigzag(x.high.values, x.low.values, 5.0)
for i, p, tp in sw:
    print(f"  {x.datetime.iloc[i]:%d %H:%M}  {'HIGH' if tp == 1 else 'LOW '} {p:.2f}")
print("\n10 candle M1 terbesar:")
x["rg"] = (x.high - x.low) * 10
for v in x.nlargest(10, "rg").itertuples():
    print(f"  {v.datetime:%d %H:%M}  H {v.high:.2f} L {v.low:.2f}  {v.rg:.0f} pip")
