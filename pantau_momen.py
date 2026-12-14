#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pantau_momen.py - Pemantau MOMEN XAUUSD (program terpisah dari gold_agent.py)

Tanpa berita dan tanpa AI. Hanya menghitung ulang aturan dua indikator MT4 kamu dengan data Twelve Data:
  - Panel ATR (M15, disamakan dengan xauusd_structure_analyzer.py): bias (skor 3 suara: swing 12 bar M15, EMA50 H4,
    harga vs open M15), zona entry, SL (0,5x ATR), TP1/2/3 (1x, 2x, 3x ATR M15) dari harga acuan = open bar H1.
  - Advice MTF   : bias H1 (4 suara: EMA50/200, harga vs EMA200, MACD, SMA10/25).
  - Struktur H1  : HH/HL/LH/LL dengan fractal N bar (sama dengan Advice_MTF v1.20) sebagai WASIT bila
                   kedua indikator bentrok, dan untuk saran pending order.
Juga mendeteksi GERAK BESAR (rentang 30 menit >= 2x ATR M15) tanpa menunggu bias, dan mengirim SINYAL CEPAT bila hanya satu
indikator yang jelas. Lalu menyusun satu KESIMPULAN dan mengirimnya ke Telegram yang sama dengan gold_agent.py, HANYA saat ada momen
(arah BUY/SELL jelas dan bertahan beberapa menit), sekali per momen, bukan per jam atau per menit.

Cara pakai:
  python pantau_momen.py --once                 satu kali pengecekan (untuk GitHub Actions)
  python pantau_momen.py --loop                 terus-menerus (untuk server/PC, default tiap 5 menit)
  python pantau_momen.py --once --kirim-sekarang   kirim laporan saat ini, abaikan penyaring (tes)
  python pantau_momen.py --once --dry-run          cetak saja, tidak kirim dan tidak menyimpan status

Variabel lingkungan wajib: TWELVEDATA_API_KEY, TELEGRAM_TOKEN, TELEGRAM_CHAT_ID (sama dengan gold_agent.py).
Pengaturan lain bersifat opsional (awalan PANTAU_), lihat bagian KONFIGURASI.

