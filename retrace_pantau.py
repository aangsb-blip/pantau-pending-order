"""
retrace_pantau.py - Tebakan retrace (LANJUT / BALIK) untuk trading plan XAUUSD, dengan skor & kalibrasi diri.

Aturan (permintaan user 19 Des 2026): retrace >= 300 pip = WASPADA BALIK ARAH (tebak BALIK), di bawah itu LANJUT.
  Batas tetap 300 pip (BATAS_BALIK_PIP), tidak lagi k x ATR D1. Uji M1 2024-2026: pullback 100-200 pip lanjut ~88%,
  200-300 pip ~63%, >= 300 pip lanjut tinggal ~32-48%.
  (Sebelumnya: batas = k x ATR D1, awal k = 0,25 ~ 200 pip, dengan kalibrasi otomatis.)
Pair lain (19 Des 2026): semua angka pip di file ini adalah PIP EMAS, lalu dikonversi ke pair aktif dengan
  aturan tabel "Teori peluang reversal atau pullback": jarak pair = pip emas x 0,1 x (ATR D1 pair / ATR D1 XAUUSD).
  Contoh ATR EURUSD 64 pip & emas 922 pip: batas 300 pip emas = 300 x 64 / 922 = 21 pip EURUSD.
  Catatan pair lain disimpan terpisah (catatan/retrace_log_<PAIR>.csv) supaya skor emas tidak tercampur.
Cara kerja tiap kali trading plan jalan:
  1. Ambil M1 ~2,8 hari, cari gelombang terakhir A->B (zigzag 100 pip, minimal 300 pip, B maks 12 jam lalu)
     dan retrace dari B sampai titik terjauh C sejauh ini.
  2. Catat tebakan PERTAMA untuk gelombang itu di catatan/retrace_log.csv (tidak diubah sesudahnya).
  3. Nilai tebakan lama: LANJUT = harga menembus B lebih dulu; BALIK = harga menembus C lebih dari 50 pip
     lebih dulu; dalam 8 jam tidak keduanya = SIDEWAYS (tidak dihitung).
  4. Kalibrasi harian otomatis DIMATIKAN (KALIBRASI_AKTIF = False) karena batas sekarang tetap 300 pip.
     Kode lama dibiarkan; ubah ke True kalau ingin batas k x ATR yang menyesuaikan diri lagi.
  5. Filter (aturan user): aktif hanya kalau skornya buruk, yaitu dari 10 plan terakhir yang BERLAWANAN dengan
     tebakan retrace (minimal 5), 60% atau lebih kena SL sebelum TP1. Kalau aktif, plan yang berlawanan ditahan.
"""
import csv, json, os
from datetime import datetime, timedelta
import numpy as np
import pandas as pd
import requests

PIP = 0.1
AMBANG, AMBANG_KECIL, MIN_LEG = 100, 30, 300
UMUR_MAKS_JAM = 12
HORIZON_JAM = 8
LEBIH_C_PIP = 50
K_AWAL = 0.25
BATAS_BALIK_PIP = 300      # retrace >= ini = waspada balik arah (aturan user)
KALIBRASI_AKTIF = False    # True = kembali ke batas k x ATR D1 + kalibrasi harian
GRID_K = [round(v, 2) for v in np.arange(0.10, 0.65, 0.05)]
LOG = os.getenv("RETRACE_LOG", "catatan/retrace_log.csv")
STATE = os.getenv("RETRACE_STATE", "catatan/retrace_state.json")
FMT = "%Y-%m-%d %H:%M"
KOLOM = ["id", "waktu", "sesi", "arah_leg", "A", "B", "C", "leg_pip", "retrace_pip", "atr_pip", "k",
         "batas_pip", "struktur", "tebakan", "arah_dukung", "status", "hasil", "benar", "waktu_selesai", "skala"]
# Skala = harga per 1 "pip emas" untuk pair yang sedang dianalisa. Emas: 0,1. Pair lain diisi jalankan().
SKALA = PIP
PIP_TAMPIL = PIP           # ukuran 1 pip pair aktif, hanya untuk teks Telegram
PAIR_KODE = "XAUUSD"


