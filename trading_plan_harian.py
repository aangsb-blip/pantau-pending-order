"""
trading_plan_harian.py
Kirim TRADING PLAN XAUUSD harian (gambar chart + teks) ke Telegram.
Data: Twelve Data (XAU/USD, M15). Tanpa AI, murni aturan teknikal.

Secret / env yang dibutuhkan:
  TWELVEDATA_API_KEY  -> API key Twelve Data (sama dengan pantau_momen.py)
  TELEGRAM_TOKEN      -> token bot Telegram (sama dengan gold_agent)
  TELEGRAM_CHAT_ID    -> chat id tujuan (sama dengan gold_agent)
Opsional:
  KIRIM_TES=1         -> pakai data contoh, hanya simpan gambar; catatan ditulis ke file sementara
                         (FastBull tetap diambil sungguhan untuk menguji koneksinya)

Perubahan 14 Des 2026 (diuji ulang Januari 2027 lewat ringkasan mingguan):
  - Entry = tepi area terdekat (limit), R:R di pesan dihitung dari situ (= R:R sungguhan).
    (Entry tengah area sudah diuji 12 Des dan lebih buruk: -12,1 R vs -8,4 R, jadi tidak dipakai.)
  - Plan pagi 08:00-09:29 WITA ditahan (jam sapuan rentang Asia). Tetap dicatat sebagai BAYANGAN.
  - Label FastBull (uji): SEARAH / BERLAWANAN dengan sinyal kontrarian posisi ritel. Tidak memblokir.
Perubahan 16 Des 2026: tebakan retrace (retrace_pantau.py) di setiap plan emas + skor + kalibrasi harian.
  Jadi FILTER (plan berlawanan ditahan, dicatat jenis TAHAN_RETRACE) hanya kalau skornya menunjukkan plan
  berlawanan sering kena SL.
"""
import os, re, sys
import numpy as np
import pandas as pd
import requests
import catatan_plan as C
import fastbull_sinyal as FB
import retrace_pantau as RT
import pagi as PG
import kontrol_pair as KP
from datetime import datetime
from zoneinfo import ZoneInfo
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

SIMBOL = "XAU/USD"        # diganti pair aktif (/request di Telegram) di main()
P = KP.Pair("XAUUSD")     # format harga & pip sesuai pair
TF = "15min"
JUMLAH_BAR = 320          # >200 supaya EMA200 valid
TAMPIL_BAR = 96           # 96 candle M15 = 24 jam terakhir
LOOKBACK_SWING = 16       # 16 bar M15 = 4 jam, untuk cari swing high/low
R_TP = (1.5, 2.5, 4.0)    # TP dalam kelipatan risiko (R)
ZONA_ATR = 0.5            # tebal zona entry minimal = 0.5 x ATR M15
SL_ATR = 1.0              # SL = 1 x ATR di luar zona
# Aturan 1: area entry dari gelombang (leg) impuls terakhir, bukan swing lama
RETRACE = (0.30, 0.60)    # zona entry = retrace 30%-60% dari leg terakhir
# Aturan 2: filter kondisi -> "TIDAK ADA SETUP"
BATAS_ATR_TERPAKAI = 1.00 # gerak hari ini >= 100% ATR D1 -> jangan kejar
BATAS_JARAK_D1 = 0.40     # area entry lebih jauh dari 40% ATR D1 -> tidak relevan
ATR_D1_PERIODE = 14
# Aturan 3: plan pagi ditahan selama jam sapuan rentang Asia (data 4-11 Des: TP1 hanya 2/10)
TAHAN_PAGI = ((8, 0), (9, 30))   # [08:00, 09:30) WITA, Senin-Jumat
JAM_AWAL_HARI = 8         # awal hari = 08:00 WITA (= 00:00 waktu server/GMT, sama dengan Peta Harian)
TZ = "Asia/Makassar"
LABEL = os.getenv("SESI_LABEL", "").strip()   # dari Apps Script, mis. "Sesi Pagi · impulsif 08:15–08:30"

