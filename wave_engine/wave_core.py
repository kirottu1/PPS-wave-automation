#!/usr/bin/env python3
"""
wave_core.py  – priority-aware version
--------------------------------------
Core logic for wave assignment (no file I/O).  Compatible with
wave_daemon.py and the existing preprocessing pipeline.

Fields expected in every incoming order object:
    id, customer, postcode, weight, ship_date, priority   (# priority = high|normal|low)
"""

import os, re, hashlib, uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from math import radians, sin, cos, sqrt, atan2
from typing import Dict, List, Tuple, Optional

import pgeocode
import pandas as pd

# ---------------- CONFIG ------------------------------------------------ #

MAX_KG   = 1000
DIST_KM  = 40
_pg      = pgeocode.Nominatim("gb")      # offline UK postcode DB

PRIORITY_RANK = {"high": 0, "normal": 1, "low": 2}

# ---------------- Geo helpers ------------------------------------------ #

def geocode(pc: str) -> Tuple[float, float]:
    row = _pg.query_postal_code(pc)
    if pd.isna(row.latitude):
        raise ValueError(f"Unknown postcode {pc!r}")
    return float(row.latitude), float(row.longitude)

def haversine(lat1, lon1, lat2, lon2) -> float:
    R = 6371.0
    φ1, λ1, φ2, λ2 = map(radians, (lat1, lon1, lat2, lon2))
    dφ, dλ = φ2-φ1, λ2-λ1
    a = sin(dφ/2)**2 + cos(φ1)*cos(φ2)*sin(dλ/2)**2
    return R * 2 * atan2(sqrt(a), sqrt(1-a))

# ---------------- Customer helper -------------------------------------- #

CUS_RE = re.compile(r"CUS\d+(?::\d+)?")

def derive_customer_id(customer: str, postcode: str) -> str:
    if (m := CUS_RE.search(customer)):
        return m.group()
    key = re.sub(r"[^a-z0-9]", "", (customer + postcode).lower())
    return hashlib.md5(key.encode()).hexdigest()

# ---------------- Data models ------------------------------------------ #

@dataclass
class Order:
    order_id: str
    customer_id: str
    postcode: str
    lat: float
    lon: float
    weight: float
    priority: str
    ship_date: date
    received_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def rank(self) -> int:
        return PRIORITY_RANK.get(self.priority, 1)

@dataclass
class Wave:
    id: str
    ship_date: date
    orders: List[str] = field(default_factory=list)
    customer_ids: set = field(default_factory=set)
    kg: float = 0.0
    centroid: Tuple[float, float] = None
    first_postcode: str = None
    top_priority: int = 2                     # 0=high … 2=low  (lowest = most urgent)
    reasons: set = field(default_factory=set)
    first_ts: datetime = None 
    # ---------- business rules ---------- #
    def can_accept(self, order: Order, near: bool) -> bool:
        return (
            self.ship_date == order.ship_date
            and self.kg + order.weight <= MAX_KG
            and (near or order.customer_id in self.customer_ids)
            and order.rank <= self.top_priority          # priority compatibility
        )

    def add(self, order: Order):
        self.orders.append(order.order_id)
        self.customer_ids.add(order.customer_id)
        self.kg += order.weight
        self.top_priority = min(self.top_priority, order.rank)
        if self.centroid is None:
            self.centroid = (order.lat, order.lon)
            self.first_postcode = order.postcode
        else:
            n = len(self.customer_ids)
            self.centroid = (
                (self.centroid[0]*(n-1)+order.lat)/n,
                (self.centroid[1]*(n-1)+order.lon)/n,
            )
        if self.first_ts is None:
            self.first_ts = order.received_at

# ---------------- WaveManager ------------------------------------------ #

class WaveManager:
    def __init__(self):
        self.open: Dict[date, List[Wave]] = {}

    # --- internal helpers for (de)serialising waves -------------------- #
    @staticmethod
    def wave_to_dict(w: Wave) -> Dict:
        return {
            "id":         w.id,
            "date":       w.ship_date.isoformat(),
            "orders":     w.orders,
            "customers":  list(w.customer_ids),
            "kg":         w.kg,
            "centroid":   w.centroid,
            "first_pc":   w.first_postcode,
            "top_pr":     w.top_priority,
            "reasons":    list(w.reasons),
        }

    @staticmethod
    def dict_to_wave(d: Dict) -> Wave:
        return Wave(
            id=d["id"],
            ship_date=datetime.fromisoformat(d["date"]).date(),
            orders=d["orders"],
            customer_ids=set(d["customers"]),
            kg=d["kg"],
            centroid=tuple(d["centroid"]) if d["centroid"] else None,
            first_postcode=d["first_pc"],
            top_priority=d.get("top_pr", 2),
            reasons=set(d.get("reasons", [])),
        )

    # ---------------- scoring & assignment ----------------------------- #
    def _score(self, w: Wave, o: Order, d_km: float) -> int:
        s = 0
        if o.customer_id in w.customer_ids:
            s += 15_000                       # strongest factor
        elif o.rank < w.top_priority:         # will raise wave priority
            s += 12_000
        elif o.rank == w.top_priority:
            s += 10_000
        # fit-by-weight
        s += int((MAX_KG - (w.kg + o.weight))*2)
        # distance penalty
        s -= int(d_km * 10)
        return s

    def assign(self, o: Order) -> str:
        waves_today = self.open.setdefault(o.ship_date, [])
        best, best_sc, best_near = None, -10**9, False

        for w in waves_today:
            d = haversine(o.lat, o.lon, *(w.centroid or (o.lat, o.lon)))
            near = d <= DIST_KM
            # optional GPT fallback – omitted for brevity; call it here if desired
            if not w.can_accept(o, near):
                continue
            sc = self._score(w, o, d)
            if sc > best_sc:
                best, best_sc, best_near = w, sc, near

        if best:                               # existing wave found
            # reason tokens (ordered later)
            if o.customer_id in best.customer_ids:
                best.reasons.add("Same customer")
            elif o.rank < best.top_priority:
                best.reasons.add("High priority")
            elif best_near:
                best.reasons.add("Close postcode")
            else:
                best.reasons.add("Weight fill")
            best.add(o)
            return best.id

        # start a new wave
        wid = f"W-{uuid.uuid4().hex[:8]}"
        nw = Wave(id=wid, ship_date=o.ship_date)
        nw.add(o)
        nw.reasons.add("New wave")
        waves_today.append(nw)
        return wid