# ------------------------------------------------------------------ data & util
def ambil_m1(simbol="XAU/USD"):
    r = requests.get("https://api.twelvedata.com/time_series", params={
        "symbol": simbol, "interval": "1min", "outputsize": 4000, "timezone": "Asia/Makassar",
        "apikey": os.environ["TWELVEDATA_API_KEY"].strip()}, timeout=60)
    j = r.json()
    if j.get("status") != "ok":
        raise RuntimeError(f"Twelve Data M1 error: {j.get('code')}")
    df = pd.DataFrame(j["values"])
    df["datetime"] = pd.to_datetime(df["datetime"])
    for c in ("open", "high", "low", "close"):
        df[c] = df[c].astype(float)
    return df.sort_values("datetime").reset_index(drop=True)


def zigzag(h, l, ambang):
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


def sesi(jam):
    return "Pagi" if 7 <= jam < 12 else ("Siang" if 12 <= jam < 19 else "Malam")


def hari_dagang(t):
    return (t - timedelta(hours=7)).date()           # hari dagang mulai 07:00 WITA


def baca_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            s = json.load(f)
    except Exception:
        s = {}
    s.setdefault("k", K_AWAL)
    s.setdefault("hari_dicek", "")
    s.setdefault("kalibrasi", [])
    s.setdefault("filter_aktif", False)
    return s


def simpan_state(s):
    os.makedirs(os.path.dirname(STATE) or ".", exist_ok=True)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)


def baca_log():
    if not os.path.exists(LOG):
        return []
    with open(LOG, newline="", encoding="utf-8") as f:
        return [dict(r) for r in csv.DictReader(f)]


def simpan_log(rows):
    os.makedirs(os.path.dirname(LOG) or ".", exist_ok=True)
    tmp = LOG + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=KOLOM)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in KOLOM})
    os.replace(tmp, LOG)


# ------------------------------------------------------------------ analisa saat ini
def analisa(m1, atr_d1, k):
    """Gelombang terakhir & retrace saat ini. None kalau tidak ada gelombang >= 300 pip yang masih baru."""
    if atr_d1 is None or atr_d1 <= 0 or len(m1) < 200:
        return None
    h, l, t = m1.high.values, m1.low.values, m1.datetime
    sw = zigzag(h, l, AMBANG * SKALA)
    if len(sw) < 2:
        return None
    (iA, A, _), (iB, B, tB) = sw[-2], sw[-1]
    leg = abs(B - A) / SKALA
    if leg < MIN_LEG or (t.iloc[-1] - t.iloc[iB]) > timedelta(hours=UMUR_MAKS_JAM):
        return None
    naik = tB == 1
    sesudah = m1.iloc[iB + 1:]
    if not len(sesudah):
        return None
    C = sesudah.low.min() if naik else sesudah.high.max()
    D = abs(B - C) / SKALA
    kecil = [p for (ix, p, tp) in zigzag(h, l, AMBANG_KECIL * SKALA) if iA < ix < iB and tp == (-1 if naik else 1)]
    struktur = 0
    for pm in reversed(kecil):
        if (C < pm) if naik else (C > pm):
            struktur += 1
        else:
            break
    atr_pip = atr_d1 / SKALA                 # ATR dalam pip emas (pair lain: setara ATR emas)
    if KALIBRASI_AKTIF:
        batas = k * atr_pip
    else:
        batas = BATAS_BALIK_PIP
        k = batas / atr_pip                 # hanya untuk catatan: batas 300 pip setara berapa x ATR hari ini
    tebakan = "BALIK" if D >= batas else "LANJUT"
    dukung = ("BUY" if naik else "SELL") if tebakan == "LANJUT" else ("SELL" if naik else "BUY")
    w = t.iloc[-1].to_pydatetime()
    return dict(waktu=w, sesi=sesi(w.hour), arah_leg="NAIK" if naik else "TURUN", A=A, B=B, C=C,
                B_waktu=t.iloc[iB].to_pydatetime(), leg_pip=leg, retrace_pip=D, atr_pip=atr_pip, k=k,
                batas_pip=batas, struktur=struktur, tebakan=tebakan, arah_dukung=dukung,
                harga=m1.close.iloc[-1], skala=SKALA)


