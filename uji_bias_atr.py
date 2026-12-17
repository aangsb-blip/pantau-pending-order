"""
uji_bias_atr.py - Putar ulang aturan BIAS ATR_D1_Panel (struktur 3 swing M15 + EMA + vs Open D1, veto)
di data M1 Twelve Data, lalu bandingkan beberapa pilihan EMA.
Pertanyaan: kenapa panel berhari-hari condong SELL saat harga naik?
"""
import numpy as np, pandas as pd
from uji_retrace import ambil

N, NSTR, BUF, MINATR, BATAS = 2, 3, 0.5, 0.3, 96

def ema(s, p):
    return s.ewm(span=p, adjust=False).mean()

def siapkan(m1):
    m1 = m1.set_index("datetime")
    agg = dict(open="first", high="max", low="min", close="last")
    m15 = m1.resample("15min").agg(agg).dropna().reset_index()
    tf = {k: m1.resample(k, origin="start_day").agg(agg).dropna() for k in ("1h", "4h")}
    # hari dagang MT4 (GMT+0) mulai 08:00 WITA
    hari = (m15.datetime - pd.Timedelta(hours=8)).dt.floor("D")
    m15["hari"] = hari
    m15["dopen"] = m15.groupby("hari").open.transform("first")
    tr = pd.concat([m15.high - m15.low, (m15.high - m15.close.shift()).abs(), (m15.low - m15.close.shift()).abs()], axis=1).max(axis=1)
    m15["atr"] = tr.rolling(14).mean().shift(1)
    tutup = m15.datetime + pd.Timedelta(minutes=15)
    for nama, (k, p) in {"H4_50": ("4h", 50), "H1_50": ("1h", 50), "H1_20": ("1h", 20)}.items():
        d = tf[k]; e = ema(d.close, p)
        selesai = d.index + pd.Timedelta(k)
        e = pd.Series(e.values, index=selesai)
        idx = np.searchsorted(e.index.values, tutup.values, side="right") - 1
        e1 = np.where(idx >= 0, e.values[np.clip(idx, 0, None)], np.nan)
        e4 = np.where(idx >= 3, e.values[np.clip(idx - 3, 0, None)], np.nan)
        m15[nama + "_1"], m15[nama + "_4"] = e1, e4
    h, l = m15.high.values, m15.low.values
    fh = np.zeros(len(m15), bool); fl = np.zeros(len(m15), bool)
    for i in range(N, len(m15) - N):
        fh[i] = h[i] > h[i-N:i].max() and h[i] >= h[i+1:i+N+1].max()
        fl[i] = l[i] < l[i-N:i].min() and l[i] <= l[i+1:i+N+1].min()
    m15["fh"], m15["fl"] = fh, fl
    return m15

def bias_seri(m, varian):
    h, l, c = m.high.values, m.low.values, m.close.values
    fh, fl = m.fh.values, m.fl.values
    out = np.zeros(len(m), int); vs_ = np.zeros(len(m), int); ve_ = np.zeros(len(m), int); vo_ = np.zeros(len(m), int)
    swl = np.full(len(m), np.nan); swh = np.full(len(m), np.nan)
    hs, ls = [], []
    for j in range(len(m)):
        k = j - N                       # fraktal di bar k terkonfirmasi saat bar j tutup
        if k >= N:
            if fh[k]: hs.insert(0, h[k]); hs = hs[:NSTR]
            if fl[k]: ls.insert(0, l[k]); ls = ls[:NSTR]
        if len(hs) < NSTR or len(ls) < NSTR:
            continue
        p = c[j]; sH, sL = hs[0], ls[0]; mx, mn = max(hs), min(ls)
        lh, hl = hs[0] < mx, ls[0] > mn
        vS = 1 if p > mx else -1 if p < mn else -1 if p < sL else 1 if p > sH else -1 if (lh and p < sH) else 1 if (hl and p > sL) else 0
        vE = 0
        if varian != "tanpa_EMA":
            e1, e4 = m[varian + "_1"].values[j], m[varian + "_4"].values[j]
            if p > e1 and e1 > e4: vE = 1
            elif p < e1 and e1 < e4: vE = -1
        o = m.dopen.values[j]
        vO = 1 if p > o else -1 if p < o else 0
        sc = vS + vE + vO
        b = 1 if sc >= 2 else -1 if sc <= -2 else 0
        if vS != 0 and b != 0 and b != vS: b = 0
        out[j], vs_[j], ve_[j], vo_[j], swl[j], swh[j] = b, vS, vE, vO, sL, sH
    return out, vs_, ve_, vo_, swl, swh

