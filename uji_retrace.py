"""
uji_retrace.py - Uji pengamatan retrace XAUUSD di M1:
  retrace 100-200 pip  -> biasanya tren lanjut (kadang sideways 1-2 jam dulu)
  retrace 230-300 pip  -> tanda perubahan tren
  retrace >= 300 pip   -> pasti ganti tren

Cara: zigzag M1 dengan ambang 100 pip (1 pip = 0,1). Gelombang tren A->B minimal 300 pip,
lalu retrace B->C sedalam D pip. Sesudah C:
  LANJUT   : harga menembus B (ujung gelombang) lagi
  BALIK    : gagal menembus B, lalu menembus C (lower high + lower low untuk tren naik)
  SIDEWAYS : dalam 8 jam tidak menembus B maupun C
Dicatat juga berapa lama sampai B tertembus (untuk cek "sideways 1-2 jam dulu").
Data: Twelve Data XAU/USD 1min, ditarik mundur beberapa halaman (~2 bulan).
"""
import os, time
import numpy as np
import pandas as pd
import requests

PIP = 0.1
AMBANG = 100        # pip, ukuran swing minimum zigzag
MIN_LEG = 300       # pip, gelombang tren minimum
HORIZON_JAM = 8
HALAMAN = 13        # 13 x 5000 bar M1


def ambil():
    key = os.environ["TWELVEDATA_API_KEY"].strip()
    semua, akhir = [], None
    for k in range(HALAMAN):
        p = {"symbol": "XAU/USD", "interval": "1min", "outputsize": 5000,
             "timezone": "Asia/Makassar", "apikey": key}
        if akhir:
            p["end_date"] = akhir
        j = requests.get("https://api.twelvedata.com/time_series", params=p, timeout=90).json()
        if j.get("status") != "ok":
            print("Berhenti di halaman", k, j.get("code"), j.get("message", "")[:80])
            break
        df = pd.DataFrame(j["values"])
        semua.append(df)
        akhir = df["datetime"].iloc[-1]           # paling lama di halaman ini
        print("halaman", k, df["datetime"].iloc[-1], "->", df["datetime"].iloc[0])
        time.sleep(8)                              # batas 8 permintaan/menit
    df = pd.concat(semua).drop_duplicates("datetime")
    df["datetime"] = pd.to_datetime(df["datetime"])
    for c in ("open", "high", "low", "close"):
        df[c] = df[c].astype(float)
    return df.sort_values("datetime").reset_index(drop=True)


def zigzag(h, l, ambang):
    """Swing (indeks, harga, tipe +1 high / -1 low) dengan ambang absolut."""
    sw, arah = [], 0
    hi, hi_i, lo, lo_i = h[0], 0, l[0], 0
    for i in range(1, len(h)):
        if arah == 0:
            if h[i] > hi: hi, hi_i = h[i], i
            if l[i] < lo: lo, lo_i = l[i], i
            if hi - lo >= ambang:
                if hi_i > lo_i:
                    sw.append((lo_i, lo, -1)); arah = 1
                else:
                    sw.append((hi_i, hi, 1)); arah = -1
        elif arah == 1:
            if h[i] > hi:
                hi, hi_i = h[i], i
            elif hi - l[i] >= ambang:
                sw.append((hi_i, hi, 1)); arah = -1; lo, lo_i = l[i], i
        else:
            if l[i] < lo:
                lo, lo_i = l[i], i
            elif h[i] - lo >= ambang:
                sw.append((lo_i, lo, -1)); arah = 1; hi, hi_i = h[i], i
    return sw


def nasib(df, iC, B, C, naik):
    """Sesudah titik C: LANJUT / BALIK / SIDEWAYS dan menit sampai B tertembus."""
    h, l, t = df.high.values, df.low.values, df.datetime.values
    batas = t[iC] + np.timedelta64(HORIZON_JAM, "h")
    for j in range(iC + 1, len(df)):
        if t[j] > batas:
            return "SIDEWAYS", None
        tembus_B = h[j] > B if naik else l[j] < B
        tembus_C = l[j] < C if naik else h[j] > C
        if tembus_B and tembus_C:
            return "SIDEWAYS", None        # satu candle dua arah: tidak dihitung
        if tembus_B:
            return "LANJUT", (t[j] - t[iC]) / np.timedelta64(1, "m")
        if tembus_C:
            return "BALIK", None
    return None, None