# ------------------------------------------------------------------ catat, nilai, kalibrasi
def catat(rows, a):
    rid = f"{a['B_waktu']:%Y-%m-%d %H:%M}|{a['arah_leg']}"
    if any(r["id"] == rid for r in rows):
        return False
    rows.append(dict(id=rid, waktu=a["waktu"].strftime(FMT), sesi=a["sesi"], arah_leg=a["arah_leg"],
                     A=f"{a['A']:.2f}", B=f"{a['B']:.2f}", C=f"{a['C']:.2f}", leg_pip=f"{a['leg_pip']:.0f}",
                     retrace_pip=f"{a['retrace_pip']:.0f}", atr_pip=f"{a['atr_pip']:.0f}", k=f"{a['k']:.2f}",
                     batas_pip=f"{a['batas_pip']:.0f}", struktur=str(a["struktur"]), tebakan=a["tebakan"],
                     arah_dukung=a["arah_dukung"], status="MENUNGGU", skala=f"{a['skala']:.6g}"))
    return True


def nilai(rows, m1):
    awal = m1.datetime.iloc[0]
    for r in rows:
        if r["status"] != "MENUNGGU":
            continue
        t0 = datetime.strptime(r["waktu"], FMT)
        if t0 < awal:
            r.update(status="SELESAI", hasil="DATA_HILANG", benar="")
            continue
        naik = r["arah_leg"] == "NAIK"
        B, C = float(r["B"]), float(r["C"])
        sk = float(r.get("skala") or PIP)
        lewat = C - LEBIH_C_PIP * sk if naik else C + LEBIH_C_PIP * sk
        x = m1[m1.datetime > t0]
        for _, b in x.iterrows():
            if b.datetime > t0 + timedelta(hours=HORIZON_JAM):
                r.update(status="SELESAI", hasil="SIDEWAYS", benar="", waktu_selesai=b.datetime.strftime(FMT))
                break
            tB = b.high > B if naik else b.low < B
            tC = b.low < lewat if naik else b.high > lewat
            if tB and tC:
                r.update(status="SELESAI", hasil="SIDEWAYS", benar="", waktu_selesai=b.datetime.strftime(FMT))
                break
            if tB or tC:
                hasil = "LANJUT" if tB else "BALIK"
                r.update(status="SELESAI", hasil=hasil, benar="1" if hasil == r["tebakan"] else "0",
                         waktu_selesai=b.datetime.strftime(FMT))
                break


def kalibrasi(rows, st, sekarang):
    """Cek tiap hari dagang yang sudah lewat, sekali saja. Kembalikan teks pemberitahuan (atau '')."""
    if not KALIBRASI_AKTIF:
        return ""                                        # batas tetap 300 pip -> tidak dikalibrasi
    kemarin = hari_dagang(sekarang) - timedelta(days=1)
    dinilai = [r for r in rows if r.get("benar") in ("0", "1")]
    pesan = []
    hari = sorted({hari_dagang(datetime.strptime(r["waktu"], FMT)) for r in dinilai})
    for d in hari:
        if d > kemarin or str(d) <= st["hari_dicek"]:
            continue
        x = [r for r in dinilai if hari_dagang(datetime.strptime(r["waktu"], FMT)) == d]
        st["hari_dicek"] = str(d)
        if len(x) < 3:
            continue
        akur = np.mean([r["benar"] == "1" for r in x])
        if akur >= 0.5:
            continue                                     # seimbang / bagus -> tidak diubah
        sampel = [r for r in dinilai if hari_dagang(datetime.strptime(r["waktu"], FMT)) <= d][-20:]
        if len(sampel) < 8:
            continue
        D = np.array([float(r["retrace_pip"]) for r in sampel])
        atr = np.array([float(r["atr_pip"]) for r in sampel])
        balik = np.array([r["hasil"] == "BALIK" for r in sampel])
        skor = [((D >= kk * atr) == balik).mean() for kk in GRID_K]
        best = max(skor)
        k_baru = min([kk for kk, s in zip(GRID_K, skor) if s == best], key=lambda kk: abs(kk - st["k"]))
        k_lama = st["k"]
        st["k"] = float(k_baru)
        st["kalibrasi"].append(dict(hari=str(d), akurasi=round(float(akur), 2), k_lama=k_lama, k_baru=float(k_baru)))
        pesan.append(f"♻️ <b>Kalibrasi retrace</b>: tebakan {d:%d %b} hanya benar {akur*100:.0f}% "
                     f"({len(x)} kejadian). Batas diubah {k_lama:.2f} → {k_baru:.2f} × ATR D1 "
                     f"(dari {len(sampel)} kejadian terakhir, akurasi {best*100:.0f}%).")
    return "\n".join(pesan)