def nilai_sinyal(m, b, swl, swh):
    h, l, c, a = m.high.values, m.low.values, m.close.values, m.atr.values
    hasil = []
    for j in range(1, len(m) - 1):
        if b[j] == 0 or b[j] == b[j-1] or np.isnan(a[j]):
            continue
        d = b[j]; e = c[j]
        sl = swl[j] - BUF * a[j] if d > 0 else swh[j] + BUF * a[j]
        if d > 0: sl = min(sl, e - MINATR * a[j])
        else:     sl = max(sl, e + MINATR * a[j])
        R = abs(e - sl); tp1, tp2 = e + d * R, e + d * 2 * R
        r = 0.0; kena1 = False
        for k in range(j + 1, min(j + 1 + BATAS, len(m))):
            kenaSL = l[k] <= sl if d > 0 else h[k] >= sl
            if kenaSL: r = 0.0 if kena1 else -1.0; break   # TP1 lalu SL: dianggap BE (setengah ditutup = +0.5)
            if (h[k] >= tp1 if d > 0 else l[k] <= tp1): kena1 = True
            if (h[k] >= tp2 if d > 0 else l[k] <= tp2): r = 2.0; break
        else:
            r = 1.0 if kena1 else 0.0
        if kena1 and r == 0.0: r = 0.5
        hasil.append(dict(waktu=m.datetime.iloc[j], hari=m.hari.iloc[j], arah="BUY" if d > 0 else "SELL", r=r))
    return pd.DataFrame(hasil)

def main():
    m1 = ambil()
    m = siapkan(m1)
    print(f"\nData M15: {m.datetime.iloc[0]} s/d {m.datetime.iloc[-1]} ({len(m)} bar)")
    hari_akhir = sorted(m.hari.unique())[-8:]
    for v in ("H4_50", "H1_50", "H1_20", "tanpa_EMA"):
        b, vS, vE, vO, swl, swh = bias_seri(m, v)
        s = nilai_sinyal(m, b, swl, swh)
        print(f"\n=== EMA {v} ===")
        tot = s.r.sum(); wr = (s.r > 0).mean() * 100
        print(f"Semua: {len(s)} sinyal | BUY {(s.arah=='BUY').sum()} SELL {(s.arah=='SELL').sum()} | untung {wr:.0f}% | total {tot:+.1f}R | rata {s.r.mean():+.2f}R")
        for a in ("BUY", "SELL"):
            z = s[s.arah == a]
            if len(z): print(f"  {a}: {len(z)} sinyal, untung {(z.r>0).mean()*100:.0f}%, total {z.r.sum():+.1f}R")
        z = s[s.hari.isin(hari_akhir)]
        print(f"8 hari terakhir: {len(z)} sinyal, BUY {(z.arah=='BUY').sum()} SELL {(z.arah=='SELL').sum()}, total {z.r.sum():+.1f}R")
        print("  hari        gerak hari  %bar BULL  %bar BEAR  EMA rata  sinyal(R)")
        for hr in hari_akhir:
            msk = (m.hari == hr).values
            g = (m.close[msk].iloc[-1] - m.dopen[msk].iloc[0]) / 0.1
            zz = s[s.hari == hr]
            print(f"  {pd.Timestamp(hr):%d %b}   {g:+7.0f} pip   {(b[msk]==1).mean()*100:5.0f}%     {(b[msk]==-1).mean()*100:5.0f}%    {vE[msk].mean():+.2f}   " +
                  " ".join(f"{r.arah[0]}{r.r:+.1f}" for r in zz.itertuples()))

if __name__ == "__main__":
    main()