def sesi(jam):
    return "Pagi 07-12" if 7 <= jam < 12 else ("Siang 12-19" if 12 <= jam < 19 else "Malam 19-07")


def main():
    df = ambil()
    print(f"\nData M1: {df.datetime.iloc[0]} s/d {df.datetime.iloc[-1]} ({len(df)} bar)")
    sw = zigzag(df.high.values, df.low.values, AMBANG * PIP)
    sw_kecil = zigzag(df.high.values, df.low.values, 30 * PIP)
    print("swing:", len(sw))
    atr_d = (df.set_index("datetime").resample("1D").agg({"high": "max", "low": "min"})
             .dropna().eval("high-low").rolling(14).mean().shift())
    baris = []
    for k in range(len(sw) - 2):
        (iA, A, tA), (iB, B, tB), (iC, C, tC) = sw[k], sw[k + 1], sw[k + 2]
        S = abs(B - A) / PIP
        if S < MIN_LEG:
            continue
        D = abs(B - C) / PIP
        naik = tB == 1
        hasil, menit = nasib(df, iC, B, C, naik)
        if hasil is None:
            continue
        tgl = pd.Timestamp(df.datetime.iloc[iC]).normalize()
        atr = atr_d.get(tgl, np.nan) / PIP
        # struktur: swing kecil (zigzag 30 pip) di dalam gelombang A->B yang ditembus C,
        # dihitung mundur dari B (higher low terakhir dulu, untuk tren naik)
        jenis = -1 if naik else 1
        kecil = [p for (ix, p, tp) in sw_kecil if iA < ix < iB and tp == jenis]
        struktur = 0
        for pm in reversed(kecil):
            if (C < pm) if naik else (C > pm):
                struktur += 1
            else:
                break
        menit_retrace = (df.datetime.iloc[iC] - df.datetime.iloc[iB]).total_seconds() / 60
        baris.append(dict(waktu=df.datetime.iloc[iC], arah="NAIK" if naik else "TURUN", leg=S, retrace=D,
                          struktur=struktur, menit_retrace=menit_retrace,
                          kecepatan=D / max(menit_retrace, 1), sesi_B=sesi(df.datetime.iloc[iB].hour),
                          retrace_pct=D / S * 100, retrace_atr=D / atr if atr == atr else np.nan,
                          hasil=hasil, menit_lanjut=menit, sesi=sesi(df.datetime.iloc[iC].hour)))
    t = pd.DataFrame(baris)
    t.to_csv("hasil_uji_retrace.csv", index=False)
    tambahan(t)
    adaptif(t)
    skor(t)
    print(f"Gelombang >= {MIN_LEG} pip yang dinilai: {len(t)}\n")

    def tabel(kol, bins, label, judul):
        t["_b"] = pd.cut(t[kol], bins=bins, labels=label, right=False)
        g = t.groupby("_b", observed=False)
        print(f"=== {judul} ===")
        print(f"{'kelompok':14s} {'n':>4s} {'LANJUT':>7s} {'BALIK':>7s} {'SIDEWAYS':>9s}  median menit sampai lanjut")
        for k2, x in g:
            if len(x) == 0:
                print(f"{str(k2):14s} {0:4d}"); continue
            v = x.hasil.value_counts(normalize=True) * 100
            m = x.menit_lanjut.dropna()
            print(f"{str(k2):14s} {len(x):4d} {v.get('LANJUT',0):6.0f}% {v.get('BALIK',0):6.0f}% {v.get('SIDEWAYS',0):8.0f}%  "
                  f"{(f'{m.median():.0f} mnt (>{60} mnt: {(m>60).mean()*100:.0f}%)') if len(m) else '-'}")
        print()

    tabel("retrace", [100, 150, 200, 230, 300, 400, 10000],
          ["100-150", "150-200", "200-230", "230-300", "300-400", "400+"], "Retrace dalam PIP")
    tabel("retrace_pct", [0, 25, 38.2, 50, 61.8, 78.6, 1000],
          ["<25%", "25-38%", "38-50%", "50-62%", "62-79%", "79%+"], "Retrace sebagai % gelombang")
    tabel("retrace_atr", [0, 0.25, 0.4, 0.55, 0.7, 10],
          ["<0.25 ATR", "0.25-0.4", "0.4-0.55", "0.55-0.7", "0.7+ ATR"], "Retrace dibanding ATR D1")
    print("=== Seberapa sering retrace sedalam itu (dari semua gelombang >= 300 pip) ===")
    for x in (100, 200, 230, 300, 400):
        print(f">= {x} pip: {(t.retrace >= x).mean()*100:.0f}%")
    print(f"\nATR D1 rata-rata periode ini: {atr_d.dropna().mean()/PIP:.0f} pip")
    print("\n=== Per sesi (retrace 100-200 vs 230+) ===")
    for s_, x in t.groupby("sesi"):
        a = x[x.retrace < 200]; b = x[x.retrace >= 230]
        f = lambda y: f"lanjut {(y.hasil=='LANJUT').mean()*100:.0f}% balik {(y.hasil=='BALIK').mean()*100:.0f}% (n={len(y)})" if len(y) else "-"
        print(f"{s_:12s} | 100-200: {f(a)} | 230+: {f(b)}")
    paruh = len(t) // 2
    print("\n=== Stabil? (dua paruh waktu, retrace 230+ -> % BALIK) ===")
    for nm, x in (("paruh 1", t.iloc[:paruh]), ("paruh 2", t.iloc[paruh:])):
        y = x[x.retrace >= 230]; z = x[x.retrace < 200]
        print(f"{nm}: 230+ balik {(y.hasil=='BALIK').mean()*100:.0f}% (n={len(y)}) | 100-200 lanjut {(z.hasil=='LANJUT').mean()*100:.0f}% (n={len(z)})")


