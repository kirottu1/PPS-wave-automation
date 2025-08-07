#!/usr/bin/env python3
"""
wave_consumer.py
================
Reads order events from Redis Stream "orders" (consumer-group "wave-workers"),
turns each JSON payload into a wave_core.Order, and feeds it to WaveManager.

• Replays the backlog on first start  (ID "0") so no order is lost.
• Uses XREADGROUP ">" afterwards for live events.
• Seals waves by weight (≥950 kg) OR age (oldest order ≥ CUT_MIN minutes).
• Persists:
    - state/open_waves.json  (rewritten snapshot)
    - state/waves_done.jsonl (append-only ledger)
"""

import json, os, signal, time, re
from datetime import datetime, timedelta
from pathlib import Path

from redis import Redis
from wave_core import WaveManager, Order, geocode, derive_customer_id
from wave_daemon import concise_comment          # reuse helper

# ───────── CONFIG ──────────────────────────────────────────────────── #
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

STREAM    = "orders"
GROUP     = "wave-workers"
WORKER_ID = f"worker-{os.getpid()}"

SEAL_KG   = 950
CUT_MIN   = 3          # 1 while testing, 30 in prod
POLL_MS   = 5000

# ───────── PATHS (anchored to wave_engine folder) ──────────────────── #
BASE_DIR  = Path(__file__).resolve().parent
STATE_DIR = BASE_DIR / "state"
STATE_DIR.mkdir(parents=True, exist_ok=True)

OPEN_FILE = STATE_DIR / "open_waves.json"
DONE_FILE = STATE_DIR / "waves_done.jsonl"

# ───────── Redis init & stream/group ensure ────────────────────────── #
r = Redis.from_url(REDIS_URL, decode_responses=True)
try:
    r.xgroup_create(STREAM, GROUP, id="0", mkstream=True)
except Exception:
    pass   # already exists

# ───────── WaveManager bootstrap ───────────────────────────────────── #
wm = WaveManager()

if OPEN_FILE.exists() and OPEN_FILE.stat().st_size:
    try:
        for d in json.loads(OPEN_FILE.read_text()):
            wm.open.setdefault(
                datetime.fromisoformat(d["date"]).date(), []
            ).append(WaveManager.dict_to_wave(d))
    except json.JSONDecodeError:
        print("⚠️  open_waves.json corrupt/empty – starting fresh")
        OPEN_FILE.unlink(missing_ok=True)

# ───────── helper: JSON → Order  ───────────────────────────────────── #
PC_RE = re.compile(r"\s+")

def build_order(obj) -> Order:
    """Normalise postcode, geocode, and build wave_core.Order."""
    pc = PC_RE.sub("", obj["postcode"].upper())
    if len(pc) > 3:
        pc = pc[:-3] + " " + pc[-3:]        # LS252DS → LS25 2DS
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

def save_snapshot():
    snap = []
    for waves in wm.open.values():
        for w in waves:
            d = WaveManager.wave_to_dict(w)
            d["date"]    = w.ship_date.isoformat()
            d["comment"] = concise_comment(w.reasons)
            snap.append(d)
    OPEN_FILE.write_text(json.dumps(snap, indent=2))

# ───────── graceful shutdown ───────────────────────────────────────── #
running = True
def _sig(*_):
    global running
    running = False
signal.signal(signal.SIGINT,  _sig)
signal.signal(signal.SIGTERM, _sig)

print("🚚  Redis consumer started – replaying backlog")
# ───────── one-time backlog read  (ID '0') ─────────────────────────── #
backlog = r.xreadgroup(GROUP, WORKER_ID, {STREAM: "0"}, count=1000)
for _, msgs in backlog:
    for msg_id, data in msgs:
        obj = json.loads(data["json"])
        wid = wm.assign(build_order(obj))
        r.xack(STREAM, GROUP, msg_id)
save_snapshot()

print("📡  now tailing live stream (>).  Ctrl-C to stop.")
# ───────── live loop ───────────────────────────────────────────────── #
while running:
    resp = r.xreadgroup(GROUP, WORKER_ID, {STREAM: ">"}, count=50, block=POLL_MS)
    if resp:
        for _, msgs in resp:
            for msg_id, data in msgs:
                obj = json.loads(data["json"])
                wid = wm.assign(build_order(obj))
                print(f"➕ {obj['id']} → {wid}")
                r.xack(STREAM, GROUP, msg_id)

    # seal check
    now = datetime.utcnow()
    for day, waves in list(wm.open.items()):
        for w in list(waves):
            if getattr(w, "first_ts", None) is None:
                w.first_ts = now
            oldest = w.first_ts
            if w.kg >= SEAL_KG or (now - oldest) > timedelta(minutes=CUT_MIN):
                waves.remove(w)
                rec = WaveManager.wave_to_dict(w)
                rec["date"]    = w.ship_date.isoformat()
                rec["comment"] = concise_comment(w.reasons)
                DONE_FILE.open("a").write(json.dumps(rec) + "\n")
                print(f"✅ sealed {w.id} ({w.kg:.1f} kg)")

    save_snapshot()
    time.sleep(0.1)

print("🛑  consumer stopped – snapshot saved")