# ---------------------------------------------------------------- data
def ambil_data():
    if os.getenv("KIRIM_TES") == "1":
        return data_contoh()
    r = requests.get("https://api.twelvedata.com/time_series", params={
        "symbol": SIMBOL, "interval": TF, "outputsize": JUMLAH_BAR,
        "timezone": TZ, "apikey": os.environ["TWELVEDATA_API_KEY"].strip()}, timeout=30)
    j = r.json()
    if j.get("status") != "ok":
        raise RuntimeError(f"Twelve Data error: {j.get('code')} {j.get('message', '')[:80]}")
    df = pd.DataFrame(j["values"])
    df["datetime"] = pd.to_datetime(df["datetime"])
    for c in ("open", "high", "low", "close"):
        df[c] = df[c].astype(float)
    return df.sort_values("datetime").reset_index(drop=True)

def ambil_d1(simbol=None):
    """Candle harian (zona waktu UTC = hari server broker). Gagal -> None, plan tetap jalan."""
    if os.getenv("KIRIM_TES") == "1":
        return None
    try:
        r = requests.get("https://api.twelvedata.com/time_series", params={
            "symbol": simbol or SIMBOL, "interval": "1day", "outputsize": ATR_D1_PERIODE + 6,
            "timezone": "UTC", "apikey": os.environ["TWELVEDATA_API_KEY"].strip()}, timeout=30)
        j = r.json()
        if j.get("status") != "ok":
            print("D1 gagal:", j.get("code"))
            return None
        d = pd.DataFrame(j["values"])
        d["datetime"] = pd.to_datetime(d["datetime"])
        for c in ("open", "high", "low", "close"):
            d[c] = d[c].astype(float)
        return d.sort_values("datetime").reset_index(drop=True)
    except Exception as e:
        print("D1 gagal:", type(e).__name__)
        return None

def hitung_atr_d1(d1, df):
    """ATR D1 (SMA TR 14, candle hari ini tidak dihitung) + gerak hari ini dari data M15."""
    awal = df["datetime"].iloc[-1].normalize() + pd.Timedelta(hours=JAM_AWAL_HARI)
    if df["datetime"].iloc[-1] < awal:
        awal -= pd.Timedelta(days=1)
    hari_ini = df[df["datetime"] >= awal]
    gerak = (hari_ini["high"].max() - hari_ini["low"].min()) if len(hari_ini) else 0.0
    if d1 is None or len(d1) < ATR_D1_PERIODE + 2:
        return None, gerak
    tgl_hari_ini = (awal - pd.Timedelta(hours=JAM_AWAL_HARI)).normalize()
    d = d1[d1["datetime"].dt.normalize() < tgl_hari_ini]
    c = d["close"]
    tr = pd.concat([d["high"] - d["low"], (d["high"] - c.shift()).abs(),
                    (d["low"] - c.shift()).abs()], axis=1).max(axis=1)
    atr_d1 = tr.iloc[-ATR_D1_PERIODE:].mean()
    return atr_d1, gerak

def data_contoh():
    rng = np.random.default_rng(3)
    n = JUMLAH_BAR
    trend = np.concatenate([np.linspace(3720, 3600, n - 60), np.linspace(3600, 3660, 60)])
    close = trend + rng.normal(0, 3, n)
    open_ = np.r_[close[0], close[:-1]]
    high = np.maximum(open_, close) + rng.uniform(1, 6, n)
    low = np.minimum(open_, close) - rng.uniform(1, 6, n)
    t = pd.date_range(end=pd.Timestamp.now().floor("15min"), periods=n, freq="15min")
    return pd.DataFrame({"datetime": t, "open": open_, "high": high, "low": low, "close": close})