def tambahan(t):
    f = lambda y: (f"n={len(y):3d} lanjut {(y.hasil=='LANJUT').mean()*100:3.0f}% balik {(y.hasil=='BALIK').mean()*100:3.0f}%"
                   if len(y) else "n=  0")
    print("\n=== Retrace 300+ per sesi (sesi saat retrace terjadi) ===")
    for s_, x in t[t.retrace >= 300].groupby("sesi_B"):
        print(f"{s_:12s} {f(x)}")
    print("\n=== Retrace 230+ per sesi ===")
    for s_, x in t[t.retrace >= 230].groupby("sesi_B"):
        print(f"{s_:12s} {f(x)}")
    print("\n=== Berapa struktur (swing) sebelumnya yang ditembus retrace ===")
    for k in (0, 1, 2, 3):
        x = t[t.struktur == k] if k < 3 else t[t.struktur >= 3]
        print(f"{('3+' if k == 3 else str(k)):3s} struktur: {f(x)}")
    print("   ... khusus retrace 200+:")
    for k in (0, 1, 2, 3):
        y = t[t.retrace >= 200]
        x = y[y.struktur == k] if k < 3 else y[y.struktur >= 3]
        print(f"   {('3+' if k == 3 else str(k)):3s} struktur: {f(x)}")
    print("\n=== Kecepatan retrace (pip per menit) — 'lurus ke bawah' ===")
    for lo_, hi_ in ((200, 300), (230, 10000), (300, 10000)):
        y = t[(t.retrace >= lo_) & (t.retrace < hi_)]
        if len(y) < 4:
            continue
        q = y.kecepatan.median()
        print(f"retrace {lo_}-{hi_ if hi_ < 10000 else '+'}: median {q:.1f} pip/mnt")
        print(f"   cepat (>= {q:.1f}): {f(y[y.kecepatan >= q])}")
        print(f"   pelan (<  {q:.1f}): {f(y[y.kecepatan < q])}")
    for v in (10, 15, 20):
        y = t[(t.retrace >= 200) & (t.kecepatan >= v)]
        print(f"retrace 200+ dengan kecepatan >= {v} pip/mnt: {f(y)}")
    print("\n=== Gabungan: 230+ DAN tembus 3+ struktur, per sesi ===")
    y = t[(t.retrace >= 230) & (t.struktur >= 3)]
    print(f"semua        {f(y)}")
    for s_, x in y.groupby("sesi_B"):
        print(f"{s_:12s} {f(x)}")


