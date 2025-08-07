#!/usr/bin/env python3
"""
tools/inbox_to_stream.py
Post every JSON file found under wave_engine/inbox/** to
http://localhost:8080/netsuite/order  (FastAPI webhook),
then delete the file so it won't be re-sent.
"""
import json, requests
from pathlib import Path
from dotenv import load_dotenv
import os, sys

load_dotenv()
API = os.getenv("API_URL", "http://localhost:8080/netsuite/order")
INBOX = Path(__file__).resolve().parent.parent / "wave_engine" / "inbox"

sent = 0
for f in INBOX.rglob("*.json"):
    try:
        data = json.loads(f.read_text())
        r = requests.post(API, json=data, timeout=5)
        if r.ok:
            f.unlink()
            sent += 1
        else:
            print(f"⚠️  {f.name} {r.status_code}: {r.text}")
    except Exception as e:
        print(f"❌  {f.name}: {e}")
print(f"📦 pushed {sent} orders")
sys.exit(0)
