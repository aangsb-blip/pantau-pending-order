"""
catatan_plan.py
Mencatat setiap TRADING PLAN yang dikirim, lalu menilai hasilnya dari candle M15:
  - apakah area entry tersentuh (terisi) dalam BATAS_ISI_JAM,
  - setelah terisi, mana yang kena lebih dulu: SL atau TP1/TP2/TP3,
  - ringkasan mingguan untuk Telegram.
Tidak ada "belajar otomatis": aturan plan hanya diubah manual setelah membaca catatan ini.

File catatan: catatan/plan_log.csv (disimpan ke repo oleh workflow).
Aturan penilaian (konservatif):
  - Terisi jika candle SESUDAH candle plan menyentuh kolom entry (v2: tepi area terdekat, sama dengan
    aturan lama). Baris tanpa kolom entry: tepi area (BUY: low <= atas, SELL: high >= bawah).
  - jenis=BAYANGAN: plan pagi yang ditahan (tidak dikirim), tetap dinilai untuk menguji aturan tunda pagi.
  - Pada candle yang sama, SL dianggap kena lebih dulu daripada TP.
  - Tidak terisi dalam BATAS_ISI_JAM  -> TIDAK_TERISI.
  - Terisi tapi belum SL/TP3 dalam BATAS_AKTIF_JAM -> BATAS_WAKTU (tp_maks = TP tertinggi yang sempat tersentuh).
"""
import os, re, csv
from datetime import datetime, timedelta
import pandas as pd

PATH = os.getenv("CATATAN_PATH", "catatan/plan_log.csv")
BATAS_ISI_JAM = 4
BATAS_AKTIF_JAM = 24
PIP = 0.1
FMT = "%Y-%m-%d %H:%M"
KOLOM = ["id", "waktu", "sesi", "arah", "kekuatan", "harga", "bawah", "atas", "sl",
         "tp1", "tp2", "tp3", "status", "waktu_isi", "hasil", "tp_maks",
         "mfe_pip", "mae_pip", "waktu_selesai", "catatan",
         "entry", "versi", "jenis", "fastbull", "fb_buy", "r", "retrace"]

_rows = None


def muat():
    global _rows
    if _rows is None:
        _rows = []
        if os.path.exists(PATH):
            with open(PATH, newline="", encoding="utf-8") as f:
                _rows = [dict(r) for r in csv.DictReader(f)]
    return _rows


def simpan():
    rows = muat()
    d = os.path.dirname(PATH)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = PATH + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=KOLOM)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in KOLOM})
    os.replace(tmp, PATH)


def _f(x):
    return f"{x:.2f}"


def catat(p, status, sesi="", catatan="", jenis="PLAN", fb=None, fb_label="", retrace=""):
    """status: MENUNGGU (plan dikirim / bayangan) atau SKIP (TIDAK ADA SETUP)."""
    rows = muat()
    waktu = p["waktu"].strftime(FMT)
    rid = f"{waktu}|{p['arah']}|{status}" + (f"|{jenis}" if jenis in ("BAYANGAN", "TAHAN_RETRACE") else "")
    if any(r["id"] == rid for r in rows):
        return
    b, a = p["zona"]
    rows.append(dict(id=rid, waktu=waktu, sesi=sesi, arah=p["arah"], kekuatan=p["kekuatan"],
                     harga=_f(p["harga"]), bawah=_f(b), atas=_f(a), sl=_f(p["sl"]),
                     tp1=_f(p["tps"][0]), tp2=_f(p["tps"][1]), tp3=_f(p["tps"][2]),
                     status=status, hasil="", tp_maks="0", catatan=catatan,
                     entry=_f(p.get("isi", p["entry"])), versi="v2", jenis=jenis, fastbull=fb_label,
                     fb_buy=f"{fb['buy']*100:.0f}" if fb else "", retrace=retrace))


def catat_pagi(tanggal, hi, lo, fb=None, sesi="Plan Pagi Khusus"):
    """Satu baris per hari untuk aturan pagi (jenis=PAGI). Arah ditentukan saat terisi."""
    rows = muat()
    waktu = f"{tanggal:%Y-%m-%d} 09:00"
    rid = f"{waktu}|PAGI"
    if any(r["id"] == rid for r in rows):
        return
    rows.append(dict(id=rid, waktu=waktu, sesi=sesi, arah="OCO", kekuatan="", harga="",
                     bawah=_f(lo), atas=_f(hi), sl="", tp1=_f((hi + lo) / 2), tp2="", tp3="",
                     status="MENUNGGU", hasil="", tp_maks="0", versi="pagi1", jenis="PAGI",
                     fastbull=(fb or {}).get("arah", ""), fb_buy=f"{fb['buy']*100:.0f}" if fb else ""))