def adaptif(t):
    """Walk-forward: aturan 'retrace >= T -> BALIK, kalau tidak LANJUT'.
    T dipilih ulang tiap hari dari hasil N hari sebelumnya, per sesi (cadangan: semua sesi)."""
    x = t[t.hasil.isin(["LANJUT", "BALIK"])].copy()
    x["hari"] = (x.waktu - pd.Timedelta(hours=7)).dt.date          # hari dagang mulai 07:00 WITA
    x["balik"] = x.hasil == "BALIK"
    hari = sorted(x.hari.unique())
    grid = {"pip": ("retrace", list(range(100, 425, 25)), 230),
            "atr": ("retrace_atr", [round(v, 2) for v in np.arange(0.10, 0.65, 0.05)], 0.25)}

    def pilih(train, kol, kandidat, bawaan):
        if len(train) < 5:
            return bawaan
        skor = [((train[kol] >= T) == train.balik).mean() for T in kandidat]
        best = max(skor)
        cocok = [T for T, sk in zip(kandidat, skor) if sk == best]
        return min(cocok, key=lambda T: abs(T - bawaan))

    print("\n=== Kalibrasi otomatis (walk-forward) — akurasi menebak LANJUT/BALIK ===")
    print("Aturan: retrace >= batas -> BALIK. Batas dipilih ulang tiap hari dari N hari sebelumnya.")
    hasil = {}
    for nama, (kol, kandidat, bawaan) in grid.items():
        y = x.dropna(subset=[kol])
        tetap = ((y[kol] >= bawaan) == y.balik)
        hasil[f"TETAP {nama} ({bawaan})"] = (tetap.mean(), len(y), {s_: tetap[y.sesi == s_].mean() for s_ in y.sesi.unique()})
        for N in (1, 3, 5, 10):
            benar, n_, per = [], 0, {}
            for d in hari[1:]:
                idx = hari.index(d)
                lalu = hari[max(0, idx - N):idx]
                hari_ini = y[y.hari == d]
                for s_, ev in hari_ini.groupby("sesi"):
                    tr = y[y.hari.isin(lalu) & (y.sesi == s_)]
                    if len(tr) < 5:
                        tr = y[y.hari.isin(lalu)]
                    T = pilih(tr, kol, kandidat, bawaan)
                    ok = ((ev[kol] >= T) == ev.balik).tolist()
                    benar += ok
                    per.setdefault(s_, []).extend(ok)
            hasil[f"BELAJAR {nama} {N} hari"] = (np.mean(benar), len(benar), {k: np.mean(v) for k, v in per.items()})
        # usul user: pertahankan batas; ubah besok hanya kalau hari ini akurasinya < 60% (per sesi)
        for N in (1, 3):
            T_sesi, benar, per = {}, [], {}
            for d in hari:
                idx = hari.index(d)
                for s_, ev in y[y.hari == d].groupby("sesi"):
                    T = T_sesi.get(s_, bawaan)
                    ok = ((ev[kol] >= T) == ev.balik).tolist()
                    if idx > 0:
                        benar += ok; per.setdefault(s_, []).extend(ok)
                    if np.mean(ok) < 0.6:                     # salah -> kalibrasi untuk besok
                        lalu = hari[max(0, idx - N + 1):idx + 1]
                        tr = y[y.hari.isin(lalu) & (y.sesi == s_)]
                        if len(tr) < 5:
                            tr = y[y.hari.isin(lalu)]
                        T_sesi[s_] = pilih(tr, kol, kandidat, T)
            hasil[f"UBAH-JIKA-SALAH {nama} {N}h"] = (np.mean(benar), len(benar), {k: np.mean(v) for k, v in per.items()})
    sesi_urut = ["Pagi 07-12", "Siang 12-19", "Malam 19-07"]
    print(f"{'cara':26s} {'akurasi':>8s} {'n':>4s}  " + "  ".join(f"{s_[:5]:>6s}" for s_ in sesi_urut))
    for k, (a, n_, per) in hasil.items():
        print(f"{k:26s} {a*100:7.0f}% {n_:4d}  " + "  ".join(f"{per.get(s_, float('nan'))*100:5.0f}%" for s_ in sesi_urut))
    # agresif vs tenang: ATR D1 hari itu dibanding median periode
    y = x.dropna(subset=["retrace_atr"]).copy()
    y["atr_pip"] = y.retrace / y.retrace_atr
    med = y.atr_pip.median()
    print(f"\nPasar agresif (ATR D1 > {med:.0f} pip) vs tenang — batas terbaik dalam pip:")
    for nm, z in (("agresif", y[y.atr_pip > med]), ("tenang", y[y.atr_pip <= med])):
        kandidat = list(range(100, 425, 25))
        sk = [((z.retrace >= T) == z.balik).mean() for T in kandidat]
        print(f"  {nm:8s} n={len(z):3d} batas terbaik {kandidat[int(np.argmax(sk))]} pip (akurasi {max(sk)*100:.0f}%)")


