"""
uji_berita.py - Apakah aturan 300 pip (koreksi >= 300 pip dari ujung tren = tren berganti) lebih sering gagal
saat ada berita? Dipisah per sesi (WITA), berita terjadwal, dan lonjakan mendadak (pengganti berita tak terjadwal).

Kejadian : gelombang zigzag 100 pip A->B >= 400 pip, lalu harga terkoreksi >= 300 pip dari B sebelum B tertembus.
Hasil (maks 12 jam sejak koreksi menyentuh 300):
  BERHASIL : koreksi lanjut sampai 450 pip dari B lebih dulu (tren memang berganti)
  GAGAL    : B tertembus lebih dulu (tren lama lanjut)
  lainnya  : tidak jelas
"""
import numpy as np, pandas as pd
from uji_retrace import ambil, zigzag

PIP = 0.1
# waktu WITA (UTC+8). 08:30 ET = 21:30 WITA, 14:00 ET = 03:00 WITA besoknya
BERITA_BESAR = {
    "NFP Okt": "2026-11-06 21:30", "CPI AS Okt": "2026-11-10 21:30", "PPI AS Okt": "2026-11-13 21:30",
    "NFP Nov": "2026-12-04 21:30", "CPI AS Nov": "2026-12-10 21:30", "PPI AS Nov": "2026-12-15 21:30",
    "FOMC Des": "2026-12-10 03:00",
    "CPI China Nov": "2026-12-09 09:30", "BoJ Des": "2026-12-18 11:00",
}