Catatan: semua angka adalah estimasi dari data spot Twelve Data (bukan feed broker). H4 disusun dari bar H1 dan M15 dari
bar M5 dengan batas jam UTC (sama dengan server Exness UTC+0), jadi bisa berbeda tipis dari panel MT4.
Belum diuji backtest. Bukan nasihat keuangan.
"""
import argparse
import json
import os
import re
import sys
import time
import traceback
from datetime import datetime, timezone, timedelta

import requests

import kontrol_pair

UTC = timezone.utc
WITA = timezone(timedelta(hours=8))


# =====================================================================
# KONFIGURASI (semua bisa diganti lewat variabel lingkungan PANTAU_*)
# =====================================================================
def _env(nama, default, tipe=str):
    v = os.environ.get(nama, "").strip()
    if v == "":
        return default
    try:
        return tipe(v)
    except ValueError:
        return default


SYMBOL = "XAU/USD"          # diganti otomatis oleh pair aktif (/request di Telegram)
PAIR = kontrol_pair.Pair("XAUUSD")
TD_URL = "https://api.twelvedata.com/time_series"

# --- Panel ATR: disamakan dengan xauusd_structure_analyzer.py (dan ATR_D1_Panel.mq4 dengan TF M15) ---
ATR_DETIK = 900           # ATR_TF = M15 (diturunkan dari bar M5)
ATR_LABEL = "M15"
ATR_PERIOD = 14           # ATR_PERIOD, metode SMA (sama dengan iATR MT4)
SL_ATR_MULT = _env("PANTAU_SL_ATR_MULT", 0.5, float)   # SL_ATR_MULT (analyzer: 0.5)
SWING_BUF_ATR = 0.5       # SWING_BUFFER_ATR
SWING_BARS = 12           # SWING_BARS pada SWING_TF = M15
EMA_PERIOD = 50           # EMA_TF = H4, EMA_PERIOD = 50
M5_JUMLAH = 300           # bar M5 yang diambil (cukup untuk ATR beku sebelum jam berjalan, termasuk sesi Jumat saat Senin buka)

# --- Struktur H1 (sama dengan Advice_MTF v1.20) ---
ADV_MIN_SKOR = _env("PANTAU_ADV_MIN_SKOR", 4, int)   # skor Advice H1 minimum (4 = keempat suara searah, seperti indikator)
FRAKTAL_N = _env("PANTAU_FRAKTAL_N", 2, int)
MIN_SWING_ATR = _env("PANTAU_MIN_SWING_ATR", 0.5, float)
SCAN_BAR = 400

# --- Saran pending (sama dengan Advice_MTF v1.20) ---
FIB = _env("PANTAU_FIB", 0.5, float)
MIN_LEG_ATR = _env("PANTAU_MIN_LEG_ATR", 1.0, float)
SL_BUF_ATR = _env("PANTAU_SL_BUF_ATR", 0.25, float)
RR = _env("PANTAU_RR", 2.0, float)
EXPIRE_JAM = _env("PANTAU_EXPIRE_JAM", 24, int)

# --- Penyaring pesan ---
USED_TELAT = _env("PANTAU_USED_TELAT", 80.0, float)       # ATR terpakai >= ini: label TELAT
KONFIRMASI_MENIT = _env("PANTAU_KONFIRMASI_MENIT", 5, int)    # arah harus bertahan sekian menit (2 pengecekan berurutan bila dijadwalkan tiap 5 menit)
JEDA_MENIT = _env("PANTAU_JEDA_MENIT", 15, int)           # jarak minimal antar pesan arah
KIRIM_KODE = set(k.strip().upper() for k in _env("PANTAU_KIRIM", "SEARAH,PULLBACK,SEBELAH").split(",") if k.strip())   # SEBELAH = sinyal cepat (hanya satu indikator jelas)
RESET_MENIT = _env("PANTAU_RESET_MENIT", 60, int)          # arah harus hilang selama ini sebelum arah yang sama boleh dikirim lagi
# --- Gerak besar (tidak bergantung pada bias): rentang high-low dalam IMPULS_BAR bar M5 terakhir >= IMPULS_ATR x ATR M15 ---
IMPULS_AKTIF = _env("PANTAU_IMPULS", 1, int) != 0
IMPULS_ATR = _env("PANTAU_IMPULS_ATR", 2.0, float)
IMPULS_BAR = _env("PANTAU_IMPULS_BAR", 6, int)               # 6 bar M5 = 30 menit
IMPULS_JEDA_MENIT = _env("PANTAU_IMPULS_JEDA", 30, int)      # arah yang sama paling cepat dikirim ulang sekian menit; arah berlawanan 10 menit
MAKS_PANGGILAN = _env("PANTAU_MAKS_PANGGILAN", 500, int)  # batas panggilan Twelve Data per hari (kuota gratis 800 dibagi dengan gold_agent)
HEARTBEAT_JAM = _env("PANTAU_HEARTBEAT_JAM", 0, int)      # 0 = mati
INTERVAL_DETIK = _env("PANTAU_INTERVAL", 300, int)        # hanya untuk --loop
STATE_PATH = _env("PANTAU_STATE", "pantau_state.json")


class DataError(Exception):
    pass


# =====================================================================
# UTILITAS
# =====================================================================
def fmt(x):
    return f"{x:.{PAIR.desimal}f}"


def sgn(x):
    return 1 if x > 0 else (-1 if x < 0 else 0)


def nama_arah(a):
    return "BUY" if a > 0 else ("SELL" if a < 0 else "-")


def waktu_wita(now):
    bln = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
    w = now.astimezone(WITA)
    return f"{w.day} {bln[w.month - 1]} {w.strftime('%H:%M')} WITA"


def pasar_tutup(now):
    """Emas/forex: tutup Jumat ~22:00 UTC sampai Minggu ~23:00 UTC. Kripto: buka 24 jam."""
    if PAIR.kripto:
        return False
    wd = now.weekday()
    if wd == 5:
        return True
    if wd == 4 and now.hour >= 22:
        return True
    if wd == 6 and now.hour < 23:
        return True
    return False


# =====================================================================
# STATE (disimpan antar pengecekan)
# =====================================================================
def muat_state():
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            s = json.load(f)
            if isinstance(s, dict):
                return s
    except Exception:
        pass
    return {}


def simpan_state(state):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp, STATE_PATH)


# =====================================================================
# DATA (Twelve Data)
# =====================================================================
def _parse_waktu(s):
    s = s.strip()
    if len(s) > 10:
        d = datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S")
    else:
        d = datetime.strptime(s, "%Y-%m-%d")
    return int(d.replace(tzinfo=UTC).timestamp())


def ambil_seri(interval, jumlah, state):
    """Kembalikan list bar urut lama->baru: (t_awal_epoch, open, high, low, close). Bar terakhir bisa bar berjalan."""
    kunci = os.environ.get("TWELVEDATA_API_KEY", "").strip()
    if not kunci:
        raise DataError("TWELVEDATA_API_KEY kosong")
    api = state.setdefault("api", {})
    hari = datetime.now(UTC).strftime("%Y-%m-%d")
    if api.get("hari") != hari:
        api["hari"] = hari
        api["n"] = 0
    if api.get("n", 0) >= MAKS_PANGGILAN:
        raise DataError(f"batas panggilan Twelve Data harian tercapai ({MAKS_PANGGILAN}); naikkan PANTAU_MAKS_PANGGILAN bila perlu")
    api["n"] = api.get("n", 0) + 1
    try:
        res = requests.get(
            TD_URL,
            params={"symbol": SYMBOL, "interval": interval, "outputsize": jumlah,
                    "timezone": "UTC", "apikey": kunci},
            timeout=25,
        )
        data = res.json()
    except Exception as e:
        raise DataError(f"{interval}: {e}")
    if "values" not in data:
        raise DataError(f"{interval}: {data.get('message') or str(data)[:200]}")
    bars = {}
    for v in data["values"]:
        try:
            t = _parse_waktu(v["datetime"])
            bars[t] = (t, float(v["open"]), float(v["high"]), float(v["low"]), float(v["close"]))
        except (KeyError, ValueError):
            continue
    return [bars[t] for t in sorted(bars)]


# =====================================================================
# MATEMATIKA INDIKATOR
# =====================================================================
def ema(nilai, periode):
    a = 2.0 / (periode + 1)
    out = []
    e = nilai[0]
    for v in nilai:
        e = a * v + (1 - a) * e
        out.append(e)
    return out


def agregasi(bars, ukuran):
    """Gabungkan bar H1 menjadi bar ukuran detik (14400 = H4, 86400 = D1) dengan batas jam UTC.
    Hasil: [awal, o, h, l, c, jumlah_bar]."""
    out = []
    cur = None
    for t, o, h, l, c in bars:
        k = t - t % ukuran
        if cur is None or cur[0] != k:
            if cur is not None:
                out.append(cur)
            cur = [k, o, h, l, c, 1]
        else:
            if h > cur[2]:
                cur[2] = h
            if l < cur[3]:
                cur[3] = l
            cur[4] = c
            cur[5] += 1
    if cur is not None:
        out.append(cur)
    return out


def atr_sma(bars, periode=14):
    """ATR = rata-rata True Range periode bar terakhir (sama dengan iATR MT4). bars: urut lama->baru, indeks 2=h 3=l 4=c."""
    if len(bars) < periode + 1:
        return None
    total = 0.0
    for i in range(len(bars) - periode, len(bars)):
        h, l, pc = bars[i][2], bars[i][3], bars[i - 1][4]
        total += max(h - l, abs(h - pc), abs(l - pc))
    return total / periode


def atr_di(bars, i, periode=14):
    """iATR pada bar indeks i (rata-rata TR bar i-13..i)."""
    if i < periode:
        return None
    total = 0.0
    for j in range(i - periode + 1, i + 1):
        h, l, pc = bars[j][2], bars[j][3], bars[j - 1][4]
        total += max(h - l, abs(h - pc), abs(l - pc))
    return total / periode


# =====================================================================
# STRUKTUR H1: fractal N bar (sama dengan Advice_MTF v1.20)
# =====================================================================
def _fraktal_high(bars, i, n, min_atr):
    hk = bars[i][2]
    for j in range(1, n + 1):
        if bars[i - j][2] >= hk:      # kiri (lebih lama): harus lebih rendah
            return False
        if bars[i + j][2] > hk:       # kanan (lebih baru): tidak boleh lebih tinggi
            return False
    if min_atr > 0:
        lo_l = min(bars[i - m][3] for m in range(1, n + 1))
        lo_r = min(bars[i + m][3] for m in range(1, n + 1))
        a = atr_di(bars, i)
        if a is not None and a > 0 and (hk - max(lo_l, lo_r)) < min_atr * a:
            return False
    return True


def _fraktal_low(bars, i, n, min_atr):
    lk = bars[i][3]
    for j in range(1, n + 1):
        if bars[i - j][3] <= lk:
            return False
        if bars[i + j][3] < lk:
            return False
    if min_atr > 0:
        hi_l = max(bars[i - m][2] for m in range(1, n + 1))
        hi_r = max(bars[i + m][2] for m in range(1, n + 1))
        a = atr_di(bars, i)
        if a is not None and a > 0 and (min(hi_l, hi_r) - lk) < min_atr * a:
            return False
    return True


def baca_struktur(bars):
    """bars: bar H1 yang SUDAH tutup (lama->baru). Cari 2 swing high dan 2 swing low terbaru yang sudah terkonfirmasi."""
    n = max(1, min(10, FRAKTAL_N))
    L = len(bars)
    highs, lows = [], []                      # (indeks, harga)
    i_min = max(n, L - SCAN_BAR)
    for i in range(L - n - 1, i_min - 1, -1):
        if len(highs) < 2 and _fraktal_high(bars, i, n, MIN_SWING_ATR):
            highs.append((i, bars[i][2]))
        if len(lows) < 2 and _fraktal_low(bars, i, n, MIN_SWING_ATR):
            lows.append((i, bars[i][3]))
        if len(highs) >= 2 and len(lows) >= 2:
            break
    if len(highs) < 2 or len(lows) < 2:
        return {"ok": False}
    (ih1, h1), (_, h2) = highs
    (il1, l1), (_, l2) = lows
    hv = 1 if h1 > h2 else (-1 if h1 < h2 else 0)
    lv = 1 if l1 > l2 else (-1 if l1 < l2 else 0)
    d = 1 if (hv > 0 and lv > 0) else (-1 if (hv < 0 and lv < 0) else 0)
    return {
        "ok": True, "dir": d, "hv": hv, "lv": lv,
        "h1": h1, "h2": h2, "l1": l1, "l2": l2,
        "hi_sejak_l1": max(b[2] for b in bars[il1:]),   # titik tertinggi sejak bar swing low terakhir
        "lo_sejak_h1": min(b[3] for b in bars[ih1:]),   # titik terendah sejak bar swing high terakhir
    }


def nama_struktur(st):
    if not st.get("ok"):
        return "belum siap"
    d, hv, lv = st["dir"], st["hv"], st["lv"]
    pasangan = ("HH" if hv > 0 else ("LH" if hv < 0 else "EH")) + "+" + ("HL" if lv > 0 else ("LL" if lv < 0 else "EL"))
    if d > 0:
        nama = "NAIK"
    elif d < 0:
        nama = "TURUN"
    elif hv > 0 and lv < 0:
        nama = "MELEBAR"
    elif hv < 0 and lv > 0:
        nama = "MENYEMPIT"
    else:
        nama = "RANGE"
    return f"{nama} ({pasangan})"


# =====================================================================
# KALKULASI LAMBAT (dihitung ulang tiap bar H1 baru tutup)
# =====================================================================
def hitung_kalkulasi(h1_mentah, now_ts):
    tutup = [b for b in h1_mentah if b[0] + 3600 <= now_ts]
    if len(tutup) < 300:
        raise DataError(f"riwayat H1 kurang ({len(tutup)} bar, perlu 300+)")
    closes = [b[4] for b in tutup]

    # --- Advice MTF: bias H1 (bar H1 terakhir yang sudah tutup) ---
    e50 = ema(closes, 50)[-1]
    e200 = ema(closes, 200)[-1]
    e12, e26 = ema(closes, 12), ema(closes, 26)
    macd = [a - b for a, b in zip(e12, e26)]
    mm = macd[-1]
    ms = sum(macd[-9:]) / 9.0               # sinyal MACD MT4 = SMA 9 dari garis MACD
    s10 = sum(closes[-10:]) / 10.0
    s25 = sum(closes[-25:]) / 25.0
    votes = [sgn(e50 - e200), sgn(closes[-1] - e200), sgn(mm - ms), sgn(s10 - s25)]
    skor_adv = sum(votes)
    adv_dir = 1 if skor_adv >= ADV_MIN_SKOR else (-1 if skor_adv <= -ADV_MIN_SKOR else 0)

    # --- Panel ATR: EMA50 H4 (ATR dan swing M15 dihitung tiap pengecekan dari bar M5) ---
    h4 = [b for b in agregasi(tutup, 14400) if b[0] + 14400 <= now_ts]
    if len(h4) < EMA_PERIOD + 5:
        raise DataError("riwayat H4 kurang")
    e_h4 = ema([b[4] for b in h4], EMA_PERIOD)
    ema1, ema4 = e_h4[-1], e_h4[-4]

    # --- Struktur H1 + bahan saran pending ---
    st = baca_struktur(tutup)
    atr_h1 = atr_sma(tutup, ATR_PERIOD)

    return {
        "h1_terakhir": tutup[-1][0],
        "dihitung": now_ts,
        "adv": {"skor": skor_adv, "votes": votes, "dir": adv_dir},
        "atrp": {"ema1": ema1, "ema4": ema4},
        "st": st,
        "cl1": closes[-1],
        "atr_h1": atr_h1,
    }


# =====================================================================
# KALKULASI LIVE (tiap pengecekan, dari harga M5 terbaru)
# =====================================================================
def hitung_pending(arah, st, atr_h1, harga, hi_live, lo_live, cl1):
    """Saran limit searah `arah` (+1/-1) dari swing H1 pelindung. Kembali (dict|None, catatan|None)."""
    if not st.get("ok"):
        return None, "struktur H1 belum siap"
    if not atr_h1 or atr_h1 <= 0:
        return None, "ATR H1 belum tersedia"
    fib = min(0.9, max(0.1, FIB))
    buf = SL_BUF_ATR * atr_h1
    if arah > 0:
        lo = st["l1"]
        hi = max(st["hi_sejak_l1"], hi_live)
        if cl1 < lo:
            return None, f"struktur H1 patah: tutup < low {fmt(lo)}"
        if harga < lo:
            return None, f"harga di bawah low {fmt(lo)}, tunggu H1 tutup"
        if hi - lo < MIN_LEG_ATR * atr_h1:
            return None, f"ayunan H1 terakhir < {MIN_LEG_ATR:.1f}x ATR, terlalu kecil"
        entry = hi - fib * (hi - lo)
        if harga - entry <= 0:
            return None, f"harga sudah di zona beli (<= {fmt(entry)})"
        sl = lo - buf
        tp = entry + RR * (entry - sl)
        return {"tipe": "BUY LIMIT", "entry": entry, "sl": sl, "tp": tp, "batal": lo, "arah": 1}, None
    hi = st["h1"]
    lo = min(st["lo_sejak_h1"], lo_live)
    if cl1 > hi:
        return None, f"struktur H1 patah: tutup > high {fmt(hi)}"
    if harga > hi:
        return None, f"harga di atas high {fmt(hi)}, tunggu H1 tutup"
    if hi - lo < MIN_LEG_ATR * atr_h1:
        return None, f"ayunan H1 terakhir < {MIN_LEG_ATR:.1f}x ATR, terlalu kecil"
    entry = lo + fib * (hi - lo)
    if entry - harga <= 0:
        return None, f"harga sudah di zona jual (>= {fmt(entry)})"
    sl = hi + buf
    tp = entry - RR * (sl - entry)
    return {"tipe": "SELL LIMIT", "entry": entry, "sl": sl, "tp": tp, "batal": hi, "arah": -1}, None


def simpulkan(d1, adv, st_dir, telat):
    """Kesimpulan dari panel ATR (d1), Advice H1 (adv) dan struktur H1 sebagai wasit (st_dir). Semua -1/0/+1.
    arah = arah gabungan (dipakai untuk pending); arah_sinyal = arah yang dikirim ke Telegram
    (untuk SEBELAH: arah indikator yang jelas, sebagai sinyal cepat)."""
    if d1 == 0 and adv == 0:
        return {"kode": None, "arah": 0, "arah_sinyal": 0, "yakin": "", "key": None}
    if d1 != 0 and adv != 0:
        if d1 == adv:
            kode, arah = "SEARAH", d1
            yakin = "KUAT" if st_dir == arah else "SEDANG"
            if telat and yakin == "KUAT":
                yakin = "SEDANG"
        elif st_dir == d1:
            kode, arah, yakin = "PULLBACK", d1, ""
        elif st_dir == adv:
            kode, arah, yakin = "BALIK", 0, ""
        else:
            kode, arah, yakin = "BENTROK", 0, ""
    else:
        kode, arah, yakin = "SEBELAH", 0, ""
    arah_sinyal = arah if arah != 0 else ((d1 or adv) if kode == "SEBELAH" else 0)
    return {"kode": kode, "arah": arah, "arah_sinyal": arah_sinyal, "yakin": yakin, "key": f"{kode}|{arah}|{yakin}"}


def deteksi_impuls(m5, harga, atr, now_ts):
    """Gerak besar: rentang high-low dalam IMPULS_BAR bar M5 terakhir (hanya bar dalam jendela waktu, jadi celah akhir pekan
    tidak ikut) >= IMPULS_ATR x ATR M15. Arah = urutan ekstrem (low lebih dulu = naik)."""
    if not IMPULS_AKTIF or not atr or atr <= 0:
        return None
    seg = [b for b in m5 if b[0] >= now_ts - IMPULS_BAR * 300]
    if len(seg) < 3:
        return None
    hi = max(b[2] for b in seg)
    lo = min(b[3] for b in seg)
    rentang = hi - lo
    if rentang < IMPULS_ATR * atr:
        return None
    t_hi = min(b[0] for b in seg if b[2] == hi)
    t_lo = min(b[0] for b in seg if b[3] == lo)
    if t_lo < t_hi:
        arah = 1
    elif t_lo > t_hi:
        arah = -1
    else:
        arah = 1 if harga >= (hi + lo) / 2.0 else -1
    return {"arah": arah, "rentang": rentang, "kali": rentang / atr, "hi": hi, "lo": lo, "menit": IMPULS_BAR * 5}


def ambil_snapshot(state, now, paksa=False):
    """Ambil data, hitung semua, kembalikan snapshot. Kembali None bila pasar tutup/data basi (bukan error)."""
    now_ts = int(now.timestamp())
    if pasar_tutup(now) and not paksa:
        return None
    m5 = ambil_seri("5min", M5_JUMLAH, state)
    if not m5:
        raise DataError("data M5 kosong")
    harga = m5[-1][4]
    basi = now_ts - (m5[-1][0] + 300) > 1800
    if basi and not paksa:
        return None

    # --- kalkulasi lambat: hanya bila bar H1 baru sudah tutup ---
    calc = state.get("calc")
    h1_diharap = (now_ts - now_ts % 3600) - 3600          # awal bar H1 terakhir yang seharusnya sudah tutup
    if (not calc) or (calc.get("h1_terakhir", 0) < h1_diharap and now_ts - calc.get("dicoba", 0) >= 300):
        if calc is not None:
            calc["dicoba"] = now_ts
        h1 = ambil_seri("1h", 1500, state)
        baru = hitung_kalkulasi(h1, now_ts)
        baru["dicoba"] = now_ts
        state["calc"] = calc = baru

    atrp, adv, st = calc["atrp"], calc["adv"], calc["st"]

    # --- bar M15 dari bar M5; bar M15 yang sudah tutup dan yang sedang berjalan ---
    awal_h1 = now_ts - now_ts % 3600
    m15 = agregasi(m5, ATR_DETIK)
    m15_tutup = [b for b in m15 if b[0] + ATR_DETIK <= now_ts]
    # ATR dibekukan per bar H1 baru: iATR(shift 1) pada saat bar H1 mulai (sama dengan panel dan analyzer)
    atr = atr_sma([b for b in m15 if b[0] + ATR_DETIK <= awal_h1], ATR_PERIOD) or atr_sma(m15_tutup, ATR_PERIOD)
    if not atr or atr <= 0:
        raise DataError(f"riwayat M15 kurang untuk ATR ({len(m15_tutup)} bar tutup)")
    if len(m15_tutup) < SWING_BARS:
        raise DataError("riwayat M15 kurang untuk swing")
    swH = max(b[2] for b in m15_tutup[-SWING_BARS:])
    swL = min(b[3] for b in m15_tutup[-SWING_BARS:])

    # --- bar M15 yang sedang berjalan: open, high, low (dari bar M5 di dalamnya) ---
    awal = now_ts - now_ts % ATR_DETIK
    kandidat = [b for b in m5 if b[0] >= awal]
    if kandidat:
        kandidat.sort(key=lambda b: b[0])
        d_open = kandidat[0][1]
        d_high = max(b[2] for b in kandidat)
        d_low = min(b[3] for b in kandidat)
    else:
        d_open = d_high = d_low = harga
    d_high = max(d_high, harga)
    d_low = min(d_low, harga)

    # --- bias panel ATR ---
    vS = 1 if harga > swH else (-1 if harga < swL else 0)
    vE = 1 if (harga > atrp["ema1"] and atrp["ema1"] > atrp["ema4"]) else (-1 if (harga < atrp["ema1"] and atrp["ema1"] < atrp["ema4"]) else 0)
    vO = 1 if harga > d_open else (-1 if harga < d_open else 0)
    skor_d1 = vS + vE + vO
    d1 = 1 if skor_d1 >= 2 else (-1 if skor_d1 <= -2 else 0)
    terpakai = (d_high - d_low) / atr * 100.0

    # --- harga acuan SL/TP = open bar H1 yang sedang berjalan (MT4 membekukan Bid saat bar H1 baru mulai) ---
    jam_bars = sorted([b for b in m5 if b[0] >= awal_h1], key=lambda b: b[0])
    a = jam_bars[0][1] if jam_bars else harga
    sl_buy = min(a - SL_ATR_MULT * atr, swL - SWING_BUF_ATR * atr)
    sl_sell = max(a + SL_ATR_MULT * atr, swH + SWING_BUF_ATR * atr)

    # --- ekstrem jam berjalan (untuk saran pending) ---
    jam = jam_bars
    hi_live = max([b[2] for b in jam] + [harga])
    lo_live = min([b[3] for b in jam] + [harga])

    st_dir = st["dir"] if st.get("ok") else 0
    telat = terpakai >= USED_TELAT
    kes = simpulkan(d1, adv["dir"], st_dir, telat)

    impuls = deteksi_impuls(m5, harga, atr, now_ts)

    pend, catatan_pend = None, None
    if kes["arah"] != 0:
        pend, catatan_pend = hitung_pending(kes["arah"], st, calc["atr_h1"], harga, hi_live, lo_live, calc["cl1"])

    return {
        "harga": harga, "basi": basi, "tutup": pasar_tutup(now),
        "d1": d1, "skor_d1": skor_d1, "v_d1": (vS, vE, vO), "atr": atr, "terpakai": terpakai, "telat": telat,
        "adv": adv, "st": st, "kes": kes,
        "anc": a, "swH": swH, "swL": swL, "sl_buy": sl_buy, "sl_sell": sl_sell,
        "pend": pend, "catatan_pend": catatan_pend, "impuls": impuls,
    }


# =====================================================================
# PESAN TELEGRAM
# =====================================================================
def _sg(v):
    return "+" if v > 0 else ("-" if v < 0 else "0")


def susun_pesan(s, now, paksa=False):
    kes = s["kes"]
    kode, arah = kes["kode"], kes["arah"]
    tfl = ATR_LABEL
    d1_nama = "BULLISH" if s["d1"] > 0 else ("BEARISH" if s["d1"] < 0 else "NETRAL")
    adv = s["adv"]
    adv_nama = "NAIK" if adv["dir"] > 0 else ("TURUN" if adv["dir"] < 0 else "NETRAL")
    adv_arah = adv["dir"]
    d1_arah = s["d1"]

    if kode == "SEARAH":
        judul = f"{nama_arah(arah)} (searah) | keyakinan {kes['yakin']}"
    elif kode == "PULLBACK":
        judul = f"{nama_arah(arah)} - ATR {tfl} dan struktur H1 searah, Advice H1 ({nama_arah(adv_arah)}) belum menyusul"
    elif kode == "BALIK":
        judul = f"TUNGGU - Advice H1 dan struktur H1 searah {nama_arah(adv_arah)}, ATR {tfl} masih {nama_arah(d1_arah)}"
    elif kode == "BENTROK":
        judul = f"TUNGGU - ATR {tfl} {nama_arah(d1_arah)} vs Advice H1 {nama_arah(adv_arah)}, struktur H1 tidak memihak"
    elif kode == "SEBELAH":
        if d1_arah != 0:
            judul = f"SINYAL CEPAT {nama_arah(d1_arah)} - hanya ATR {tfl} yang jelas, Advice H1 belum mendukung (risiko melawan arah H1)"
        else:
            judul = f"SINYAL LAMBAT {nama_arah(adv_arah)} - hanya Advice H1 yang jelas, ATR {tfl} masih netral"
    else:
        judul = "tidak ada arah jelas (kedua indikator netral)"

    baris = [f"🔔 MOMENTUM {PAIR.nama} | {waktu_wita(now)}", f"KESIMPULAN: {judul}"]
    if s["telat"] and kode is not None:
        baris.append(f"⚠️ TELAT: ATR {tfl} terpakai {s['terpakai']:.0f}%, jangan kejar market")
    if paksa and (s["tutup"] or s["basi"]):
        baris.append("(pasar tutup atau data basi: angka dari data terakhir)")
    baris.append(f"Harga: {fmt(s['harga'])}")
    baris.append("")
    vS, vE, vO = s["v_d1"]
    vt = " ".join(("E" if i == 0 else "H" if i == 1 else "M" if i == 2 else "S") + _sg(v) for i, v in enumerate(adv["votes"]))
    baris.append(f"BIAS ATR {tfl}: {s['skor_d1']:+d} ({d1_nama}) [struktur {_sg(vS)} EMA {_sg(vE)} open {_sg(vO)}]")
    baris.append(f"BIAS Advice H1: {adv['skor']:+d}/4 ({adv_nama}) [{vt}]")
    baris.append(f"Struktur H1: {nama_struktur(s['st'])}")
    baris.append("")

    a = s["anc"]
    atr = s["atr"]

    def blok_buy():
        return [f"ZONA BUY: {fmt(s['swL'])} - {fmt(a)}",
                f"TP1 {fmt(a + atr)} | TP2 {fmt(a + 2 * atr)} | TP3 {fmt(a + 3 * atr)}  (SL {fmt(s['sl_buy'])})"]

    def blok_sell():
        return [f"ZONA SELL: {fmt(a)} - {fmt(s['swH'])}",
                f"TP1 {fmt(a - atr)} | TP2 {fmt(a - 2 * atr)} | TP3 {fmt(a - 3 * atr)}  (SL {fmt(s['sl_sell'])})"]

    arah_blok = kes.get("arah_sinyal", arah)
    if arah_blok > 0:
        baris += blok_buy()
    elif arah_blok < 0:
        baris += blok_sell()
    else:
        baris.append("(arah belum jelas: angka referensi untuk dua sisi)")
        baris += blok_sell()
        baris += blok_buy()

    p = s["pend"]
    if arah != 0:
        if p:
            baris.append(f"PENDING: {p['tipe']} {fmt(p['entry'])} | SL {fmt(p['sl'])} | TP {fmt(p['tp'])}")
            tanda = "<" if p["arah"] > 0 else ">"
            baris.append(f"  batal bila H1 tutup {tanda} {fmt(p['batal'])} | berlaku {EXPIRE_JAM} jam")
            baris.append(f"ARAH MARKET: {nama_arah(arah)}, tunggu harga ke {fmt(p['entry'])} (jangan kejar)")
        else:
            baris.append("PENDING: tidak ada saran")
            baris.append(f"  {s['catatan_pend']}")
            baris.append(f"ARAH MARKET: {nama_arah(arah)}, belum ada level pending yang valid")
    else:
        baris.append("PENDING: tidak ada saran (arah belum jelas)")
        baris.append("ARAH MARKET: TUNGGU")
    baris.append("")
    baris.append(f"ATR {tfl} {fmt(atr)} | terpakai {s['terpakai']:.0f}% | acuan harga Twelve Data (spot), bisa beda tipis dari MT4")
    return "\n".join(baris)


def susun_pesan_impuls(s, imp, now):
    tfl = ATR_LABEL
    adv = s["adv"]
    nama = "NAIK" if imp["arah"] > 0 else "TURUN"
    awal, akhir = (imp["lo"], imp["hi"]) if imp["arah"] > 0 else (imp["hi"], imp["lo"])
    return "\n".join([
        f"⚡ BIG TREND {PAIR.nama} | {waktu_wita(now)}",
        f"{nama} {fmt(imp['rentang'])} dalam {imp['menit']} menit ({imp['kali']:.1f}x ATR {tfl} {fmt(s['atr'])})",
        f"{fmt(awal)} -> {fmt(akhir)} | harga sekarang {fmt(s['harga'])}",
        f"Bias: ATR {tfl} {s['skor_d1']:+d} | Advice H1 {adv['skor']:+d}/4 | Struktur H1 {nama_struktur(s['st'])}",
        f"Swing {tfl}: high {fmt(s['swH'])} | low {fmt(s['swL'])}",
        "Catatan: gerak secepat ini rawan sapuan dan balik arah. Jangan mengejar; tunggu pullback atau konfirmasi.",
    ])


def putuskan_impuls(imp, state, now, paksa):
    """Gerak besar dikirim tanpa konfirmasi. Arah sama: paling cepat tiap IMPULS_JEDA_MENIT; arah berlawanan: 10 menit."""
    if imp is None:
        return False
    if paksa:
        return True
    st = state.setdefault("impuls", {"arah": 0, "ts": 0})
    ts = int(now.timestamp())
    jeda = IMPULS_JEDA_MENIT * 60 if st.get("arah") == imp["arah"] else 600
    return ts - st.get("ts", 0) >= jeda


def catat_impuls(imp, state, now):
    state["impuls"] = {"arah": imp["arah"], "ts": int(now.timestamp())}


def kirim_telegram(pesan):
    raw = os.environ.get("TELEGRAM_TOKEN", "")
    m = re.search(r"\d+:[A-Za-z0-9_-]+", raw)
    token = m.group(0) if m else raw.strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        raise DataError("TELEGRAM_TOKEN / TELEGRAM_CHAT_ID kosong")
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for i in range(0, len(pesan), 4000):
        res = requests.post(url, data={"chat_id": chat, "text": pesan[i:i + 4000]}, timeout=15)
        print("Status Telegram:", res.status_code)      # tanpa isi balasan (aman bila log repo publik)
        res.raise_for_status()


# =====================================================================
# KEPUTUSAN KIRIM (hanya saat ada momen)
# =====================================================================
def putuskan_kirim(snap, state, now, paksa):
    """Kembali True bila pesan harus dikirim sekarang.
    Satu pesan per 'momen' = per ARAH jelas (BUY atau SELL). Keluar-masuk zona entry, pindah SEARAH <-> PULLBACK,
    atau naik-turun keyakinan TIDAK mengirim ulang. Arah yang sama baru boleh dikirim lagi setelah arah jelas
    hilang minimal PANTAU_RESET_MENIT. Arah berlawanan dikirim bila sudah bertahan KONFIRMASI_MENIT."""
    if paksa:
        return True
    ts = int(now.timestamp())
    arah = snap["kes"].get("arah_sinyal", snap["kes"]["arah"]) if snap["kes"]["kode"] in KIRIM_KODE else 0
    k = state.setdefault("kirim", {})
    if arah == 0:
        if not k.get("tanpa_sejak"):
            k["tanpa_sejak"] = ts
        k["cand"], k["cand_sejak"] = 0, 0
        if ts - k["tanpa_sejak"] >= RESET_MENIT * 60:
            k["last_arah"] = 0                        # momen benar-benar berakhir
        return False
    k["tanpa_sejak"] = 0
    if k.get("cand") != arah:
        k["cand"], k["cand_sejak"] = arah, ts
    if ts - k["cand_sejak"] < KONFIRMASI_MENIT * 60 - 60:     # toleransi 1 menit untuk jitter jadwal
        return False
    if arah == k.get("last_arah", 0):
        return False
    if ts - k.get("last_ts", 0) < JEDA_MENIT * 60:
        return False
    return True


def catat_terkirim(snap, state, now):
    k = state.setdefault("kirim", {})
    k["last_arah"] = snap["kes"].get("arah_sinyal", snap["kes"]["arah"]) if snap["kes"]["kode"] in KIRIM_KODE else 0
    k["last_ts"] = int(now.timestamp())


def catat_gagal(state, e, now, dry):
    gagal = state.setdefault("gagal", {"n": 0, "alert_ts": 0})
    gagal["n"] += 1
    print(f"[GAGAL {gagal['n']}x] {e}")
    ts = int(now.timestamp())
    if not dry and gagal["n"] >= 3 and ts - gagal.get("alert_ts", 0) >= 6 * 3600:
        try:
            kirim_telegram(f"⚠️ Pemantau momen: pengecekan gagal {gagal['n']}x berturut-turut.\n{str(e)[:300]}")
            gagal["alert_ts"] = ts
        except Exception as e2:
            print("Gagal mengirim peringatan:", e2)


# =====================================================================
# SATU SIKLUS
# =====================================================================
def pakai_pair(state):
    """Baca pair aktif (/request). Pindah pair -> cache perhitungan & status kirim pair lama dibuang."""
    global PAIR, SYMBOL
    PAIR = kontrol_pair.baca()
    SYMBOL = PAIR.simbol
    print(f"Pair aktif: {PAIR}")
    if state.get("pair", "XAUUSD") != PAIR.kode:
        for k in ("calc", "kirim", "impuls", "hb"):
            state.pop(k, None)
        print(f"Pindah pair {state.get('pair', 'XAUUSD')} -> {PAIR.kode}: status lama direset")
    state["pair"] = PAIR.kode


def jalankan_sekali(paksa=False, dry=False):
    now = datetime.now(UTC)
    state = muat_state()
    pakai_pair(state)
    if PAIR.exit:
        print("Mode /exit: semua pengiriman berhenti sampai /request atau /start. Tidak ada yang dikirim.")
        return 0
    try:
        snap = ambil_snapshot(state, now, paksa)
        state.setdefault("gagal", {"n": 0, "alert_ts": state.get("gagal", {}).get("alert_ts", 0)})["n"] = 0
    except DataError as e:
        catat_gagal(state, e, now, dry)
        if not dry:
            simpan_state(state)
        return 1
    except Exception as e:                       # galat tak terduga: jangan matikan loop
        traceback.print_exc()
        catat_gagal(state, DataError(f"galat program: {e}"), now, dry)
        if not dry:
            simpan_state(state)
        return 1

    if snap is None:
        print(f"{waktu_wita(now)} | pasar tutup atau data basi, dilewati")
        if not dry:
            simpan_state(state)
        return 0

    kes = snap["kes"]
    print(f"{waktu_wita(now)} | harga {fmt(snap['harga'])} | ATR {ATR_LABEL} {snap['skor_d1']:+d} | "
          f"Advice H1 {snap['adv']['skor']:+d}/4 | struktur {nama_struktur(snap['st'])} | kesimpulan {kes['key']}")

    if putuskan_kirim(snap, state, now, paksa):
        pesan = susun_pesan(snap, now, paksa)
        if dry:
            print("---- DRY RUN, pesan tidak dikirim ----\n" + pesan)
        else:
            try:
                kirim_telegram(pesan)
                if not paksa:
                    catat_terkirim(snap, state, now)
            except Exception as e:
                print("Gagal kirim Telegram:", e)
                catat_gagal(state, DataError(f"Telegram: {e}"), now, dry)

    imp = snap.get("impuls")
    if imp:
        print(f"  gerak besar terdeteksi: {'naik' if imp['arah'] > 0 else 'turun'} {fmt(imp['rentang'])} "
              f"({imp['kali']:.1f}x ATR) dalam {imp['menit']} menit")
    if putuskan_impuls(imp, state, now, paksa):
        pesan_i = susun_pesan_impuls(snap, imp, now)
        if dry:
            print("---- DRY RUN, pesan gerak besar tidak dikirim ----\n" + pesan_i)
        else:
            try:
                kirim_telegram(pesan_i)
                if not paksa:
                    catat_impuls(imp, state, now)
            except Exception as e:
                print("Gagal kirim pesan gerak besar:", e)
                catat_gagal(state, DataError(f"Telegram: {e}"), now, dry)

    if HEARTBEAT_JAM > 0 and not dry:
        ts = int(now.timestamp())
        hb = state.get("hb", 0)
        if hb == 0:
            state["hb"] = ts
        elif ts - hb >= HEARTBEAT_JAM * 3600:
            try:
                kirim_telegram(f"💚 Pemantau momen {PAIR.kode} hidup | {waktu_wita(now)} | kesimpulan terakhir: {kes['key'] or 'tidak ada'}")
                state["hb"] = ts
            except Exception as e:
                print("Gagal kirim heartbeat:", e)

    if not dry:
        simpan_state(state)
    return 0


def main():
    ap = argparse.ArgumentParser(description="Pemantau momen XAUUSD (ATR D1 + Advice MTF + struktur H1)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--once", action="store_true", help="satu kali pengecekan (default)")
    g.add_argument("--loop", action="store_true", help="terus-menerus, sejajar dengan penutupan candle M5")
    ap.add_argument("--kirim-sekarang", action="store_true", help="kirim laporan saat ini, abaikan penyaring")
    ap.add_argument("--dry-run", action="store_true", help="cetak saja, tidak kirim dan tidak menyimpan status")
    args = ap.parse_args()

    if not args.loop:
        sys.exit(jalankan_sekali(paksa=args.kirim_sekarang, dry=args.dry_run))

    print(f"Mode loop, interval {INTERVAL_DETIK} detik. Ctrl+C untuk berhenti.")
    while True:
        try:
            jalankan_sekali(paksa=args.kirim_sekarang, dry=args.dry_run)
        except Exception:
            traceback.print_exc()
        args.kirim_sekarang = False                  # paksa hanya untuk siklus pertama
        t = time.time()
        tunggu = (int(t // INTERVAL_DETIK) + 1) * INTERVAL_DETIK + 8 - t   # 8 detik setelah candle tutup
        time.sleep(max(5, tunggu))


if __name__ == "__main__":
    main()
