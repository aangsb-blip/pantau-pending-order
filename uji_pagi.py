"""
uji_pagi.py - Backtest aturan khusus PAGI: jebolnya rentang awal hari (opening range breakout).

Rentang = high/low candle M15 dari 08:00 WITA sampai JAM_AKHIR (tidak termasuk).
Mulai JAM_AKHIR s/d 11:00: tunggu jebol ke atas (BUY) atau ke bawah (SELL). Yang pertama dipakai, satu trade per hari.
Varian yang diuji:
  entry : 'stop'  = buy stop di high rentang / sell stop di low (langsung kena saat tersentuh)
          'close' = tunggu candle M15 close di luar rentang, entry di harga close
  sl    : 'rentang' = sisi seberang rentang | 'tengah' = tengah rentang | 'atr' = 1x ATR M15 dari entry
  tp    : 1.0 / 1.5 / 2.0 R
  arah  : 'ikut' = searah jebol | 'balik' = melawan jebol (anggap jebol pertama = sapuan)
Penilaian konservatif: SL & TP di candle yang sama -> SL. Belum kena sampai 23:45 -> tutup di close (R pecahan).
Data: Twelve Data XAU/USD M15 (5000 bar terakhir ~ 7 minggu).
"""
import os, sys, itertools
import numpy as np
import pandas as pd
import requests

TZ = "Asia/Makassar"
BATAS_ENTRY = (11, 0)


def ambil():
    r = requests.get("https://api.twelvedata.com/time_series", params={
        "symbol": "XAU/USD", "interval": "15min", "outputsize": 5000, "timezone": TZ,
        "apikey": os.environ["TWELVEDATA_API_KEY"].strip()}, timeout=90)
    j = r.json()
    if j.get("status") != "ok":
        raise RuntimeError(f"Twelve Data error: {j.get('code')}")
    df = pd.DataFrame(j["values"])
    df["datetime"] = pd.to_datetime(df["datetime"])
    for c in ("open", "high", "low", "close"):
        df[c] = df[c].astype(float)
    df = df.sort_values("datetime").reset_index(drop=True)
    tr = pd.concat([df.high - df.low, (df.high - df.close.shift()).abs(),
                    (df.low - df.close.shift()).abs()], axis=1).max(axis=1)
    df["atr"] = tr.rolling(14).mean().shift()          # ATR sebelum candle ini
    return df


def satu_hari(h, jam_akhir, entry, sl_mode, tp_r, arah_mode):
    """h: candle 08:00..23:45 satu hari. Hasil (arah, R) atau None."""
    hm = h.datetime.dt.hour * 60 + h.datetime.dt.minute
    rg = h[hm < jam_akhir[0] * 60 + jam_akhir[1]]
    if len(rg) < 2:
        return None
    hi, lo = rg.high.max(), rg.low.min()
    sesudah = h[hm >= jam_akhir[0] * 60 + jam_akhir[1]].reset_index(drop=True)
    batas = BATAS_ENTRY[0] * 60 + BATAS_ENTRY[1]
    for i, b in sesudah.iterrows():
        if b.datetime.hour * 60 + b.datetime.minute >= batas:
            return None
        if entry == "stop":
            naik, turun = b.high >= hi, b.low <= lo
            if naik and turun:
                return None                      # candle menyapu dua sisi: lewati hari ini
            if not (naik or turun):
                continue
            jebol = "BUY" if naik else "SELL"
            harga = hi if naik else lo
        else:
            if b.close > hi:
                jebol, harga = "BUY", b.close
            elif b.close < lo:
                jebol, harga = "SELL", b.close
            else:
                continue
        arah = jebol if arah_mode == "ikut" else ("SELL" if jebol == "BUY" else "BUY")
        beli = arah == "BUY"
        atr = b.atr if not np.isnan(b.atr) else (hi - lo)
        if sl_mode == "rentang":
            sl = (lo if beli else hi) if arah_mode == "ikut" else (harga - atr if beli else harga + atr)
        elif sl_mode == "tengah":
            sl = (hi + lo) / 2 if arah_mode == "ikut" else (harga - (hi - lo) / 2 if beli else harga + (hi - lo) / 2)
        else:
            sl = harga - atr if beli else harga + atr
        risk = abs(harga - sl)
        if risk <= 0:
            return None
        tp = harga + tp_r * risk if beli else harga - tp_r * risk
        # mulai dinilai dari candle entry (stop) atau candle sesudahnya (close)
        mulai = i if entry == "stop" else i + 1
        for _, c in sesudah.iloc[mulai:].iterrows():
            kena_sl = c.low <= sl if beli else c.high >= sl
            kena_tp = c.high >= tp if beli else c.low <= tp
            if kena_sl:
                return arah, -1.0
            if kena_tp:
                return arah, tp_r
        akhir = sesudah.close.iloc[-1]
        return arah, ((akhir - harga) if beli else (harga - akhir)) / risk
    return None