def skor(t):
    """Usul user: pakai batas yang ada; hitung kesalahan; kalau sudah salah K kali -> kalibrasi ulang
    dari N kejadian terakhir (per sesi kalau cukup). Dibandingkan juga kalibrasi tiap kejadian."""
    x = t[t.hasil.isin(["LANJUT", "BALIK"])].sort_values("waktu").reset_index(drop=True)
    x["balik"] = x.hasil == "BALIK"
    grid = {"pip": ("retrace", list(range(100, 425, 25)), 230),
            "atr": ("retrace_atr", [round(v, 2) for v in np.arange(0.10, 0.65, 0.05)], 0.25)}

    def pilih(tr, kol, kandidat, lama):
        if len(tr) < 5:
            return lama
        sk = [((tr[kol] >= T) == tr.balik).mean() for T in kandidat]
        best = max(sk)
        return min([T for T, v in zip(kandidat, sk) if v == best], key=lambda T: abs(T - lama))

    print("\n=== Skor kesalahan: kalibrasi ulang setelah salah K kali (dari N kejadian terakhir) ===")
    print(f"{'cara':34s} {'akurasi':>8s} {'n':>4s} {'kalibrasi':>9s}  Pagi  Siang  Malam")
    for nama, (kol, kandidat, bawaan) in grid.items():
        y = x.dropna(subset=[kol]).reset_index(drop=True)
        y10 = y.iloc[10:]
        tetap = (y10[kol] >= bawaan) == y10.balik
        per = {s_: tetap[y10.sesi == s_].mean() for s_ in y10.sesi.unique()}
        print(f"{'TETAP '+nama+' '+str(bawaan):34s} {tetap.mean()*100:7.0f}% {len(y10):4d} {0:9d}  "
              + "  ".join(f"{per.get(s_, np.nan)*100:4.0f}%" for s_ in ("Pagi 07-12", "Siang 12-19", "Malam 19-07")))
        for mode in ("total", "beruntun"):
            for K in (3, 5):
                for N in (10, 20, 30):
                    T = {}; salah = {}; benar = []; kal = 0; per = {}
                    for i in range(len(y)):
                        s_ = y.sesi[i]
                        Ti = T.get(s_, bawaan)
                        ok = bool((y[kol][i] >= Ti) == y.balik[i])
                        if i >= 10:
                            benar.append(ok); per.setdefault(s_, []).append(ok)
                        salah[s_] = 0 if (ok and mode == "beruntun") else salah.get(s_, 0) + (0 if ok else 1)
                        if salah[s_] >= K:
                            lalu = y.iloc[max(0, i + 1 - 3 * N):i + 1]
                            tr = lalu[lalu.sesi == s_].tail(N)
                            if len(tr) < 8:
                                tr = y.iloc[max(0, i + 1 - N):i + 1]
                            T[s_] = pilih(tr, kol, kandidat, Ti); salah[s_] = 0; kal += 1
                    print(f"{f'SKOR {nama}: salah {K}x {mode}, N={N}':34s} {np.mean(benar)*100:7.0f}% {len(benar):4d} {kal:9d}  "
                          + "  ".join(f"{np.mean(per.get(s_, [np.nan]))*100:4.0f}%" for s_ in ("Pagi 07-12", "Siang 12-19", "Malam 19-07")))
        for N in (10, 20, 30):
            benar = []
            for i in range(10, len(y)):
                tr = y.iloc[max(0, i - N):i]
                Ti = pilih(tr, kol, kandidat, bawaan)
                benar.append(bool((y[kol][i] >= Ti) == y.balik[i]))
            print(f"{f'TIAP KEJADIAN {nama}, N={N}':34s} {np.mean(benar)*100:7.0f}% {len(benar):4d}")


if __name__ == "__main__":
    main()