def cek_filter(plan_rows, st):
    """Filter aktif kalau plan BERLAWANAN tebakan retrace sering kena SL (>= 60% dari 10 terakhir, min 5)."""
    x = [r for r in plan_rows if r.get("retrace") == "BERLAWANAN" and r.get("status") == "SELESAI"
         and r.get("waktu_isi") and r.get("jenis") not in ("PAGI",)]
    x = x[-10:]
    if len(x) < 5:
        st["filter_aktif"] = False
        return False, f"skor belum cukup ({len(x)}/5 plan berlawanan)"
    sl = sum(int(r.get("tp_maks") or 0) == 0 for r in x)
    st["filter_aktif"] = sl / len(x) >= 0.6
    return st["filter_aktif"], f"plan berlawanan kena SL {sl}/{len(x)}"


# ------------------------------------------------------------------ untuk trading plan
def siapkan_pair(pair, atr_d1, atr_emas):
    """Atur skala & file catatan untuk pair aktif. Return teks alasan kalau tidak bisa (else None)."""
    global SKALA, PIP_TAMPIL, PAIR_KODE, LOG, STATE
    if pair is None or pair.emas:
        SKALA, PIP_TAMPIL, PAIR_KODE = PIP, PIP, "XAUUSD"
        return None
    PAIR_KODE, PIP_TAMPIL = pair.kode, pair.pip
    if not atr_d1 or not atr_emas:
        return "ATR D1 pair/emas belum tersedia, batas tidak bisa dikonversi"
    SKALA = PIP * atr_d1 / atr_emas                 # harga per 1 pip emas
    akhiran = f"_{pair.kode}"
    for nama in ("LOG", "STATE"):
        dasar, ext = os.path.splitext(globals()[nama])
        if not dasar.endswith(akhiran):
            globals()[nama] = dasar + akhiran + ext
    return None


def jalankan(atr_d1, plan_rows, pair=None, atr_emas=None, simbol="XAU/USD"):
    """Dipanggil trading plan. Hasil: (analisa|None, state, teks_kalibrasi, info_filter). Gagal -> None.
    Pair selain emas: isi pair (kontrol_pair.Pair), atr_emas (ATR D1 XAUUSD, harga) dan simbol Twelve Data."""
    alasan = siapkan_pair(pair, atr_d1, atr_emas)
    st = baca_state()
    if alasan:
        print("Retrace:", alasan)
        return None, st, "", alasan
    if PAIR_KODE != "XAUUSD":
        plan_rows = []                              # filter retrace hanya untuk plan emas (catatan plan emas)
    try:
        m1 = ambil_m1(simbol)
    except Exception as e:
        print("Retrace: M1 gagal:", e)
        return None, st, "", ""
    rows = baca_log()
    nilai(rows, m1)
    teks_kal = kalibrasi(rows, st, m1.datetime.iloc[-1].to_pydatetime())
    a = analisa(m1, atr_d1, st["k"])
    if a:
        catat(rows, a)
    aktif, info = cek_filter(plan_rows, st)
    if PAIR_KODE != "XAUUSD":
        info = "filter hanya untuk XAUUSD"
    simpan_log(rows)
    simpan_state(st)
    return a, st, teks_kal, info