def _evaluasi_pagi(r, df):
    import pagi
    tanggal = datetime.strptime(r["waktu"], FMT).date()
    s = pagi.simulasi(df, tanggal, float(r["atas"]), float(r["bawah"]))
    if s["status"] in ("MENUNGGU",):
        return
    if s["status"] in ("TIDAK_TERISI", "DUA_SISI"):
        r.update(status="SELESAI", hasil=s["status"], waktu_selesai=s["waktu_selesai"].strftime(FMT))
        return
    fb = r.get("fastbull") or ""
    if fb in ("BUY", "SELL"):                    # simpan arah FastBull lalu ubah ke SEARAH/BERLAWANAN
        r["catatan"] = f"FastBull condong {fb}"
        r["fastbull"] = "SEARAH" if fb == s["arah"] else "BERLAWANAN"
    r.update(arah=s["arah"], waktu_isi=s["waktu_isi"].strftime(FMT), sl=_f(s["sl"]),
             entry=_f(s["isi"]), status="AKTIF")
    if s["status"] == "SELESAI":
        r.update(status="SELESAI", hasil=s["hasil"], r=f"{s['r']:.2f}",
                 tp_maks="1" if s["hasil"] == "TP" else "0",
                 waktu_selesai=s["waktu_selesai"].strftime(FMT))


def evaluasi(df):
    """Nilai semua plan MENUNGGU/AKTIF memakai candle M15 (datetime WITA, naive)."""
    rows = muat()
    if df is None or not len(df):
        return
    awal_data = df["datetime"].iloc[0]
    akhir_data = df["datetime"].iloc[-1]
    for r in rows:
        if r["status"] not in ("MENUNGGU", "AKTIF"):
            continue
        t0 = datetime.strptime(r["waktu"], FMT)
        if r.get("jenis") == "PAGI" and t0 >= awal_data:
            _evaluasi_pagi(r, df)
            continue
        if t0 < awal_data:
            r.update(status="SELESAI", hasil="DATA_HILANG", waktu_selesai=akhir_data.strftime(FMT))
            continue
        beli = r["arah"] == "BUY"
        bawah, atas, sl = float(r["bawah"]), float(r["atas"]), float(r["sl"])
        tps = [float(r["tp1"]), float(r["tp2"]), float(r["tp3"])]
        bars = df[df["datetime"] > t0]
        t_isi = datetime.strptime(r["waktu_isi"], FMT) if r.get("waktu_isi") else None
        if r.get("entry"):                      # v2: limit di kolom entry (tepi area)
            isi = float(r["entry"])
        else:                                   # baris lama: tepi area
            isi = atas if beli else bawah
        tp_maks, mfe, mae = 0, 0.0, 0.0
        hasil = None
        for _, b in bars.iterrows():
            t = b["datetime"]
            if t_isi is None:
                if t > t0 + timedelta(hours=BATAS_ISI_JAM):
                    hasil = ("TIDAK_TERISI", t)
                    break
                kena = b["low"] <= isi if beli else b["high"] >= isi
                if not kena:
                    continue
                t_isi = t
            if t < t_isi:
                continue
            if t > t_isi + timedelta(hours=BATAS_AKTIF_JAM):
                hasil = ("BATAS_WAKTU", t)
                break
            if beli:
                mae = max(mae, (isi - b["low"]) / PIP)
                if b["low"] <= sl:
                    hasil = ("SL", t)
                    break
                mfe = max(mfe, (b["high"] - isi) / PIP)
                tp_maks = max([tp_maks] + [k + 1 for k, v in enumerate(tps) if b["high"] >= v])
            else:
                mae = max(mae, (b["high"] - isi) / PIP)
                if b["high"] >= sl:
                    hasil = ("SL", t)
                    break
                mfe = max(mfe, (isi - b["low"]) / PIP)
                tp_maks = max([tp_maks] + [k + 1 for k, v in enumerate(tps) if b["low"] <= v])
            if tp_maks == 3:
                hasil = ("TP3", t)
                break
        if t_isi is not None:
            r.update(waktu_isi=t_isi.strftime(FMT), tp_maks=str(tp_maks),
                     mfe_pip=f"{mfe:.0f}", mae_pip=f"{mae:.0f}", status="AKTIF")
        if hasil:
            r.update(status="SELESAI", hasil=hasil[0], waktu_selesai=hasil[1].strftime(FMT))
        elif t_isi is None and akhir_data > t0 + timedelta(hours=BATAS_ISI_JAM):
            r.update(status="SELESAI", hasil="TIDAK_TERISI", waktu_selesai=akhir_data.strftime(FMT))


