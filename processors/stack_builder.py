#!/usr/bin/env python3
"""
processors/stack_builder.py
---------------------------
* Reads pps_front.csv / pps_back.csv / pps_carrier.csv in the same folder.
* Calls GPT to classify Memo → high/normal/low.
* Emits ONE JSON per order into   wave_engine/inbox/<zone>/.
* Moves the processed CSV to     processors/archive/.
"""

import csv, json, os, re, shutil
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv
from openai import OpenAI

# ---------- FOLDER MAP (all relative to this file) ------------------- #
BASE_DIR     = Path(__file__).resolve().parent           # …/processors
INBOX_ROOT   = BASE_DIR.parent / "wave_engine" / "inbox"
ARCHIVE_DIR  = BASE_DIR / "archive"

FILES = {                          # zone CSVs to read
    "front":   BASE_DIR / "pps_front.csv",
    "back":    BASE_DIR / "pps_back.csv",
    "carrier": BASE_DIR / "pps_carrier.csv",
}

INBOX_ROOT.mkdir(parents=True, exist_ok=True)
ARCHIVE_DIR.mkdir(exist_ok=True)

# ---------- OpenAI init ---------------------------------------------- #
load_dotenv()
client = OpenAI()                       # reads OPENAI_API_KEY
MODEL  = "gpt-4.1-nano"

# ---------- GPT helper ------------------------------------------------ #
def parse_memo_priority(memo: str) -> str:
    prompt = (
        "You are a logistics assistant. "
        'Return only "high", "normal", or "low" as delivery priority '
        f'for this memo:\n""" {memo} """'
    )
    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=1,
            temperature=0.2,
        )
        out = resp.choices[0].message.content.strip().lower()
        return out if out in {"high", "normal", "low"} else "normal"
    except Exception as e:
        print(f"GPT error → default normal ({e})")
        return "normal"

# ---------- per-zone processor --------------------------------------- #
def process_zone(zone: str, csv_path: Path):
    if not csv_path.exists():
        return                                      # nothing to do
    inbox_zone = INBOX_ROOT / zone
    inbox_zone.mkdir(parents=True, exist_ok=True)

    with csv_path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                ship_dt = datetime.strptime(row["Ship Date"], "%d/%m/%Y").date()
            except Exception:
                continue                            # skip bad row

            order_json = {
                "id":        row["Order"].strip(),
                "customer":  row["Customer"].strip(),
                "postcode":  row["Post code"].strip().replace(" ", ""),
                "weight":    float(row.get("Weight", 0) or 0),
                "ship_date": ship_dt.isoformat(),
                "priority":  parse_memo_priority(row.get("Memo", "")),
            }

            out_file = inbox_zone / f"{order_json['id']}.json"
            if out_file.exists():
                print(f"⚠️  {out_file.relative_to(INBOX_ROOT)} exists – skip")
                continue

            out_file.write_text(json.dumps(order_json))
            print(f"📥  queued {out_file.relative_to(INBOX_ROOT)}")

    shutil.move(csv_path, ARCHIVE_DIR / csv_path.name)
    print(f"📦  archived {csv_path.name}")

# ---------- main ------------------------------------------------------ #
if __name__ == "__main__":
    for zone, path in FILES.items():
        process_zone(zone, path)