def label(a, arah_plan):
    if not a:
        return ""
    return "SEARAH" if a["arah_dukung"] == arah_plan else "BERLAWANAN"


def _pip(x_pip_emas):
    """Jarak dalam pip emas -> teks pip pair aktif."""
    return f"{x_pip_emas * SKALA / PIP_TAMPIL:,.0f} pip"


def baris_teks(a, arah_plan, st, info_filter):
    if not a:
        if PAIR_KODE != "XAUUSD" and SKALA == PIP:
            return f"Retrace: belum dihitung ({info_filter})\n" if info_filter else ""
        return f"Retrace: belum ada gelombang ≥ {_pip(MIN_LEG)} yang baru\n"
    lb = label(a, arah_plan)
    agresif = "AGRESIF" if a["atr_pip"] >= 800 else "TENANG"
    arti = (f"tren {a['arah_leg'].lower()} kemungkinan LANJUT" if a["tebakan"] == "LANJUT"
            else f"WASPADA BALIK dari tren {a['arah_leg'].lower()}")
    setara = "" if PAIR_KODE == "XAUUSD" else f" = {a['batas_pip']:.0f} pip emas × ATR {PAIR_KODE}/ATR emas"
    ket_batas = f"{a['k']:.2f}×ATR" if KALIBRASI_AKTIF else f"tetap, ≈{a['k']:.2f}×ATR"
    if PAIR_KODE == "XAUUSD":
        ket_batas += f", pasar {agresif}"
    return (f"Retrace: {_pip(a['retrace_pip'])} dari gelombang {_pip(a['leg_pip'])}, "
            f"tembus {a['struktur']} struktur | batas {_pip(a['batas_pip'])}{setara} ({ket_batas})\n"
            f"→ {arti} — {'✅' if lb == 'SEARAH' else '⚠️'} {lb} plan "
            f"| filter {'AKTIF' if st.get('filter_aktif') else 'pantau'} ({info_filter})\n")


def ringkasan(hari=7, sekarang=None):
    rows = baca_log()
    st = baca_state()
    sekarang = sekarang or datetime.utcnow() + timedelta(hours=8)
    x = [r for r in rows if datetime.strptime(r["waktu"], FMT) >= sekarang - timedelta(days=hari)]
    dinilai = [r for r in x if r.get("benar") in ("0", "1")]
    b = ["\n<b>Tebakan retrace</b> (LANJUT/BALIK):"]
    if not dinilai:
        b.append("• belum ada tebakan yang selesai dinilai")
    else:
        pct = lambda xs: f"{sum(r['benar'] == '1' for r in xs)}/{len(xs)} ({np.mean([r['benar'] == '1' for r in xs])*100:.0f}%)" if xs else "-"
        b.append(f"• Benar: {pct(dinilai)} | sideways/tidak dihitung: {sum(r.get('hasil') == 'SIDEWAYS' for r in x)}")
        b.append("• Per sesi: " + " | ".join(f"{s} {pct([r for r in dinilai if r['sesi'] == s])}"
                                             for s in ("Pagi", "Siang", "Malam")))
    kal = [k for k in st["kalibrasi"] if k["hari"] >= str((sekarang - timedelta(days=hari)).date())]
    if KALIBRASI_AKTIF:
        b.append(f"• Batas sekarang {st['k']:.2f} × ATR D1 | kalibrasi minggu ini: {len(kal)} kali")
    else:
        b.append(f"• Batas waspada balik: {BATAS_BALIK_PIP} pip (tetap, tanpa kalibrasi)")
    b.append(f"• Filter: {'AKTIF' if st.get('filter_aktif') else 'belum aktif (pantau skor)'}")
    return "\n".join(b)
