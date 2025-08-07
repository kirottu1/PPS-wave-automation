from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from redis import Redis
from dotenv import load_dotenv
import os, json

load_dotenv()                                      # reads api/.env
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
r = Redis.from_url(REDIS_URL, decode_responses=True)

STREAM = "orders"          # Redis Stream name
GROUP  = "wave-workers"    # consumer-group (created once at start-up)

app = FastAPI(title="Order Ingest API")

# ---------- pydantic validation schema ------------------------------ #
class OrderIn(BaseModel):
    id:        str
    customer:  str
    postcode:  str = Field(pattern=r"^[A-Za-z0-9 ]+$")
    weight:    float
    ship_date: str  # ISO "YYYY-MM-DD"
    priority:  str  # "high" | "normal" | "low"

# ---------- ensure stream & group exist ----------------------------- #
try:
    r.xgroup_create(STREAM, GROUP, id="$", mkstream=True)
except Exception:
    pass  # group already exists

# -------------------------------------------------------------------- #
@app.post("/netsuite/order", status_code=202)
def ingest(order: OrderIn):
    try:
        r.xadd(STREAM, {"json": order.json()})
        return {"status": "queued", "id": order.id}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