def ringkasan(hari=7, sekarang=None):
    rows = muat()
    sekarang = sekarang or datetime.utcnow() + timedelta(hours=8)   # WITA
    batas = sekarang - timedelta(days=hari)
    r = [x for x in rows if datetime.strptime(x["waktu"], FMT) >= batas]
    bayangan = [x for x in r if x.get("jenis") == "BAYANGAN"]
    khusus_pagi = [x for x in r if x.get("jenis") == "PAGI"]
    ditahan_rt = [x for x in r if x.get("jenis") == "TAHAN_RETRACE"]
    plan = [x for x in r if x["status"] != "SKIP" and x.get("jenis") not in ("BAYANGAN", "PAGI", "TAHAN_RETRACE")]
    skip = [x for x in r if x["status"] == "SKIP"]
    if not r:
        return f"📒 <b>RINGKASAN TRADING PLAN</b> ({hari} hari)\nBelum ada catatan."
    terisi = [x for x in plan if x.get("waktu_isi")]
    selesai = [x for x in terisi if x["status"] == "SELESAI"]
    aktif = [x for x in terisi if x["status"] == "AKTIF"]
    tdk = [x for x in plan if x["hasil"] == "TIDAK_TERISI"]
    menunggu = [x for x in plan if x["status"] == "MENUNGGU"]

    def n_tp(k):
        return sum(int(x["tp_maks"] or 0) >= k for x in selesai)
    sl0 = sum(x["hasil"] == "SL" and int(x["tp_maks"] or 0) == 0 for x in selesai)

    def pct(a, b):
        return f"{a}/{b} ({a / b * 100:.0f}%)" if b else f"{a}/0"

    baris = [f"📒 <b>RINGKASAN TRADING PLAN</b> — {batas:%d %b} s/d {sekarang:%d %b %Y}",
             f"Plan dikirim: {len(plan)} | TIDAK ADA SETUP: {len(skip)}",
             f"Area terisi: {pct(len(terisi), len(plan) - len(menunggu))} | tidak terisi: {len(tdk)}",
             "",
             f"<b>Dari {len(selesai)} plan terisi yang sudah selesai:</b>",
             f"• Sampai TP1: {pct(n_tp(1), len(selesai))}",
             f"• Sampai TP2: {pct(n_tp(2), len(selesai))}",
             f"• Sampai TP3: {pct(n_tp(3), len(selesai))}",
             f"• Kena SL sebelum TP1: {pct(sl0, len(selesai))}"]
    if aktif:
        baris.append(f"Masih berjalan: {len(aktif)}")
    # per arah & per sesi
    for judul, kunci in (("Arah", "arah"), ("Sesi", "sesi")):
        grup = {}
        for x in selesai:
            g = (x.get(kunci) or "-").split("·")[0].strip() or "-"
            grup.setdefault(g, []).append(x)
        if grup:
            baris.append(f"\n<b>Per {judul.lower()}</b> (TP1 tercapai / selesai):")
            for g, xs in sorted(grup.items()):
                baris.append(f"• {g}: {sum(int(x['tp_maks'] or 0) >= 1 for x in xs)}/{len(xs)}")
    def tp1(xs):
        xs = [x for x in xs if x["status"] == "SELESAI" and x.get("waktu_isi")]
        return pct(sum(int(x["tp_maks"] or 0) >= 1 for x in xs), len(xs))

    fb = [x for x in selesai if x.get("fastbull")]
    if fb:
        baris.append("\n<b>FastBull (uji)</b> (TP1 tercapai / selesai):")
        for lb in ("SEARAH", "BERLAWANAN"):
            baris.append(f"• {lb}: {tp1([x for x in fb if x['fastbull'] == lb])}")
    rt = [x for x in selesai if x.get("retrace")]
    if rt:
        baris.append("\n<b>Retrace (uji)</b> (TP1 tercapai / selesai):")
        for lb in ("SEARAH", "BERLAWANAN"):
            baris.append(f"• Plan {lb}: {tp1([x for x in rt if x['retrace'] == lb])}")
    if ditahan_rt:
        baris.append(f"• Ditahan filter retrace: {len(ditahan_rt)} plan, seandainya dikirim TP1: {tp1(ditahan_rt)}")
    if khusus_pagi:
        sel = [x for x in khusus_pagi if x["status"] == "SELESAI" and x.get("waktu_isi")]
        rs = [float(x["r"] or 0) for x in sel]
        baris.append(f"\n<b>Plan pagi khusus</b> (lawan sapuan rentang 08:00–09:00): {len(khusus_pagi)} hari")
        if sel:
            baris.append(f"• Kena TP: {pct(sum(x['hasil'] == 'TP' for x in sel), len(sel))} | total {sum(rs):+.1f} R")
        baris.append(f"• Tidak terisi / dua sisi: {sum(x['hasil'] in ('TIDAK_TERISI', 'DUA_SISI') for x in khusus_pagi)}")
    if bayangan:
        tdk_b = sum(x["hasil"] == "TIDAK_TERISI" for x in bayangan)
        baris.append(f"\n<b>Plan pagi yang ditahan</b> (bayangan, tidak dikirim): {len(bayangan)}")
        baris.append(f"• Seandainya dikirim, TP1 tercapai: {tp1(bayangan)} | tidak terisi: {tdk_b}")
    if skip:
        alasan = {}
        for x in skip:
            for a in (x.get("catatan") or "").split(";"):
                a = a.strip().split("(")[0].split("—")[0]
                a = re.sub(r"\d+% ATR", "X% ATR", a).strip(" :")
                if a:
                    alasan[a] = alasan.get(a, 0) + 1
        baris.append("\n<b>Alasan TIDAK ADA SETUP:</b>")
        baris += [f"• {k}: {v}x" for k, v in sorted(alasan.items(), key=lambda z: -z[1])]
    baris.append("\n<i>Penilaian konservatif dari candle M15: bila SL dan TP tersentuh di candle yang sama, dihitung SL.</i>")
    return "\n".join(baris)
