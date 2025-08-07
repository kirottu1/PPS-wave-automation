#!/usr/bin/env python3
"""
wave_daemon.py  –  file-watcher front-end for wave_core.py
==========================================================

• Recursively watches wave_engine/inbox/ for *.json files (1 file = 1 order).
• Assigns each order to a wave via wave_core.WaveManager.
• Saves live snapshot  → state/open_waves.json
  Appends sealed waves → state/waves_done.jsonl
"""

import json, time, signal, re
from datetime import datetime, timedelta
from pathlib import Path

from wave_core import WaveManager, Order, geocode, derive_customer_id, PRIORITY_RANK

# ----------- PATHS (anchored to this file) ---------------------------- #
BASE_DIR   = Path(__file__).resolve().parent          # …/wave_engine
INBOX_DIR  = BASE_DIR / "inbox"
PROC_DIR   = BASE_DIR / "processed"
STATE_DIR  = BASE_DIR / "state"

OPEN_FILE  = STATE_DIR / "open_waves.json"
DONE_FILE  = STATE_DIR / "waves_done.jsonl"

# ----------- SETTINGS -------------------------------------------------- #
POLL_SEC   = 2       # scan interval
SEAL_KG    = 950     # weight-based seal
CUT_MIN    = 5       # age-based seal (minutes) – set >30 in prod
# ---------------------------------------------------------------------- #

for d in (INBOX_DIR, PROC_DIR, STATE_DIR):
    d.mkdir(parents=True, exist_ok=True)

# -------------- helper: terse reason text ----------------------------- #
def concise_comment(reasons: set) -> str:
    order = ["Same customer", "High priority", "Close postcode",
             "Weight fill", "New wave"]
    return ", ".join(r for r in order if r in reasons)[:80]

# -------------- build Order object from JSON -------------------------- #
PC_RE = re.compile(r"\s+")

def build_order(obj) -> Order:
    pc = PC_RE.sub("", obj["postcode"].upper())
    if len(pc) > 3:
        pc = pc[:-3] + " " + pc[-3:]         # LS252DS → LS25 2DS
    lat, lon = geocode(pc)
    return Order(
        order_id=obj["id"],
        customer_id=derive_customer_id(obj["customer"], pc),
        postcode=pc,
        lat=lat,
        lon=lon,
        weight=obj["weight"],
        priority=obj["priority"],
        ship_date=datetime.fromisoformat(obj["ship_date"]).date(),
    )

# -------------- main loop --------------------------------------------- #
def main():
    wm = WaveManager()

    if OPEN_FILE.exists() and OPEN_FILE.stat().st_size:
        try:
            for d in json.loads(OPEN_FILE.read_text()):
                wm.open.setdefault(
                    datetime.fromisoformat(d["date"]).date(), []
                ).append(WaveManager.dict_to_wave(d))
        except json.JSONDecodeError:
            print("⚠️  open_waves.json was corrupt/empty – starting fresh")
            OPEN_FILE.unlink()

    running = True
    def _sig(*_):
        nonlocal running
        running = False
    signal.signal(signal.SIGINT,  _sig)
    signal.signal(signal.SIGTERM, _sig)

    print(f"📡  Wave daemon listening in {INBOX_DIR.relative_to(BASE_DIR)}")
    while running:
        # -- 1. ingest new orders ------------------------------------ #
        for f in INBOX_DIR.rglob("*.json"):
            obj = json.loads(f.read_text())
            o   = build_order(obj)
            wid = wm.assign(o)
            print(f"➕ {o.order_id} → {wid}")
            (PROC_DIR / f.name).write_text(json.dumps(obj))
            f.unlink()

        # -- 2. seal by weight or age ------------------------------- #
        now = datetime.utcnow()
        for day, waves in list(wm.open.items()):
            for w in list(waves):
                oldest = getattr(w, "first_ts", None) or now# first_ts field
                if w.kg >= SEAL_KG or (now - oldest) > timedelta(minutes=CUT_MIN):
                    waves.remove(w)
                    rec = WaveManager.wave_to_dict(w)
                    rec["date"]    = w.ship_date.isoformat()
                    rec["comment"] = concise_comment(w.reasons)
                    DONE_FILE.open("a").write(json.dumps(rec) + "\n")
                    print(f"✅ sealed {w.id} ({w.kg:.1f} kg)")

        # -- 3. write live snapshot --------------------------------- #
        snapshot = []
        for lst in wm.open.values():
            for w in lst:
                d = WaveManager.wave_to_dict(w)
                d["date"]    = w.ship_date.isoformat()
                d["comment"] = concise_comment(w.reasons)
                snapshot.append(d)
        OPEN_FILE.write_text(json.dumps(snapshot, indent=2))

        time.sleep(POLL_SEC)

    print("🛑  shutdown – final snapshot written")

if __name__ == "__main__":
    main()
