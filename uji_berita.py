"""uji_berita.py - ambil candle M1 XAU/USD di sekitar rilis CPI, NFP, FOMC (12 Okt - 12 Des 2026).
Jendela: 60 menit sebelum s/d 180 menit sesudah rilis (UTC). Hasil: berita/<nama>.csv
"""
import os, time, requests, pandas as pd
from datetime import datetime, timedelta

ACARA = [  # (nama, waktu rilis UTC)
    ("CPI_2026-10-14", "2026-10-14 12:30"),
    ("FOMC_2026-10-28", "2026-10-28 18:00"),
    ("NFP_2026-11-06", "2026-11-06 13:30"),
    ("CPI_2026-11-10", "2026-11-10 13:30"),
    ("NFP_2026-12-04", "2026-12-04 13:30"),
    ("FOMC_2026-12-09", "2026-12-09 19:00"),
    ("CPI_2026-12-10", "2026-12-10 13:30"),
    ("NFP_2026-10-02", "2026-10-02 12:30"),   # tambahan (sedikit di luar 2 bulan)
]
os.makedirs("berita", exist_ok=True)
for nama, t in ACARA:
    t0 = datetime.strptime(t, "%Y-%m-%d %H:%M")
    r = requests.get("https://api.twelvedata.com/time_series", params={
        "symbol": "XAU/USD", "interval": "1min", "timezone": "UTC",
        "start_date": (t0 - timedelta(minutes=60)).strftime("%Y-%m-%d %H:%M:%S"),
        "end_date": (t0 + timedelta(minutes=181)).strftime("%Y-%m-%d %H:%M:%S"),
        "outputsize": 5000, "apikey": os.environ["TWELVEDATA_API_KEY"].strip()}, timeout=30)
    j = r.json()
    if j.get("status") != "ok":
        print(nama, "GAGAL", j.get("code"), str(j.get("message", ""))[:100])
    else:
        df = pd.DataFrame(j["values"]).sort_values("datetime")
        df.to_csv(f"berita/{nama}.csv", index=False)
        print(nama, len(df), "bar")
    time.sleep(9)   # batas paket gratis 8 request/menit