def main():
    df = ambil()
    df["tgl"] = df.datetime.dt.date
    hari = [h[(h.datetime.dt.hour >= 8)].reset_index(drop=True)
            for _, h in df.groupby("tgl") if h.datetime.iloc[0].weekday() <= 4]
    hari = [h for h in hari if len(h) >= 40 and h.datetime.iloc[0].hour == 8]
    print(f"Data {df.datetime.iloc[0]} s/d {df.datetime.iloc[-1]} | hari dagang: {len(hari)}")
    rng = [((h[h.datetime.dt.hour < 9]).high.max() - (h[h.datetime.dt.hour < 9]).low.min()) * 10 for h in hari]
    print(f"Rentang 08:00-09:00 median {np.median(rng):.0f} pip")
    tengah = len(hari) // 2
    hasil = []
    for ja, en, sm, tp, am in itertools.product([(8, 30), (8, 45), (9, 0)], ["stop", "close"],
                                                 ["rentang", "tengah", "atr"], [1.0, 1.5, 2.0], ["ikut", "balik"]):
        rs = [satu_hari(h, ja, en, sm, tp, am) for h in hari]
        r = [x[1] if x else None for x in rs]
        a = [x for x in r[:tengah] if x is not None]
        b = [x for x in r[tengah:] if x is not None]
        semua = a + b
        if len(semua) < 10:
            continue
        hasil.append(dict(rentang=f"08:00-{ja[0]:02d}:{ja[1]:02d}", entry=en, sl=sm, tp=tp, arah=am,
                          n=len(semua), menang=round(sum(x > 0 for x in semua) / len(semua) * 100),
                          total_R=round(sum(semua), 1), rata_R=round(np.mean(semua), 2),
                          paruh1=round(sum(a), 1), paruh2=round(sum(b), 1)))
    t = pd.DataFrame(hasil).sort_values("total_R", ascending=False)
    pd.set_option("display.width", 200)
    print("\n=== 20 TERBAIK ===")
    print(t.head(20).to_string(index=False))
    print("\n=== STABIL (dua paruh sama-sama plus) ===")
    print(t[(t.paruh1 > 0) & (t.paruh2 > 0)].head(20).to_string(index=False))
    print("\n=== RATA-RATA PER FAKTOR (total_R) ===")
    for k in ["rentang", "entry", "sl", "tp", "arah"]:
        print(t.groupby(k).total_R.mean().round(1).to_dict())
    t.to_csv("hasil_uji_pagi.csv", index=False)
    # cek: pagi.py (yang dipakai live) memberi hasil sama dengan baris 'stop tengah 1.0 balik'
    import pagi
    rs, tp, nn = [], 0, 0
    for h in hari:
        tg = h.datetime.iloc[0].date()
        rg = pagi.rentang(df, tg)
        if not rg:
            continue
        s = pagi.simulasi(df, tg, *rg)
        if s["status"] == "SELESAI":
            rs.append(s["r"]); tp += s["hasil"] == "TP"
    print(f"\n=== pagi.py (aturan live) === trade {len(rs)} | TP {tp} | total {sum(rs):+.1f} R")
    for i in range(0, len(rs), max(1, len(rs) // 4 + 1)):
        print(f"  blok {i // (len(rs) // 4 + 1) + 1}: {sum(rs[i:i + len(rs) // 4 + 1]):+.1f} R")


if __name__ == "__main__":
    main()
