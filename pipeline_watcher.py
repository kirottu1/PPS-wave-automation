#!/usr/bin/env python3
"""
run_pipeline_watcher.py
=======================
• Watches raw_data/csv_drop/ for new or modified *.csv files.
• After a short debounce it runs, in order:
      1) processors/preprocessing.py
      2) processors/stack_builder.py
      3) tools/inbox_to_stream.py    <-- NEW: ships JSONs -> FastAPI/Redis
• Loops until Ctrl-C.
"""

import subprocess, sys, time
from pathlib import Path
from watchfiles import watch

# ---------- CONFIG ---------------------------------------------------- #
BASE_DIR      = Path(__file__).resolve().parent
CSV_DROP_DIR  = BASE_DIR / "raw_data" / "csv_drop"
DEBOUNCE_SEC  = 5    # wait this long after last file change

PREPROCESS_CMD  = [sys.executable, "processors/preprocessing.py"]
STACKBUILD_CMD  = [sys.executable, "processors/stack_builder.py"]
TOOLS_PUSH_CMD  = [sys.executable, "tools/inbox_to_stream.py"]   # NEW

# ---------------------------------------------------------------------- #
def run(cmd):
    print(f"▶️  {' '.join(cmd)}")
    subprocess.run(cmd, cwd=BASE_DIR, check=True)

def main():
    print(f"👀  Watching {CSV_DROP_DIR.relative_to(BASE_DIR)} for *.csv …")
    last_ts = None

    for _ in watch(CSV_DROP_DIR, watch_filter=lambda change, path: path.endswith(".csv")):
        last_ts = time.time()

        # debounce loop
        while True:
            time.sleep(1)
            if time.time() - last_ts >= DEBOUNCE_SEC:
                try:
                    run(PREPROCESS_CMD)
                    run(STACKBUILD_CMD)
                    run(TOOLS_PUSH_CMD)          # <-- ship JSONs → stream
                except subprocess.CalledProcessError as e:
                    print(f"❌  pipeline error (exit {e.returncode})")
                break   # exit debounce; wait for next file event

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n🛑  watcher stopped")