def main():
    df = ambil()
    t = df.datetime.values; h = df.high.values; l = df.low.values
    print(f"\nData M1: {df.datetime.iloc[0]} s/d {df.datetime.iloc[-1]} ({len(df)} bar)")
    berita = pd.to_datetime(pd.Series(BERITA_BESAR)).values
    # klaim pengangguran AS: tiap Kamis 21:30 WITA
    hari = pd.date_range(df.datetime.iloc[0].normalize(), df.datetime.iloc[-1].normalize(), freq="D")
    klaim = np.array([np.datetime64(d + pd.Timedelta(hours=21, minutes=30)) for d in hari if d.weekday() == 3])
    # lonjakan: rentang 15 menit >= 200 pip
    rng15 = (pd.Series(h).rolling(15).max() - pd.Series(l).rolling(15).min()).values / PIP
    lonjak = rng15 >= 300
    print(f"Menit dengan lonjakan >= 300 pip/15 mnt: {lonjak.sum()} | hari berlonjakan: {pd.Series(df.datetime[lonjak].dt.date).nunique()}")

    # kejadian: tren (diukur dengan ambang balik 300 pip) sepanjang >= 400 pip, lalu koreksi 300 pip dari ujungnya
    kej = []
    arah, awal, ujung, iU = 0, (h[0] + l[0]) / 2, None, 0
    hi, lo, ihi, ilo = h[0], l[0], 0, 0
    for i in range(1, len(df)):
        if arah == 0:
            if h[i] > hi: hi, ihi = h[i], i
            if l[i] < lo: lo, ilo = l[i], i
            if hi - lo >= 300 * PIP:
                if ihi > ilo: arah, awal, ujung, iU = 1, lo, hi, ihi
                else:         arah, awal, ujung, iU = -1, hi, lo, ilo
            continue
        if arah == 1:
            if h[i] > ujung: ujung, iU = h[i], i
            elif ujung - l[i] >= 300 * PIP:
                if (ujung - awal) / PIP >= 400: kej.append((iU, ujung, True, i, awal))
                arah, awal, ujung, iU = -1, ujung, l[i], i
        else:
            if l[i] < ujung: ujung, iU = l[i], i
            elif h[i] - ujung >= 300 * PIP:
                if (awal - ujung) / PIP >= 400: kej.append((iU, ujung, False, i, awal))
                arah, awal, ujung, iU = 1, ujung, h[i], i
    rows = []
    for iB, B, naik, iE, A in kej:
        lvl450 = B - 450 * PIP if naik else B + 450 * PIP
        batas = t[iE] + np.timedelta64(12, "h")
        hasil = None
        for m in range(iE + 1, len(df)):
            if t[m] > batas: hasil = "TIDAK_JELAS"; break
            tembusB = (h[m] > B) if naik else (l[m] < B)
            lanjut = (l[m] <= lvl450) if naik else (h[m] >= lvl450)
            if tembusB and lanjut: hasil = "TIDAK_JELAS"; break
            if tembusB: hasil = "GAGAL"; break
            if lanjut: hasil = "BERHASIL"; break
        if hasil is None: continue
        tE = t[iE]
        dekat = lambda arr, a, b: bool(((arr >= tE - np.timedelta64(a, "m")) & (arr <= tE + np.timedelta64(b, "m"))).any())
        ada_besar = dekat(berita, 120, 240)
        nama = [n for n, w in BERITA_BESAR.items() if tE - np.timedelta64(120, "m") <= np.datetime64(pd.Timestamp(w)) <= tE + np.timedelta64(240, "m")]
        ada_klaim = dekat(klaim, 120, 240)
        jendela = (t >= tE - np.timedelta64(60, "m")) & (t <= tE + np.timedelta64(240, "m"))
        ada_lonjak = bool(lonjak[jendela].any())
        jam = pd.Timestamp(tE).hour
        sesi = "Pagi 07-12" if 7 <= jam < 12 else ("Siang 12-19" if 12 <= jam < 19 else "Malam 19-07")
        menit_kor = (tE - t[iB]) / np.timedelta64(1, "m")
        rows.append(dict(waktu=pd.Timestamp(tE), arah_lama="NAIK" if naik else "TURUN", leg=abs(B - A) / PIP,
                         hasil=hasil, sesi=sesi, besar=ada_besar, nama=",".join(nama), klaim=ada_klaim,
                         lonjak=ada_lonjak, cepat=menit_kor <= 30))
    x = pd.DataFrame(rows)
    print(f"\nKejadian koreksi >= 300 pip (tren >= 400 pip): {len(x)}")
    def ringkas(judul, y):
        j = y[y.hasil != "TIDAK_JELAS"]
        if len(y) == 0: print(f"  {judul:38s} n=  0"); return
        b = (j.hasil == "BERHASIL").mean() * 100 if len(j) else 0
        print(f"  {judul:38s} n={len(y):3d} | berhasil {b:3.0f}% | gagal {100-b if len(j) else 0:3.0f}% | tidak jelas {(y.hasil=='TIDAK_JELAS').sum()}")
    ringkas("SEMUA", x)
    for s_ in ("Pagi 07-12", "Siang 12-19", "Malam 19-07"):
        ringkas(s_, x[x.sesi == s_])
    print("Berita terjadwal besar (2 jam sebelum s/d 4 jam sesudah):")
    ringkas("ada berita besar", x[x.besar]); ringkas("tanpa berita besar", x[~x.besar])
    ringkas("ada klaim pengangguran (Kamis)", x[x.klaim & ~x.besar])
    print("Lonjakan >= 300 pip dalam 15 menit (1 jam sebelum s/d 4 jam sesudah):")
    ringkas("ada lonjakan", x[x.lonjak]); ringkas("tanpa lonjakan", x[~x.lonjak])
    print("Koreksi 300 pip tercapai dalam <= 30 menit (tegak lurus):")
    ringkas("cepat <= 30 mnt", x[x.cepat]); ringkas("lebih lambat", x[~x.cepat])
    print("Sesi x lonjakan / berita:")
    for s_ in ("Pagi 07-12", "Siang 12-19", "Malam 19-07"):
        y = x[x.sesi == s_]
        ringkas(f"{s_} tenang (tanpa lonjakan & berita)", y[~y.lonjak & ~y.besar])
        ringkas(f"{s_} ada lonjakan atau berita", y[y.lonjak | y.besar])
    print("\nDaftar kejadian dengan berita besar / lonjakan:")
    for r in x[x.besar | x.lonjak].itertuples():
        print(f"  {r.waktu:%d %b %H:%M} {r.sesi:11s} tren {r.arah_lama:5s} {r.leg:5.0f} -> {r.hasil:11s} {'['+r.nama+']' if r.nama else ''} {'LONJAKAN' if r.lonjak else ''}")

if __name__ == "__main__":
    main()
