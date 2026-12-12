"""
fastbull_sinyal.py
Sinyal kontrarian dari posisi terbuka ritel (FastBull Order Book XAUUSD, orderType=2).

Cara baca (hasil uji 25 Nov - 11 Des 2026, 13 hari, 8 jam ke depan: benar ~68%):
  porsi BUY ritel saat ini  > median 24 snapshot terakhir -> ritel makin banyak BUY -> condong SELL
  porsi BUY ritel saat ini  < median 24 snapshot terakhir -> ritel makin banyak SELL -> condong BUY
Status: UJI COBA. Hanya diberi label di plan (SEARAH / BERLAWANAN), tidak memblokir plan.
Dicek ulang Januari 2027 lewat ringkasan trading plan.

Data diambil langsung dari FastBull (riwayat ~3-4 hari), tidak memakai CSV di repo privat.
Gagal / data kurang -> None, plan tetap jalan tanpa label FastBull.
"""
import json, time
from datetime import datetime, timedelta, timezone
import requests

URL = "https://api.fastbull.com/fastbull-macro-data-service/api/getWebPendingOrder"
PAIR_ID = 28
JUMLAH = 24                 # sama dengan uji: median 24 snapshot jam dagang terakhir
MINIMAL = 8                 # kurang dari ini -> tidak ada sinyal
RENTANG = 60.0              # bucket +-60 dari harga, sama dengan perekam
WITA = timezone(timedelta(hours=8))
HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
JEDA = 0.8
BATAS_DETIK = 90            # jangan sampai workflow lama karena FastBull lambat


def _jam_dagang(sekarang, maks_mundur=96):
    """Awal-jam (epoch UTC) jam dagang 07:00-23:59 WITA Senin-Jumat, terbaru dulu."""
    akhir = int(sekarang.timestamp()) // 3600 * 3600
    for k in range(maks_mundur + 1):
        t = akhir - k * 3600
        w = datetime.fromtimestamp(t, WITA)
        if w.weekday() <= 4 and 7 <= w.hour <= 23:
            yield t


def _ambil(t):
    r = requests.get(URL, params={"orderType": 2, "pairId": PAIR_ID, "selectTime": str(t)},
                     headers=HEADERS, timeout=20)
    r.raise_for_status()
    isi = r.json().get("bodyMessage")
    if isinstance(isi, str):
        isi = json.loads(isi)
    d = isi[0] if isinstance(isi, list) and isi else isi
    if not (isinstance(d, dict) and d.get("price") and d.get("currentPrice")):
        return None
    return porsi_buy(d)


def porsi_buy(d):
    """Porsi BUY dari total (BUY+SELL) dalam rentang +-60 dari harga saat itu."""
    hs = float(d["currentPrice"])
    b = s = 0.0
    for p, x, y in zip(d["price"], d.get("buyOrder", []), d.get("sellOrder", [])):
        try:
            if abs(float(p) - hs) <= RENTANG:
                b += float(x); s += float(y)
        except (TypeError, ValueError):
            continue
    return b / (b + s) if b + s > 0 else None


def hitung(nilai):
    """nilai: porsi BUY, terbaru dulu. Hasil dict sinyal atau None."""
    nilai = [v for v in nilai if v is not None]
    if len(nilai) < MINIMAL:
        return None
    kini = nilai[0]
    urut = sorted(nilai)
    n = len(urut)
    median = urut[n // 2] if n % 2 else (urut[n // 2 - 1] + urut[n // 2]) / 2
    if kini == median:
        return None
    return dict(arah="SELL" if kini > median else "BUY", buy=kini, median=median, n=len(nilai))


def sinyal(sekarang=None):
    sekarang = sekarang or datetime.now(timezone.utc)
    mulai = time.time()
    nilai, gagal = [], 0
    try:
        for t in _jam_dagang(sekarang):
            if len(nilai) >= JUMLAH or time.time() - mulai > BATAS_DETIK:
                break
            try:
                v = _ambil(t)
            except Exception as e:
                print("FastBull gagal:", type(e).__name__)
                gagal += 1
                if gagal >= 3:      # server/koneksi bermasalah -> berhenti, plan jalan tanpa label
                    break
                v = None
            if v is not None:       # jam berjalan biasanya belum ada snapshot -> lanjut mundur
                nilai.append(v)
            time.sleep(JEDA)
    except Exception as e:
        print("FastBull gagal:", type(e).__name__)
        return None
    return hitung(nilai)


def label(fb, arah_plan):
    """'SEARAH' / 'BERLAWANAN' / '' (tidak tersedia)."""
    if not fb:
        return ""
    return "SEARAH" if fb["arah"] == arah_plan else "BERLAWANAN"


def baris_teks(fb, arah_plan):
    if not fb:
        return "FastBull (uji): tidak tersedia\n"
    lb = label(fb, arah_plan)
    tanda = "✅" if lb == "SEARAH" else "⚠️"
    return (f"FastBull (uji): ritel BUY {fb['buy']*100:.0f}% (median {fb['median']*100:.0f}%) "
            f"→ condong {fb['arah']} — {tanda} {lb}\n")


if __name__ == "__main__":
    print(sinyal())
