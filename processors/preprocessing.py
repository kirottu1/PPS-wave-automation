#!/usr/bin/env python3
"""
processors/preprocessing.py
===========================

• Scans raw_data/csv_drop/ for *.csv files.
• Routes every row to pps_front.csv / pps_back.csv / pps_carrier.csv
  based on postcode prefix.
• Any row that doesn’t match a prefix goes to check_required.csv
  (for manual review).
• After processing, moves the source CSV into processors/archive/.

Run:  python processors/preprocessing.py
"""

import csv, re, shutil
from pathlib import Path

# ---------- folder locations (relative to this script) --------------- #
BASE_DIR   = Path(__file__).resolve().parent          # …/ processors
RAW_DROP   = BASE_DIR.parent / "raw_data" / "csv_drop"
ARCHIVE    = BASE_DIR / "archive"

RAW_DROP.mkdir(parents=True, exist_ok=True)
ARCHIVE.mkdir(exist_ok=True)

# ---------- postcode prefix rules ------------------------------------ #
FRONT = {"YO", "HU", "DL", "NE", "TS", "DN"}
CARRIER = {"AB", "BS", "IP", "NG", "RH"}
BACK = {"HG", "LS", "S", "WF"}

OUTPUT_FILES = {
    "front":   BASE_DIR / "pps_front.csv",
    "back":    BASE_DIR / "pps_back.csv",
    "carrier": BASE_DIR / "pps_carrier.csv",
    "check":   BASE_DIR / "check_required.csv",
}

# ---------- ensure outputs start fresh each run ---------------------- #
for path in OUTPUT_FILES.values():
    if path.exists():
        path.unlink()

writers = {}
for key, path in OUTPUT_FILES.items():
    f = path.open("w", newline="", encoding="utf-8")
    writers[key] = csv.DictWriter(f, fieldnames=None)   # header later
    writers[key]._file = f                              # stash for close

# ---------- helper ---------------------------------------------------- #
def get_prefix(pc: str) -> str | None:
    pc = pc.replace(" ", "").upper()
    m = re.match(r"([A-Z]+)", pc)
    return m.group(1) if m else None

# ---------- main loop ------------------------------------------------- #
for csv_file in RAW_DROP.glob("*.csv"):
    print(f"▶️  processing {csv_file.name}")
    with csv_file.open(newline="", encoding="cp1252") as infile:
        reader = csv.DictReader(infile)
        # initialise headers once
        for w in writers.values():
            if w.fieldnames is None:
                w.fieldnames = reader.fieldnames
                w.writeheader()
        for row in reader:
            prefix = get_prefix(row.get("Post code", ""))
            if prefix in FRONT:
                writers["front"].writerow(row)
            elif prefix in BACK:
                writers["back"].writerow(row)
            elif prefix in CARRIER:
                writers["carrier"].writerow(row)
            else:
                writers["check"].writerow(row)
    shutil.move(csv_file, ARCHIVE / csv_file.name)
    print(f"   ✔ moved to archive/{csv_file.name}")

# ---------- tidy up --------------------------------------------------- #
for w in writers.values():
    w._file.close()

print("✅ preprocessing complete – zone CSVs ready for stack_builder.")
