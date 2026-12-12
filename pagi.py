"""
pagi.py - Aturan khusus PAGI (dipilih dari uji_pagi.py, 12 Des 2026, 37 hari dagang):
  Rentang = high/low candle M15 08:00-08:59 WITA.
  09:00-10:59: sisi rentang yang tersentuh PERTAMA dilawan (dianggap sapuan):
     tersentuh atas -> SELL LIMIT di high rentang | tersentuh bawah -> BUY LIMIT di low rentang
  SL = setengah rentang di luar sisi itu, TP = tengah rentang (R:R 1:1).
  Belum kena SL/TP sampai candle 23:45 -> tutup di harga close (R pecahan).
  Candle yang menyentuh dua sisi sekaligus -> hari itu dilewati.
  Hasil uji: 34 trade, 65% kena TP, +10 R; paruh pertama +6 R, paruh kedua +4 R.
"""
from datetime import datetime, time, timedelta

JAM_RENTANG = (time(8, 0), time(9, 0))
BATAS_ENTRY = time(11, 0)


def rentang(df, tanggal):
    """(high, low) rentang 08:00-08:59 tanggal itu, atau None kalau candle belum lengkap (<4)."""
    h = df[(df["datetime"].dt.date == tanggal)]
    rg = h[(h["datetime"].dt.time >= JAM_RENTANG[0]) & (h["datetime"].dt.time < JAM_RENTANG[1])]
    if len(rg) < 4:
        return None
    return float(rg["high"].max()), float(rg["low"].min())


def level(hi, lo):
    setengah = (hi - lo) / 2
    return dict(hi=hi, lo=lo, tengah=(hi + lo) / 2, setengah=setengah,
                sl_sell=hi + setengah, sl_buy=lo - setengah)


def simulasi(df, tanggal, hi, lo):
    """Status trade pagi pada data sejauh ini.
    Hasil dict: status MENUNGGU / DUA_SISI / TIDAK_TERISI / AKTIF / SELESAI,
    plus arah, waktu_isi, hasil (TP/SL/BATAS_WAKTU), r, waktu_selesai bila ada."""
    L = level(hi, lo)
    h = df[(df["datetime"].dt.date == tanggal) & (df["datetime"].dt.time >= JAM_RENTANG[1])]
    h = h.reset_index(drop=True)
    akhir_hari = datetime.combine(tanggal, time(23, 45))
    arah = None
    for i, b in h.iterrows():
        if arah is None:
            if b["datetime"].time() >= BATAS_ENTRY:
                return dict(status="TIDAK_TERISI", waktu_selesai=b["datetime"])
            atas, bawah = b["high"] >= hi, b["low"] <= lo
            if atas and bawah:
                return dict(status="DUA_SISI", waktu_selesai=b["datetime"])
            if not (atas or bawah):
                continue
            arah = "SELL" if atas else "BUY"
            isi = hi if atas else lo
            sl = L["sl_sell"] if atas else L["sl_buy"]
            tp = L["tengah"]
            t_isi = b["datetime"]
        beli = arah == "BUY"
        if (b["low"] <= sl) if beli else (b["high"] >= sl):
            return dict(status="SELESAI", arah=arah, waktu_isi=t_isi, hasil="SL", r=-1.0,
                        waktu_selesai=b["datetime"], isi=isi, sl=sl, tp=tp)
        if (b["high"] >= tp) if beli else (b["low"] <= tp):
            return dict(status="SELESAI", arah=arah, waktu_isi=t_isi, hasil="TP", r=1.0,
                        waktu_selesai=b["datetime"], isi=isi, sl=sl, tp=tp)
        if b["datetime"] >= akhir_hari:
            r = ((b["close"] - isi) if beli else (isi - b["close"])) / L["setengah"]
            return dict(status="SELESAI", arah=arah, waktu_isi=t_isi, hasil="BATAS_WAKTU", r=r,
                        waktu_selesai=b["datetime"], isi=isi, sl=sl, tp=tp)
    if arah:
        return dict(status="AKTIF", arah=arah, waktu_isi=t_isi, isi=isi, sl=sl, tp=tp)
    if len(h) and h["datetime"].iloc[-1].time() >= BATAS_ENTRY:
        return dict(status="TIDAK_TERISI", waktu_selesai=h["datetime"].iloc[-1])
    return dict(status="MENUNGGU")
