"""
kontrol_pair.py - pair aktif pilihan /request di Telegram (dipakai semua program, repo publik & privat).

Sumber kebenaran: file kontrol/pair_aktif.json di repo PUBLIK pantau-pending-order.
File itu ditulis oleh Apps Script "Pantau XAUUSD" saat ada perintah /request, /exit atau /start.
Isi: {"pair": "BTCUSD", "mode": "aktif" | "exit", "diubah": "..."}

  mode "aktif" -> program mengirim sinyal untuk pair itu
  mode "exit"  -> SEMUA program diam (tidak mengirim apa pun) sampai /request atau /start

Pengaman: kalau file gagal dibaca -> dianggap XAUUSD aktif (perilaku lama, bukan diam).
Variabel lingkungan PAIR_PAKSA (mis. dari /gold) mengabaikan file dan mode exit.
KONTROL_PAIR_FILE (opsional) = path file lokal untuk uji.

FILE INI ADA DI DUA REPO (ai-agent-xauusd dan pantau-pending-order). Kalau mengubah daftar pair,
ubah keduanya dan juga DAFTAR_PAIR di apps_script/kontrol_telegram.gs.
"""
import json
import os

import requests

REPO_KONTROL = "aangsb-blip/pantau-pending-order"
PATH_KONTROL = "kontrol/pair_aktif.json"
DEFAULT = "XAUUSD"

# kode: (simbol Twelve Data, desimal harga, ukuran 1 pip, nama pendek, kripto/24 jam)
# Semua sudah diuji bisa diambil dengan API key Twelve Data gratis (14 Des 2026).
PAIRS = {
    "XAUUSD": ("XAU/USD", 2, 0.1, "GOLD", False),
    "EURUSD": ("EUR/USD", 5, 0.0001, "EURUSD", False),
    "GBPUSD": ("GBP/USD", 5, 0.0001, "GBPUSD", False),
    "USDJPY": ("USD/JPY", 3, 0.01, "USDJPY", False),
    "AUDUSD": ("AUD/USD", 5, 0.0001, "AUDUSD", False),
    "NZDUSD": ("NZD/USD", 5, 0.0001, "NZDUSD", False),
    "USDCAD": ("USD/CAD", 5, 0.0001, "USDCAD", False),
    "USDCHF": ("USD/CHF", 5, 0.0001, "USDCHF", False),
    "EURJPY": ("EUR/JPY", 3, 0.01, "EURJPY", False),
    "GBPJPY": ("GBP/JPY", 3, 0.01, "GBPJPY", False),
    "EURGBP": ("EUR/GBP", 5, 0.0001, "EURGBP", False),
    "AUDJPY": ("AUD/JPY", 3, 0.01, "AUDJPY", False),
    "BTCUSD": ("BTC/USD", 2, 1.0, "BTC", True),
    "ETHUSD": ("ETH/USD", 2, 0.1, "ETH", True),
    "SOLUSD": ("SOL/USD", 3, 0.01, "SOL", True),
    "XRPUSD": ("XRP/USD", 5, 0.0001, "XRP", True),
    "BNBUSD": ("BNB/USD", 2, 0.1, "BNB", True),
}


class Pair:
    def __init__(self, kode, mode="aktif", sumber="default"):
        kode = (kode or DEFAULT).upper().replace("/", "").strip()
        if kode not in PAIRS:
            kode = DEFAULT
        self.kode = kode
        self.simbol, self.desimal, self.pip, self.nama, self.kripto = PAIRS[kode]
        self.mode = mode
        self.sumber = sumber

    @property
    def exit(self):
        return self.mode == "exit"

    @property
    def emas(self):
        return self.kode == "XAUUSD"

    def f(self, x):
        """Harga dengan desimal sesuai pair, pakai pemisah ribuan."""
        return f"{x:,.{self.desimal}f}"

    def pips(self, jarak):
        """Jarak harga -> teks pip."""
        return f"{jarak / self.pip:,.0f} pip"

    def __repr__(self):
        return f"Pair({self.kode}, mode={self.mode}, sumber={self.sumber})"


def _baca_mentah():
    lokal = os.environ.get("KONTROL_PAIR_FILE", "").strip()
    if lokal:
        with open(lokal, encoding="utf-8") as f:
            return json.load(f)
    headers = {"Accept": "application/vnd.github.raw+json", "X-GitHub-Api-Version": "2022-11-28"}
    tok = os.environ.get("GITHUB_TOKEN", "").strip()
    url = f"https://api.github.com/repos/{REPO_KONTROL}/contents/{PATH_KONTROL}"
    # Coba dengan token (batas permintaan lebih longgar), lalu tanpa token (repo publik)
    for pakai_token in ([True, False] if tok else [False, False]):
        h = dict(headers)
        if pakai_token:
            h["Authorization"] = f"Bearer {tok}"
        try:
            r = requests.get(url, headers=h, timeout=15)
            if r.status_code == 404:
                return {}
            if r.status_code == 200:
                return json.loads(r.text)
            print(f"kontrol_pair: HTTP {r.status_code}")
        except Exception as e:
            print(f"kontrol_pair: gagal baca ({type(e).__name__})")
    # Cadangan: salinan file dari checkout repo publik (kalau program berjalan di repo itu)
    if os.path.exists(PATH_KONTROL):
        with open(PATH_KONTROL, encoding="utf-8") as f:
            return json.load(f)
    return None


def baca():
    """Kembalikan Pair aktif. Tidak pernah error."""
    paksa = os.environ.get("PAIR_PAKSA", "").strip()
    if paksa:
        return Pair(paksa, "aktif", "paksa")
    try:
        d = _baca_mentah()
    except Exception as e:
        print(f"kontrol_pair: file rusak ({type(e).__name__}) -> {DEFAULT}")
        d = None
    if not d:
        return Pair(DEFAULT, "aktif", "default")
    mode = "exit" if str(d.get("mode", "")).lower() == "exit" else "aktif"
    return Pair(d.get("pair"), mode, "file")


if __name__ == "__main__":
    print(baca())
