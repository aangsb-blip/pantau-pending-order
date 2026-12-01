"""
trading_plan_harian.py
Kirim TRADING PLAN XAUUSD harian (gambar chart + teks) ke Telegram.
Data: Twelve Data (XAU/USD, M15). Tanpa AI, murni aturan teknikal.

Secret / env yang dibutuhkan:
  TWELVEDATA_API_KEY  -> API key Twelve Data (sama dengan pantau_momen.py)
  TELEGRAM_TOKEN      -> token bot Telegram (sama dengan gold_agent)
  TELEGRAM_CHAT_ID    -> chat id tujuan (sama dengan gold_agent)
Opsional:
  KIRIM_TES=1         -> pakai data contoh (tanpa internet), hanya simpan gambar
"""
import os, re
import numpy as np
import pandas as pd
import requests
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

SIMBOL = "XAU/USD"
TF = "15min"
JUMLAH_BAR = 320          # >200 supaya EMA200 valid
TAMPIL_BAR = 96           # 96 candle M15 = 24 jam terakhir
LOOKBACK_SWING = 16       # 16 bar M15 = 4 jam, untuk cari swing high/low
R_TP = (1.5, 2.5, 4.0)    # TP dalam kelipatan risiko (R)
ZONA_ATR = 0.5            # tebal zona entry = 0.5 x ATR M15
SL_ATR = 1.0              # SL = 1 x ATR di luar zona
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

    akhir = df.iloc[-LOOKBACK_SWING:]
    if arah == "SELL":
        atas = max(akhir["high"].max(), harga + 0.25 * atr)
        bawah = atas - ZONA_ATR * atr
        sl = atas + SL_ATR * atr
        entry = (atas + bawah) / 2
        risk = sl - entry
        tps = [entry - k * risk for k in R_TP]
        geser = min(0, akhir["low"].min() - tps[0])   # TP1 minimal di swing low terdekat
        tps = [v + geser for v in tps]
        batal = f"M15 close di atas {atas:,.2f}"
    else:
        bawah = min(akhir["low"].min(), harga - 0.25 * atr)
        atas = bawah + ZONA_ATR * atr
        sl = bawah - SL_ATR * atr
        entry = (atas + bawah) / 2
        risk = entry - sl
        tps = [entry + k * risk for k in R_TP]
        geser = max(0, akhir["high"].max() - tps[0])  # TP1 minimal di swing high terdekat
        tps = [v + geser for v in tps]
        batal = f"M15 close di bawah {bawah:,.2f}"

    return dict(arah=arah, kekuatan=kekuatan, harga=harga, atr=atr,
                ema50=e50, ema200=e200, zona=(bawah, atas), entry=entry,
                sl=sl, tps=tps, risk=risk, batal=batal,
                ema50_seri=ema50, waktu=df["datetime"].iloc[-1])

# ---------------------------------------------------------------- gambar
def gambar(df, p, path):
    d = df.iloc[-TAMPIL_BAR:].reset_index(drop=True)
    n = len(d)
    ext = 30                                  # ruang proyeksi ke kanan
    fig, ax = plt.subplots(figsize=(10, 6.2), dpi=150)
    fig.patch.set_facecolor("#0b1030"); ax.set_facecolor("white")

    for i, r in d.iterrows():
        naik = r.close >= r.open
        warna = "#26a69a" if naik else "#ef5350"
        ax.vlines(i, r.low, r.high, color=warna, lw=0.8)
        ax.add_patch(Rectangle((i - 0.3, min(r.open, r.close)), 0.6,
                               max(abs(r.close - r.open), 0.01), color=warna))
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

    garis = [(sl, f"SL {sl:,.2f}", "#d62828"),
             (atas, f"{atas:,.2f}", "#1a4fa0"), (bawah, f"{bawah:,.2f}", "#1a4fa0")]
    garis += [(v, f"TP{i+1} {v:,.2f}", "#1a4fa0") for i, v in enumerate(p["tps"])]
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
    ax.set_title("XAUUSD · M15" + (f"   |   {LABEL}" if LABEL else ""), fontsize=9, loc="left", color="white")
    tgl = p["waktu"].strftime("%d %b %Y %H:%M")
    fig.text(.05, .93, f"TRADING PLAN XAUUSD / GOLD (M15) — {tgl}", color="white", fontsize=15, weight="bold")
    fig.text(.05, .03, f"Prediksi: {p['kekuatan']}  |  {p['arah']} {bawah:,.2f}–{atas:,.2f}  |  "
             f"SL {sl:,.2f}", color="#ffb703", fontsize=10.5, weight="bold")
    plt.subplots_adjust(top=.87, bottom=.11, left=.07, right=.84)
    plt.savefig(path, facecolor=fig.get_facecolor()); plt.close(fig)

# ---------------------------------------------------------------- teks & kirim
def teks_plan(p):
    b, a = p["zona"]
    tp = "\n".join(f"TP{i+1}: {v:,.2f}" for i, v in enumerate(p["tps"]))
    sesi = f"⏰ {LABEL}\n" if LABEL else ""
    return (f"📊 <b>TRADING PLAN XAUUSD (M15)</b> — {p['waktu']:%a, %d %b %Y %H:%M} WITA\n" + sesi +
            f"Harga terakhir: {p['harga']:,.2f}\n"
            f"Prediksi: <b>{p['kekuatan']}</b>\n\n"
            f"<b>{p['arah']} AREA: {b:,.2f} – {a:,.2f}</b>\n"
            f"SL: {p['sl']:,.2f}\n{tp}\n"
            f"R:R ≈ " + " / ".join(f"1:{abs(v - p['entry']) / p['risk']:.1f}" for v in p["tps"]) + "\n\n"
            f"❌ Batal jika {p['batal']}\n"
            f"ATR M15: {p['atr']:,.2f} | EMA50: {p['ema50']:,.2f} | EMA200: {p['ema200']:,.2f}\n"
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

def main():
    df = ambil_data()
    p = hitung_plan(df)
    path = "trading_plan.png"
    gambar(df, p, path)
    caption = teks_plan(p)
    print(caption)
    if os.getenv("KIRIM_TES") == "1":
        print(f"[tes] gambar disimpan di {path}, tidak dikirim")
        return
    kirim(path, caption)
    print("Terkirim ke Telegram")

if __name__ == "__main__":
    main()
