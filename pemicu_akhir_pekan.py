"""
pemicu_akhir_pekan.py - memicu trading plan di akhir pekan (khusus pair kripto), dijalankan oleh Pantau Momen.

Kenapa: Apps Script "Pantau XAUUSD" hanya memicu trading plan Senin-Jumat, dan cron GitHub untuk akhir pekan
telat 3-5 jam (19 Des 2026). Pantau Momen sudah dipicu Apps Script tiap 5 menit dan tepat waktu, jadi langkah ini
ikut jalan di setiap run Pantau Momen:
  - hanya Sabtu & Minggu (WITA), hanya kalau pair aktif kripto dan tidak /exit
  - hanya dalam JENDELA_MENIT sesudah salah satu jam SLOT_WITA
  - tidak memicu dua kali untuk slot yang sama (cek run trading_plan.yml sejak jam slot)
Pemicu: workflow_dispatch trading_plan.yml dengan input akhir_pekan=true (pakai GITHUB_TOKEN, butuh actions: write).
Tidak pernah membuat Pantau Momen gagal: semua error hanya dicetak.
"""
import os
from datetime import datetime, timedelta, timezone

import requests

import kontrol_pair as KP

REPO = "aangsb-blip/pantau-pending-order"
WORKFLOW = "trading_plan.yml"
# Jam sama dengan trading plan hari kerja (WITA)
SLOT_WITA = ["08:07", "08:52", "09:52", "13:22", "14:52", "16:22", "20:52", "21:52", "23:22"]
JENDELA_MENIT = 12        # Pantau Momen jalan tiap ~5 menit; 12 menit = aman kalau satu run terlewat


def slot_aktif(wita):
    for s in SLOT_WITA:
        jam, menit = map(int, s.split(":"))
        t = wita.replace(hour=jam, minute=menit, second=0, microsecond=0)
        if t <= wita < t + timedelta(minutes=JENDELA_MENIT):
            return t
    return None


def main(sekarang=None):
    wita = (sekarang or datetime.now(timezone.utc)) + timedelta(hours=8)
    if wita.weekday() < 5:
        print("Pemicu akhir pekan: hari kerja, dilewati (trading plan dipicu Apps Script).")
        return "hari_kerja"
    slot = slot_aktif(wita)
    if slot is None:
        print(f"Pemicu akhir pekan: {wita:%a %H:%M} WITA bukan jam trading plan.")
        return "bukan_slot"
    pair = KP.baca()
    if pair.exit or not pair.kripto:
        print(f"Pemicu akhir pekan: pair aktif {pair.kode} ({pair.mode}) bukan kripto aktif, tidak dipicu.")
        return "bukan_kripto"
    tok = os.environ.get("GITHUB_TOKEN", "").strip()
    if not tok:
        print("Pemicu akhir pekan: GITHUB_TOKEN kosong.")
        return "tanpa_token"
    h = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json",
         "X-GitHub-Api-Version": "2022-11-28"}
    url = f"https://api.github.com/repos/{REPO}/actions/workflows/{WORKFLOW}"
    slot_utc = (slot - timedelta(hours=8)).strftime("%Y-%m-%dT%H:%M:%SZ")
    r = requests.get(f"{url}/runs", headers=h, timeout=20,
                     params={"event": "workflow_dispatch", "created": f">={slot_utc}", "per_page": 5})
    if r.status_code == 200 and r.json().get("total_count", 0) > 0:
        print(f"Pemicu akhir pekan: slot {slot:%H:%M} WITA sudah dipicu.")
        return "sudah"
    r = requests.post(f"{url}/dispatches", headers=h, timeout=20,
                      json={"ref": "main", "inputs": {"akhir_pekan": "true"}})
    print(f"Pemicu akhir pekan: slot {slot:%H:%M} WITA {pair.kode} -> HTTP {r.status_code}")
    return "dipicu" if r.status_code == 204 else f"gagal_{r.status_code}"


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                       # jangan sampai Pantau Momen ikut gagal
        print("Pemicu akhir pekan gagal:", type(e).__name__, str(e)[:200])
