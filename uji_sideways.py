"""
uji_sideways.py - Setelah tren (gelombang >= 300 pip), harga berbolak-balik (sideways) dulu.
Berapa sering tren LANJUT vs BERBALIK, dibedakan menurut lebar sideways-nya (100-an vs 200-an pip)?

Definisi (M1, 1 pip = 0,1):
  Tren      : gelombang zigzag 100 pip A->B, minimal 300 pip.
  Sideways  : DURASI menit pertama sesudah ujung tren B, harga tidak menembus B.
              Kotak = B sampai titik terjauh balikan dalam DURASI itu; lebar kotak = W pip.
  Hasil sesudah kotak terbentuk (maks 8 jam):
    LANJUT : harga menembus B lebih dulu (tren lama lanjut)
    BALIK  : harga keluar dari sisi seberang kotak dan bergerak lagi minimal sejauh W (tren berubah arah)
    lainnya: tidak jelas (tidak dihitung)
  Kalau dalam DURASI itu harga sudah menembus B -> "langsung lanjut tanpa sideways" (dicatat terpisah).
"""
import numpy as np, pandas as pd
from uji_retrace import ambil, zigzag, sesi

PIP = 0.1

def nilai(df, iB, B, naik, durasi):
    t, h, l = df.datetime.values, df.high.values, df.low.values
    batas = t[iB] + np.timedelta64(durasi, "m")
    j = iB + 1
    ujung = B
    while j < len(df) and t[j] <= batas:
        if (h[j] > B) if naik else (l[j] < B):
            return "LANGSUNG", None, None
        ujung = min(ujung, l[j]) if naik else max(ujung, h[j])
        j += 1
    W = abs(B - ujung) / PIP
    if W <= 0:
        return None, None, None
    target_balik = ujung - W * PIP if naik else ujung + W * PIP
    akhir = t[iB] + np.timedelta64(durasi + 480, "m")
    for k in range(j, len(df)):
        if t[k] > akhir:
            return "TIDAK_JELAS", W, None
        lanjut = (h[k] > B) if naik else (l[k] < B)
        balik = (l[k] <= target_balik) if naik else (h[k] >= target_balik)
        if lanjut and balik:
            return "TIDAK_JELAS", W, None
        if lanjut:
            return "LANJUT", W, (t[k] - t[iB]) / np.timedelta64(1, "m")
        if balik:
            return "BALIK", W, (t[k] - t[iB]) / np.timedelta64(1, "m")
    return None, None, None

def main():
    df = ambil()
    print(f"\nData M1: {df.datetime.iloc[0]} s/d {df.datetime.iloc[-1]} ({len(df)} bar)")
    sw = zigzag(df.high.values, df.low.values, 100 * PIP)
    for durasi in (60, 30, 120):
        rows = []
        for k in range(len(sw) - 1):
            (iA, A, _), (iB, B, tB) = sw[k], sw[k + 1]
            if abs(B - A) / PIP < 300:
                continue
            naik = tB == 1
            hasil, W, menit = nilai(df, iB, B, naik, durasi)
            if hasil is None:
                continue
            rows.append(dict(hasil=hasil, W=W, menit=menit, leg=abs(B - A) / PIP,
                             sesi=sesi(df.datetime.iloc[iB].hour)))
        t = pd.DataFrame(rows)
        print(f"\n=== Sideways = {durasi} menit pertama sesudah ujung tren ({len(t)} tren >= 300 pip) ===")
        print(f"Langsung lanjut tanpa sideways (B tertembus dalam {durasi} mnt): {(t.hasil=='LANGSUNG').sum()} ({(t.hasil=='LANGSUNG').mean()*100:.0f}%)")
        x = t[t.hasil.isin(["LANJUT", "BALIK", "TIDAK_JELAS"])].copy()
        x["kel"] = pd.cut(x.W, [0, 50, 150, 250, 350, 10000], labels=["<50", "50-150 (100-an)", "150-250 (200-an)", "250-350", "350+"], right=False)
        print(f"{'lebar sideways':18s} {'n':>4s} {'LANJUT':>7s} {'BALIK':>7s} {'tdk jelas':>9s}  median mnt lanjut/balik")
        for kel, y in x.groupby("kel", observed=False):
            if len(y) == 0:
                print(f"{str(kel):18s} {0:4d}"); continue
            v = y.hasil.value_counts(normalize=True) * 100
            ml = y[y.hasil == "LANJUT"].menit.median(); mb = y[y.hasil == "BALIK"].menit.median()
            print(f"{str(kel):18s} {len(y):4d} {v.get('LANJUT',0):6.0f}% {v.get('BALIK',0):6.0f}% {v.get('TIDAK_JELAS',0):8.0f}%  {ml if ml==ml else 0:.0f}/{mb if mb==mb else 0:.0f}")
        if durasi == 60:
            print("Per sesi (hanya LANJUT vs BALIK):")
            for s_, y in x.groupby("sesi"):
                for kel in ("50-150 (100-an)", "150-250 (200-an)"):
                    z = y[(y.kel == kel) & y.hasil.isin(["LANJUT", "BALIK"])]
                    if len(z):
                        print(f"  {s_:12s} {kel:18s} n={len(z):3d} balik {(z.hasil=='BALIK').mean()*100:.0f}%")
            paruh = len(x) // 2
            for nm, y in (("paruh 1", x.iloc[:paruh]), ("paruh 2", x.iloc[paruh:])):
                for kel in ("50-150 (100-an)", "150-250 (200-an)"):
                    z = y[(y.kel == kel) & y.hasil.isin(["LANJUT", "BALIK"])]
                    if len(z):
                        print(f"  {nm} {kel:18s} n={len(z):3d} balik {(z.hasil=='BALIK').mean()*100:.0f}%")

if __name__ == "__main__":
    main()
