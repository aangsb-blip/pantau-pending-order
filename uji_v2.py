"""
uji_v2.py - Uji sekarang: seandainya aturan v2 sudah dipakai sejak plan pertama, hasilnya bagaimana?

Plan-plan lama di catatan/plan_log.csv dinilai ulang dari candle M15 Twelve Data:
  A. Semua plan (entry tepi area)
  B. Entry tengah area (sudah diuji 12 Des: lebih buruk, tidak dipakai; tetap ditampilkan pembanding)
  C. A + tahan pagi (buang plan 08:00-09:29 WITA)
  D. C + hanya FastBull SEARAH
Hasil dalam R (kelipatan risiko), anggap keluar penuh di TP1: kena SL = -1R, kena TP1 = +R TP1.
Catatan asli tidak diubah. Hasil dikirim ke Telegram (atau dicetak dengan --cetak).
"""
import copy, os, sys
from datetime import datetime
import pandas as pd
import requests
import catatan_plan as C
import trading_plan_harian as T

JUMLAH_BAR = 1500   # ~15 hari M15


def ambil_m15():
    r = requests.get("https://api.twelvedata.com/time_series", params={
        "symbol": T.SIMBOL, "interval": "15min", "outputsize": JUMLAH_BAR,
        "timezone": T.TZ, "apikey": os.environ["TWELVEDATA_API_KEY"].strip()}, timeout=60)
    j = r.json()
    if j.get("status") != "ok":
        raise RuntimeError(f"Twelve Data error: {j.get('code')}")
    df = pd.DataFrame(j["values"])
    df["datetime"] = pd.to_datetime(df["datetime"])
    for c in ("open", "high", "low", "close"):
        df[c] = df[c].astype(float)
    return df.sort_values("datetime").reset_index(drop=True)


def nilai_ulang(asli, df, pakai_entry):
    rows = []
    for r in asli:
        x = {k: v for k, v in r.items()}
        x.update(status="MENUNGGU", waktu_isi="", hasil="", tp_maks="0", mfe_pip="", mae_pip="",
                 waktu_selesai="")
        x["entry"] = f"{(float(r['bawah']) + float(r['atas'])) / 2:.2f}" if pakai_entry else ""
        rows.append(x)
    C._rows = rows
    C.evaluasi(df)
    return C._rows


def r_hasil(x):
    """R kalau keluar penuh di TP1; None kalau tidak terisi / belum selesai."""
    if not x.get("waktu_isi") or x["status"] != "SELESAI":
        return None
    beli = x["arah"] == "BUY"
    isi = float(x["entry"]) if x.get("entry") else (float(x["atas"]) if beli else float(x["bawah"]))
    risk = abs(isi - float(x["sl"]))
    if int(x["tp_maks"] or 0) >= 1:
        return abs(float(x["tp1"]) - isi) / risk
    if x["hasil"] == "SL":
        return -1.0
    return 0.0          # BATAS_WAKTU tanpa TP1


def baris(judul, xs):
    rs = [r_hasil(x) for x in xs]
    isi = [r for r in rs if r is not None]
    tdk = sum(x["hasil"] == "TIDAK_TERISI" for x in xs)
    if not isi:
        return f"<b>{judul}</b>\n• belum ada plan terisi\n"
    menang = sum(r > 0 for r in isi)
    rr = sum(r for r in isi if r > 0) / menang if menang else 0
    return (f"<b>{judul}</b>\n"
            f"• Plan: {len(xs)} | terisi: {len(isi)} | tidak terisi: {tdk}\n"
            f"• TP1 tercapai: {menang}/{len(isi)} ({menang / len(isi) * 100:.0f}%) | R:R TP1 rata-rata 1:{rr:.1f}\n"
            f"• Total: <b>{sum(isi):+.1f} R</b> (rata-rata {sum(isi) / len(isi):+.2f} R per plan)\n")


def pagi(x):
    t = datetime.strptime(x["waktu"], C.FMT)
    return T.TAHAN_PAGI[0] <= (t.hour, t.minute) < T.TAHAN_PAGI[1]


def main():
    df = ambil_m15()
    C.PATH = "/tmp/uji_v2.csv"
    asli = [r for r in C_asli() if r["status"] != "SKIP" and r.get("jenis") not in ("BAYANGAN", "PAGI")
            and datetime.strptime(r["waktu"], C.FMT) >= df["datetime"].iloc[0]]
    a = nilai_ulang(asli, df, False)
    b = nilai_ulang(asli, df, True)
    c = [x for x in a if not pagi(x)]
    d = [x for x in c if x.get("fastbull") == "SEARAH"]
    teks = (f"🧪 <b>UJI ATURAN V2 TRADING PLAN</b>\n"
            f"Plan lama {asli[0]['waktu'][:10]} s/d {asli[-1]['waktu'][:10]} dinilai ulang dari candle M15\n"
            f"Anggap keluar penuh di TP1. SL = −1 R.\n\n" +
            baris("A. Semua plan (entry tepi area)", a) + "\n" +
            baris("B. Entry tengah area", b) + "\n" +
            baris("C. A + tahan plan pagi 08:00–09:29", c) + "\n" +
            baris("D. C + hanya FastBull SEARAH", d) + "\n" +
            "<i>Sampel masih kecil; ringkasan mingguan & bulanan akan terus membandingkan.</i>")
    print(teks)
    if "--cetak" not in sys.argv:
        T.kirim_teks(teks)


def C_asli():
    import csv
    with open("catatan/plan_log.csv", newline="", encoding="utf-8") as f:
        return [dict(r) for r in csv.DictReader(f)]


if __name__ == "__main__":
    main()
