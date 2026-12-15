"""
uji_bbma.py - Uji RE-ENTRY BBMA (logika sama dengan BBMA-Oma Ally.mq4 v2) di M15,
dibandingkan RE-ENTRY yang didahului EXTREME/MHV searah di H1 (DIAMOND).

Entry  : close candle RE-ENTRY M15.
SL     : low (BUY) / high (SELL) candle RE-ENTRY, ditambah 0,2 x ATR14 M15.
TP     : 1R / 1.5R / 2R. Maks 48 candle (12 jam), lalu tutup di close.
Konservatif: SL & TP di candle yang sama -> SL.
DIAMOND: ada EXTREME atau MHV searah di candle H1 yang SUDAH TUTUP dalam K jam terakhir.
Data: Twelve Data XAU/USD M15 (5000 bar) + H1 (2000 bar).
"""
import os
import numpy as np
import pandas as pd
import requests

TZ = "Asia/Makassar"
MAKS_UMUR = 20


def ambil(interval, n):
    r = requests.get("https://api.twelvedata.com/time_series", params={
        "symbol": "XAU/USD", "interval": interval, "outputsize": n, "timezone": TZ,
        "apikey": os.environ["TWELVEDATA_API_KEY"].strip()}, timeout=90)
    j = r.json()
    if j.get("status") != "ok":
        raise RuntimeError(f"Twelve Data error: {j.get('code')}")
    df = pd.DataFrame(j["values"])
    df["datetime"] = pd.to_datetime(df["datetime"])
    for c in ("open", "high", "low", "close"):
        df[c] = df[c].astype(float)
    return df.sort_values("datetime").reset_index(drop=True)


def lwma(s, n):
    w = np.arange(1, n + 1, dtype=float)
    return s.rolling(n).apply(lambda x: np.dot(x, w) / w.sum(), raw=True)


def siapkan(df):
    d = df.copy()
    d["m5h"], d["m5l"] = lwma(d.high, 5), lwma(d.low, 5)
    d["m10h"], d["m10l"] = lwma(d.high, 10), lwma(d.low, 10)
    d["mid"] = d.close.rolling(20).mean()
    sd = d.close.rolling(20).std(ddof=0)
    d["top"], d["bot"] = d.mid + 2 * sd, d.mid - 2 * sd
    d["e50"] = d.close.ewm(span=50, adjust=False).mean()
    tr = pd.concat([d.high - d.low, (d.high - d.close.shift()).abs(),
                    (d.low - d.close.shift()).abs()], axis=1).max(axis=1)
    d["atr"] = tr.rolling(14).mean()
    return d.dropna().reset_index(drop=True)


def setup(d):
    """Daftar event per candle (sama dengan HitungSetup di MQL4). Kembalikan list (idx, nama, arah)."""
    ev = []
    extB = extS = csmB = csmS = None
    mhvBdone = mhvSdone = reBdone = reSdone = False
    for i in range(1, len(d)):
        r, p = d.iloc[i], d.iloc[i - 1]
        c, o, h, l = r.close, r.open, r.high, r.low
        if r.m5l < r.bot and not p.m5l < p.bot:
            extB, mhvBdone = i, False; ev.append((i, "EXTREME", 1))
        if r.m5h > r.top and not p.m5h > p.top:
            extS, mhvSdone = i, False; ev.append((i, "EXTREME", -1))
        if extB is not None and not mhvBdone and 2 <= i - extB <= MAKS_UMUR and l <= r.bot and r.m5l >= r.bot and c > r.bot:
            mhvBdone = True; ev.append((i, "MHV", 1))
        if extS is not None and not mhvSdone and 2 <= i - extS <= MAKS_UMUR and h >= r.top and r.m5h <= r.top and c < r.top:
            mhvSdone = True; ev.append((i, "MHV", -1))
        lebar = r.top > p.top and r.bot < p.bot
        if c > r.top and lebar and not p.close > p.top:
            csmB, reBdone, csmS = i, False, None; ev.append((i, "CSM", 1))
        if c < r.bot and lebar and not p.close < p.bot:
            csmS, reSdone, csmB = i, False, None; ev.append((i, "CSM", -1))
        if csmB is not None and not reBdone and 2 <= i - csmB <= MAKS_UMUR and l <= max(r.m5l, r.m10l) \
                and c > o and c > r.m10l and c > r.mid and c > r.e50:
            reBdone = True; ev.append((i, "RE", 1))
        if csmS is not None and not reSdone and 2 <= i - csmS <= MAKS_UMUR and h >= min(r.m5h, r.m10h) \
                and c < o and c < r.m10h and c < r.mid and c < r.e50:
            reSdone = True; ev.append((i, "RE", -1))
    return ev