# ---------------------------------------------------------------- logika plan
def hitung_plan(df):
    c = df["close"]
    ema50 = c.ewm(span=50, adjust=False).mean()
    ema200 = c.ewm(span=200, adjust=False).mean()
    tr = pd.concat([df["high"] - df["low"],
                    (df["high"] - c.shift()).abs(),
                    (df["low"] - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14).mean().iloc[-1]
    harga = c.iloc[-1]
    e50, e200 = ema50.iloc[-1], ema200.iloc[-1]

    if harga < e50 and e50 < e200:
        arah, kekuatan = "SELL", "BEARISH kuat"
    elif harga > e50 and e50 > e200:
        arah, kekuatan = "BUY", "BULLISH kuat"
    elif harga < e50:
        arah, kekuatan = "SELL", "BEARISH lemah"
    else:
        arah, kekuatan = "BUY", "BULLISH lemah"

    akhir = df.iloc[-LOOKBACK_SWING:].reset_index(drop=True)
    zona_leg, retrace_lewat = leg_terakhir(akhir, arah, harga, atr)

    if arah == "SELL":
        if zona_leg:
            bawah, atas = zona_leg
        else:
            atas = max(akhir["high"].max(), harga + 0.25 * atr)
            bawah = atas - ZONA_ATR * atr
        sl = atas + SL_ATR * atr
        entry = (atas + bawah) / 2
        risk = sl - entry
        tps = [entry - k * risk for k in R_TP]
        geser = min(0, akhir["low"].min() - tps[0])   # TP1 minimal di swing low terdekat
        tps = [v + geser for v in tps]
        batal = f"M15 close di atas {P.f(atas)}"
    else:
        if zona_leg:
            bawah, atas = zona_leg
        else:
            bawah = min(akhir["low"].min(), harga - 0.25 * atr)
            atas = bawah + ZONA_ATR * atr
        sl = bawah - SL_ATR * atr
        entry = (atas + bawah) / 2
        risk = entry - sl
        tps = [entry + k * risk for k in R_TP]
        geser = max(0, akhir["high"].max() - tps[0])  # TP1 minimal di swing high terdekat
        tps = [v + geser for v in tps]
        batal = f"M15 close di bawah {P.f(bawah)}"

    return dict(arah=arah, kekuatan=kekuatan, harga=harga, atr=atr,
                ema50=e50, ema200=e200, zona=(bawah, atas), entry=entry,
                sl=sl, tps=tps, risk=risk, batal=batal,
                isi=atas if arah == "BUY" else bawah, dari_leg=bool(zona_leg),
                retrace_lewat=retrace_lewat,
                ema50_seri=ema50, waktu=df["datetime"].iloc[-1])

def leg_terakhir(akhir, arah, harga, atr):
    """Aturan 1: zona entry = retrace 30-60% dari leg impuls terakhir (dalam LOOKBACK_SWING bar).
    BUY: leg dari low terendah ke high tertinggi sesudahnya. SELL: kebalikannya.
    Hasil: ((bawah, atas) atau None jika leg terlalu kecil, retrace_lewat_60%)."""
    r1, r2 = RETRACE
    if arah == "BUY":
        i0 = int(akhir["low"].idxmin())
        lo = akhir["low"].iloc[i0]; hi = akhir["high"].iloc[i0:].max()
        leg = hi - lo
        if leg < atr:                       # leg terlalu kecil -> pakai cara lama
            return None, False
        atas, bawah = hi - r1 * leg, hi - r2 * leg
        if atas - bawah < ZONA_ATR * atr:
            bawah = atas - ZONA_ATR * atr
        lewat = harga < bawah               # retrace sudah > 60%: tren diragukan
        return (bawah, min(atas, harga)) if not lewat else (bawah, atas), lewat
    else:
        i0 = int(akhir["high"].idxmax())
        hi = akhir["high"].iloc[i0]; lo = akhir["low"].iloc[i0:].min()
        leg = hi - lo
        if leg < atr:
            return None, False
        bawah, atas = lo + r1 * leg, lo + r2 * leg
        if atas - bawah < ZONA_ATR * atr:
            atas = bawah + ZONA_ATR * atr
        lewat = harga > atas
        return (max(bawah, harga), atas) if not lewat else (bawah, atas), lewat

def cek_filter(p, atr_d1, gerak):
    """Aturan 2: alasan-alasan TIDAK ADA SETUP (list kosong = plan boleh dikirim)."""
    alasan = []
    if atr_d1:
        terpakai = gerak / atr_d1
        if terpakai >= BATAS_ATR_TERPAKAI:
            alasan.append(f"Gerak hari ini sudah {terpakai*100:.0f}% ATR D1 ({P.pips(gerak)}) — jangan kejar")
        b, a = p["zona"]
        jarak = (p["harga"] - a) if p["arah"] == "BUY" else (b - p["harga"])
        if jarak > BATAS_JARAK_D1 * atr_d1:
            alasan.append(f"Area entry terlalu jauh: {P.pips(jarak)} dari harga "
                          f"(batas {P.pips(BATAS_JARAK_D1*atr_d1)} = {BATAS_JARAK_D1*100:.0f}% ATR D1)")
    if p["retrace_lewat"]:
        alasan.append(f"Harga sudah retrace lebih dari {RETRACE[1]*100:.0f}% gelombang terakhir — arah diragukan")
    return alasan

# ---------------------------------------------------------------- gambar
def gambar(df, p, path):
    d = df.iloc[-TAMPIL_BAR:].reset_index(drop=True)
    n = len(d)
    ext = 30                                  # ruang proyeksi ke kanan
    fig, ax = plt.subplots(figsize=(10, 6.2), dpi=150)
    fig.patch.set_facecolor("#0b1030"); ax.set_facecolor("white")

    # tinggi badan minimum candle doji: 0,2% dari rentang chart (dulu 0,01 tetap = 100 pip di GBPUSD)
    badan_min = max((d["high"].max() - d["low"].min()) * 0.002, 1e-9)
    for i, r in d.iterrows():
        naik = r.close >= r.open
        warna = "#26a69a" if naik else "#ef5350"
        ax.vlines(i, r.low, r.high, color=warna, lw=0.8)
        ax.add_patch(Rectangle((i - 0.3, min(r.open, r.close)), 0.6,
                               max(abs(r.close - r.open), badan_min), color=warna))
    ax.plot(range(n), p["ema50_seri"].iloc[-n:].values, color="#f4a261", lw=1, label="EMA50")

    x0, x1 = n + 1, n + ext - 6
    bawah, atas = p["zona"]; sl = p["sl"]; tp3 = p["tps"][-1]
    ax.fill_between([x0, x1], bawah, atas, color="#9ec1f0", alpha=.7)
    ax.fill_between([x0, x1], min(atas, sl) if p["arah"] == "BUY" else atas, sl,
                    color="#f5b5b5", alpha=.6)
    ax.fill_between([x0, x1], tp3, bawah if p["arah"] == "SELL" else atas,
                    color="#bfe8dc", alpha=.5)
    if p["arah"] == "BUY":
        ax.fill_between([x0, x1], sl, bawah, color="#f5b5b5", alpha=.6)

    garis = [(sl, f"SL {P.f(sl)}", "#d62828"),
             (atas, f"{P.f(atas)}", "#1a4fa0"), (bawah, f"{P.f(bawah)}", "#1a4fa0")]
    garis += [(v, f"TP{i+1} {P.f(v)}", "#1a4fa0") for i, v in enumerate(p["tps"])]
    garis.sort(key=lambda g: g[0])
    min_jarak = (max(g[0] for g in garis) - min(g[0] for g in garis)) * 0.045
    pos_label = []
    for v, _, _ in garis:                     # geser label supaya tidak tumpuk
        y = v if not pos_label or v - pos_label[-1] >= min_jarak else pos_label[-1] + min_jarak
        pos_label.append(y)
    for (v, teks, c), y in zip(garis, pos_label):
        ax.hlines(v, x0, n + ext, colors=c, lw=1.3)
        ax.text(n + ext + 0.5, y, " " + teks, va="center", fontsize=8.5, color="white",
                bbox=dict(boxstyle="square,pad=.25", fc=c, ec=c), clip_on=False)
    ax.text(x1 - 0.5, (atas + bawah) / 2, "Area Entry", ha="right", va="center",
            fontsize=8.5, color="#1a4fa0")
    ax.text(x1 - 0.5, p["isi"], f"Entry {P.f(p['isi'])}", ha="right", va="bottom" if p["arah"] == "BUY" else "top",
            fontsize=8.5, color="#1a4fa0")

    # panah zigzag skenario
    h = p["harga"]; e = p["entry"]; s = -1 if p["arah"] == "SELL" else 1
    px = [n - 1, n + 4, n + 9, n + 13, x1 - 3]
    py = [h, e, e + s * p["risk"] * 1.6, e + s * p["risk"] * 1.0, tp3 - s * p["risk"] * 0.2]
    ax.plot(px[:-1], py[:-1], color="#e63946", lw=2)
    ax.annotate("", xy=(px[-1], py[-1]), xytext=(px[-2], py[-2]),
                arrowprops=dict(arrowstyle="-|>", color="#e63946", lw=2))

    langkah = max(1, n // 6)
    ax.set_xticks(range(0, n, langkah))
    ax.set_xticklabels([d["datetime"].iloc[i].strftime("%d/%m %H:%M") for i in range(0, n, langkah)])
    ax.set_xlim(-1, n + ext)
    lo = min(d["low"].min(), sl, tp3); hi = max(d["high"].max(), sl, tp3)
    ax.set_ylim(lo - (hi - lo) * .05, hi + (hi - lo) * .05)
    ax.tick_params(colors="white"); ax.grid(alpha=.2)
    ax.set_title(f"{P.kode} · M15" + (f"   |   {LABEL}" if LABEL else ""), fontsize=9, loc="left", color="white")
    tgl = p["waktu"].strftime("%d %b %Y %H:%M")
    fig.text(.05, .93, f"TRADING PLAN {P.kode}" + (" / GOLD" if P.emas else "") + f" (M15) — {tgl}", color="white", fontsize=15, weight="bold")
    fig.text(.05, .03, f"Prediksi: {p['kekuatan']}  |  {p['arah']} {P.f(bawah)}–{P.f(atas)}  |  "
             f"SL {P.f(sl)}", color="#ffb703", fontsize=10.5, weight="bold")
    plt.subplots_adjust(top=.87, bottom=.11, left=.07, right=.84)
    plt.savefig(path, facecolor=fig.get_facecolor()); plt.close(fig)

# ---------------------------------------------------------------- teks & kirim
def baris_atr_d1(atr_d1, gerak):
    if not atr_d1:
        return "ATR D1: tidak tersedia (filter jarak/ATR dilewati)\n"
    return f"ATR D1: {P.f(atr_d1)} ({P.pips(atr_d1)}) | terpakai hari ini: {gerak/atr_d1*100:.0f}%\n"

def teks_tanpa_setup(p, alasan, atr_d1, gerak):
    sesi = f"⏰ {LABEL}\n" if LABEL else ""
    b, a = p["zona"]
    return (f"⏸ <b>TRADING PLAN {P.kode} (M15)</b> — {p['waktu']:%a, %d %b %Y %H:%M} WITA\n" + sesi +
            f"Harga terakhir: {P.f(p['harga'])} | Bias: {p['kekuatan']}\n\n"
            f"<b>TIDAK ADA SETUP — jangan kejar</b>\n" +
            "".join(f"• {x}\n" for x in alasan) +
            f"\n(Area {p['arah']} kalau dihitung: {P.f(b)} – {P.f(a)}, tidak disarankan)\n" +
            baris_atr_d1(atr_d1, gerak) +
            f"<i>Tunggu plan berikutnya / kotak pagi besok.</i>")

def jam_tahan_pagi(sekarang=None):
    w = sekarang or datetime.now(ZoneInfo(TZ))
    hm = (w.hour, w.minute)
    return w.weekday() <= 4 and TAHAN_PAGI[0] <= hm < TAHAN_PAGI[1]

def teks_tahan_pagi(p, fb):
    sesi = f"⏰ {LABEL}\n" if LABEL else ""
    return (f"⏸ <b>TRADING PLAN {P.kode} (M15)</b> — {p['waktu']:%a, %d %b %Y %H:%M} WITA\n" + sesi +
            f"Harga terakhir: {P.f(p['harga'])} | Bias: {p['kekuatan']}\n\n"
            f"<b>PLAN PAGI DITAHAN</b>\n"
            f"• Masih jam sapuan rentang Asia (08:00–09:30) — breakout pertama biasanya ±10:00\n"
            f"• Plan pagi khusus (lawan sapuan rentang 08:00–09:00) dikirim ±09:00\n" +
            FB.baris_teks(fb, p["arah"]) +
            f"<i>Plan ini tetap dicatat diam-diam untuk diuji (bayangan).</i>")

def teks_pagi(tanggal, L, s, fb):
    pip = lambda x: f"{x * 10:,.0f} pip"
    t = (f"🌅 <b>PLAN PAGI KHUSUS XAUUSD</b> — {tanggal:%a, %d %b %Y}\n"
         f"Rentang 08:00–09:00: <b>{P.f(L['lo'])} – {P.f(L['hi'])}</b> ({pip(L['hi'] - L['lo'])})\n\n"
         f"Ide: sisi rentang yang disentuh pertama biasanya hanya sapuan, lalu harga kembali ke tengah.\n\n"
         f"🔴 <b>SELL LIMIT {P.f(L['hi'])}</b>\n   SL {P.f(L['sl_sell'])} | TP {P.f(L['tengah'])}\n"
         f"🟢 <b>BUY LIMIT {P.f(L['lo'])}</b>\n   SL {P.f(L['sl_buy'])} | TP {P.f(L['tengah'])}\n\n"
         f"• Pasang keduanya. Yang tersentuh duluan dipakai, <b>hapus yang satunya</b>.\n"
         f"• Hapus semua kalau belum tersentuh sampai 11:00 WITA.\n"
         f"• SL & TP sama-sama {pip(L['setengah'])} (R:R 1:1). Sesuaikan lot dengan jarak SL ini.\n")
    if s["status"] in ("AKTIF", "SELESAI"):
        t += (f"\n⚠️ Sudah tersentuh {s['waktu_isi']:%H:%M}: <b>{s['arah']}</b> di {P.f(s['isi'])}"
              + (f" — sudah selesai: {s['hasil']}" if s["status"] == "SELESAI" else " — masih berjalan") + "\n")
    elif s["status"] == "DUA_SISI":
        t += "\n⚠️ Satu candle sudah menyapu dua sisi — hari ini dilewati.\n"
    elif s["status"] == "TIDAK_TERISI":
        t += "\n⚠️ Sudah lewat 11:00 tanpa tersentuh — hari ini dilewati.\n"
    if fb:
        t += f"FastBull (uji): ritel BUY {fb['buy']*100:.0f}% (median {fb['median']*100:.0f}%) → condong {fb['arah']}\n"
    return t + ("<i>Uji 37 hari (Okt–Des 2026): 65% kena TP, +10 R. "
                "Satu candle menyentuh SL & TP dihitung SL.</i>")

def plan_pagi(df, tes):
    """Mode --pagi (dijalankan ±09:00 WITA)."""
    tgl_env = os.getenv("PAGI_TANGGAL")
    tanggal = (datetime.strptime(tgl_env, "%Y-%m-%d").date() if tgl_env
               else df["datetime"].iloc[-1].date())
    rg = PG.rentang(df, tanggal)
    if not rg:
        print(f"Rentang 08:00–09:00 {tanggal} belum lengkap, tidak ada plan pagi.")
        return
    L = PG.level(*rg)
    s = PG.simulasi(df, tanggal, rg[0], rg[1])
    fb = FB.sinyal()
    teks = teks_pagi(tanggal, L, s, fb)
    print(teks)
    if tes:
        print("[tes] tidak dikirim")
    else:
        kirim_teks(teks)
        print("Terkirim ke Telegram (plan pagi khusus)")
    C.catat_pagi(tanggal, rg[0], rg[1], fb)
    C.evaluasi(df)
    C.simpan()

def teks_plan(p, atr_d1=None, gerak=0.0, fb=None, rt_teks=""):
    b, a = p["zona"]
    tp = "\n".join(f"TP{i+1}: {P.f(v)}" for i, v in enumerate(p["tps"]))
    sesi = f"⏰ {LABEL}\n" if LABEL else ""
    return (f"📊 <b>TRADING PLAN {P.kode} (M15)</b> — {p['waktu']:%a, %d %b %Y %H:%M} WITA\n" + sesi +
            f"Harga terakhir: {P.f(p['harga'])}\n"
            f"Prediksi: <b>{p['kekuatan']}</b>\n\n"
            f"<b>{p['arah']} AREA: {P.f(b)} – {P.f(a)}</b>\n"
            f"Entry (limit, tepi area): <b>{P.f(p['isi'])}</b>\n"
            f"SL: {P.f(p['sl'])}\n{tp}\n"
            f"R:R ≈ " + " / ".join(f"1:{abs(v - p['isi']) / abs(p['isi'] - p['sl']):.1f}" for v in p["tps"]) + "\n\n"
            f"❌ Batal jika {p['batal']}\n"
            f"Area: retrace {RETRACE[0]*100:.0f}–{RETRACE[1]*100:.0f}% gelombang terakhir\n" * p["dari_leg"] +
            baris_atr_d1(atr_d1, gerak) +
            f"ATR M15: {P.f(p['atr'])} | EMA50: {P.f(p['ema50'])} | EMA200: {P.f(p['ema200'])}\n" +
            (FB.baris_teks(fb, p["arah"]) if P.emas else "") + rt_teks +
            f"<i>Skenario teknikal, bukan kepastian. Cek kalender berita sebelum entry.</i>")

def kirim(path, caption):
    raw = os.environ.get("TELEGRAM_TOKEN", "")
    m = re.search(r"\d+:[A-Za-z0-9_-]+", raw)
    token = m.group(0) if m else raw.strip()
    url = f"https://api.telegram.org/bot{token}/sendPhoto"
    with open(path, "rb") as f:
        r = requests.post(url, data={"chat_id": os.environ["TELEGRAM_CHAT_ID"].strip(),
                                     "caption": caption, "parse_mode": "HTML"},
                          files={"photo": f}, timeout=60)
    print("Status Telegram:", r.status_code)   # tanpa isi balasan (log repo publik)
    r.raise_for_status()

def kirim_teks(teks):
    raw = os.environ.get("TELEGRAM_TOKEN", "")
    m = re.search(r"\d+:[A-Za-z0-9_-]+", raw)
    token = m.group(0) if m else raw.strip()
    r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      data={"chat_id": os.environ["TELEGRAM_CHAT_ID"].strip(),
                            "text": teks, "parse_mode": "HTML"}, timeout=30)
    print("Status Telegram:", r.status_code)
    r.raise_for_status()

def main():
    global SIMBOL, P, LABEL
    tes = os.getenv("KIRIM_TES") == "1" or os.getenv("TANPA_KIRIM") == "1"
    aktif = KP.baca()                            # pair pilihan /request di Telegram
    print("Pair aktif:", aktif)
    if aktif.exit:
        print("Mode /exit: semua pengiriman berhenti sampai /request atau /start. Tidak ada yang dikirim.")
        return
    if os.getenv("AKHIR_PEKAN_KRIPTO") == "1":   # jadwal Sabtu/Minggu dari cron: hanya untuk aset kripto
        if not aktif.kripto:
            print(f"Jadwal akhir pekan khusus kripto; pair aktif {aktif.kode} bukan kripto, tidak dikirim.")
            return
        LABEL = LABEL or "Akhir pekan (kripto)"
    if "--ringkasan" not in sys.argv:            # ringkasan = review plan XAUUSD, tetap emas
        if "--pagi" in sys.argv and not aktif.emas:
            print(f"Plan pagi khusus hanya untuk XAUUSD; pair aktif {aktif.kode}, tidak dikirim.")
            return
        P, SIMBOL = aktif, aktif.simbol
    if tes:                                      # jangan sentuh catatan asli saat uji
        import shutil
        if os.path.exists(C.PATH):
            shutil.copy(C.PATH, "/tmp/plan_log_tes.csv")
        C.PATH = "/tmp/plan_log_tes.csv"
        for asli, tmp in ((RT.LOG, "/tmp/retrace_log_tes.csv"), (RT.STATE, "/tmp/retrace_state_tes.json")):
            if os.path.exists(asli):
                shutil.copy(asli, tmp)
        RT.LOG, RT.STATE = "/tmp/retrace_log_tes.csv", "/tmp/retrace_state_tes.json"
    df = ambil_data()
    # 1) nilai hasil plan-plan sebelumnya dari candle M15 terbaru
    #    (catatan & evaluasi hanya untuk XAUUSD; pair lain tidak dicatat supaya review emas tidak tercampur)
    if P.emas:
        C.evaluasi(df)
        C.simpan()

    # 2) mode ringkasan mingguan (dipanggil workflow ringkasan_plan.yml)
    if "--ringkasan" in sys.argv:
        hari = int(os.getenv("RINGKASAN_HARI", "7") or 7)
        teks = C.ringkasan(hari, sekarang=df["datetime"].iloc[-1]) + RT.ringkasan(hari, sekarang=df["datetime"].iloc[-1])
        print(teks)
        if not tes:
            kirim_teks(teks)
        return

    if "--pagi" in sys.argv:
        plan_pagi(df, tes)
        return

    # 3) plan baru
    p = hitung_plan(df)
    atr_d1, gerak = hitung_atr_d1(ambil_d1(), df)
    rt, rt_st, rt_kal, rt_info = (None, {}, "", "")
    if os.getenv("KIRIM_TES") != "1":
        # pair lain: batas retrace dikonversi dari emas lewat ATR D1 pair / ATR D1 XAUUSD (1 permintaan D1 tambahan)
        atr_emas = atr_d1 if P.emas else hitung_atr_d1(ambil_d1("XAU/USD"), df)[0]
        rt, rt_st, rt_kal, rt_info = RT.jalankan(atr_d1, C.muat() if P.emas else [], pair=P,
                                                 atr_emas=atr_emas, simbol=SIMBOL)   # tebakan retrace + skor
        print("Retrace:", rt, "| filter:", rt_info)
        if rt_kal:
            print(rt_kal)
            if not tes:
                kirim_teks(rt_kal)
    rt_label = RT.label(rt, p["arah"])
    rt_teks = RT.baris_teks(rt, p["arah"], rt_st, rt_info)
    alasan = cek_filter(p, atr_d1, gerak)
    if alasan:                                   # Aturan 2: tidak kirim gambar plan
        teks = teks_tanpa_setup(p, alasan, atr_d1, gerak)
        print(teks)
        if tes:
            print("[tes] tidak dikirim")
        else:
            kirim_teks(teks)
            print("Terkirim ke Telegram (tanpa setup)")
        if P.emas:
            C.catat(p, "SKIP", LABEL, "; ".join(alasan))
            C.simpan()
        return

    fb = FB.sinyal() if P.emas else None         # FastBull hanya tersedia untuk XAUUSD
    print("FastBull:", fb)
    fb_label = FB.label(fb, p["arah"])

    if P.emas and (jam_tahan_pagi() or os.getenv("PAKSA_TAHAN_PAGI") == "1"):   # Aturan 3 (khusus emas)
        teks = teks_tahan_pagi(p, fb)
        print(teks)
        if tes:
            print("[tes] tidak dikirim")
        else:
            kirim_teks(teks)
            print("Terkirim ke Telegram (plan pagi ditahan)")
        C.catat(p, "MENUNGGU", LABEL, "Plan pagi ditahan", jenis="BAYANGAN", fb=fb, fb_label=fb_label,
                retrace=rt_label)
        C.simpan()
        return

    if P.emas and rt_st.get("filter_aktif") and rt_label == "BERLAWANAN":     # filter retrace (skor buruk)
        teks = (f"⛔ <b>TRADING PLAN XAUUSD ditahan</b> — {p['waktu']:%a, %d %b %Y %H:%M} WITA\n"
                + (f"⏰ {LABEL}\n" if LABEL else "") +
                f"Plan {p['arah']} berlawanan dengan tebakan retrace, dan plan berlawanan sedang sering kena SL.\n\n"
                + rt_teks + "<i>Plan tetap dicatat diam-diam untuk menilai filter ini.</i>")
        print(teks)
        if not tes:
            kirim_teks(teks)
        C.catat(p, "MENUNGGU", LABEL, "Ditahan filter retrace", jenis="TAHAN_RETRACE",
                fb=fb, fb_label=fb_label, retrace=rt_label)
        C.simpan()
        return

    path = "trading_plan.png"
    gambar(df, p, path)
    caption = teks_plan(p, atr_d1, gerak, fb, rt_teks)
    print(caption)
    if tes:
        print(f"[tes] gambar disimpan di {path}, tidak dikirim")
    else:
        kirim(path, caption)
        print("Terkirim ke Telegram")
    if P.emas:
        C.catat(p, "MENUNGGU", LABEL, fb=fb, fb_label=fb_label, retrace=rt_label)
        C.simpan()

if __name__ == "__main__":
    main()