def hasil_trade(d, i, arah, tp_r):
    r = d.iloc[i]
    entry = r.close
    sl = (r.low - 0.2 * r.atr) if arah == 1 else (r.high + 0.2 * r.atr)
    risk = abs(entry - sl)
    tp = entry + arah * tp_r * risk
    for j in range(i + 1, min(i + 49, len(d))):
        b = d.iloc[j]
        if (b.low <= sl) if arah == 1 else (b.high >= sl):
            return -1.0
        if (b.high >= tp) if arah == 1 else (b.low <= tp):
            return tp_r
    j = min(i + 48, len(d) - 1)
    return (d.close.iloc[j] - entry) * arah / risk


def main():
    m15 = siapkan(ambil("15min", 5000))
    h1 = siapkan(ambil("1h", 2000))
    print(f"M15 {m15.datetime.iloc[0]} s/d {m15.datetime.iloc[-1]} | H1 dari {h1.datetime.iloc[0]}")
    ev15 = setup(m15)
    ev1 = [(h1.datetime.iloc[i] + pd.Timedelta(hours=1), arah)       # waktu candle H1 TUTUP
           for i, n, arah in setup(h1) if n in ("EXTREME", "MHV")]
    ev1 = pd.DataFrame(ev1, columns=["tutup", "arah"])
    re = [(i, arah) for i, n, arah in ev15 if n == "RE"]
    print(f"RE-ENTRY M15: {len(re)} | EXTREME/MHV H1: {len(ev1)}")

    baris = []
    for i, arah in re:
        t_tutup = m15.datetime.iloc[i] + pd.Timedelta(minutes=15)
        row = dict(waktu=m15.datetime.iloc[i], arah="BUY" if arah == 1 else "SELL")
        for k in (4, 8, 12, 24):
            jendela = ev1[(ev1.arah == arah) & (ev1.tutup <= t_tutup) & (ev1.tutup > t_tutup - pd.Timedelta(hours=k))]
            row[f"diamond_{k}j"] = len(jendela) > 0
        for tp in (1.0, 1.5, 2.0):
            row[f"R_tp{tp}"] = hasil_trade(m15, i, arah, tp)
        baris.append(row)
    t = pd.DataFrame(baris)
    t.to_csv("hasil_uji_bbma.csv", index=False)

    def ringkas(x, judul):
        if len(x) == 0:
            print(f"{judul:28s} n=0"); return
        s = " | ".join(f"TP{tp}: menang {(x[f'R_tp{tp}'] > 0).mean()*100:3.0f}% total {x[f'R_tp{tp}'].sum():+6.1f}R"
                       for tp in (1.0, 1.5, 2.0))
        print(f"{judul:28s} n={len(x):3d} | {s}")

    print("\n=== HASIL ===")
    ringkas(t, "Semua RE-ENTRY")
    for k in (4, 8, 12, 24):
        ringkas(t[t[f"diamond_{k}j"]], f"DIAMOND (H1 {k} jam)")
        ringkas(t[~t[f"diamond_{k}j"]], f"  bukan diamond ({k} jam)")
    tengah = len(t) // 2
    print("\n=== Paruh waktu (TP1.5) ===")
    for nama, x in (("paruh 1", t.iloc[:tengah]), ("paruh 2", t.iloc[tengah:])):
        for k in (8, 12):
            dmd = x[x[f"diamond_{k}j"]]
            print(f"{nama} semua {x['R_tp1.5'].sum():+.1f}R (n={len(x)}) | diamond {k}j {dmd['R_tp1.5'].sum():+.1f}R (n={len(dmd)})")


if __name__ == "__main__":
    main()
