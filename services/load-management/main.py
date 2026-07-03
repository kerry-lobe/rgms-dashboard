"""
Load Management Service — FR-03
Monitors battery SoC, executes demand-response load shedding.
No physical meter control — pure software simulation.
Port: 5002
"""
from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from typing import Optional
import os, jwt, httpx, asyncio
from datetime import datetime, timezone
from contextlib import asynccontextmanager

METERING_URL = os.getenv("METERING_URL", "http://energy-metering:5001")
JWT_SECRET   = os.getenv("JWT_SECRET",   "rgms-jwt-secret-key")

# ── Software-defined zones with priority tiers ────────────────────────────────
zones = {
    "zone-A": {"name": "Village Health Clinic",   "node_id": "NODE-01", "load_kw": 1.2, "priority": 1, "active": True, "type": "critical"},
    "zone-B": {"name": "Primary School",          "node_id": "NODE-02", "load_kw": 0.8, "priority": 1, "active": True, "type": "critical"},
    "zone-C": {"name": "Water Pump Station",      "node_id": "NODE-03", "load_kw": 3.5, "priority": 2, "active": True, "type": "essential"},
    "zone-D": {"name": "Village Market",          "node_id": "NODE-04", "load_kw": 2.1, "priority": 2, "active": True, "type": "essential"},
    "zone-E": {"name": "Residential Block A",     "node_id": "NODE-05", "load_kw": 2.8, "priority": 3, "active": True, "type": "residential"},
    "zone-F": {"name": "Residential Block B",     "node_id": "NODE-06", "load_kw": 2.4, "priority": 3, "active": True, "type": "residential"},
    "zone-G": {"name": "Community Centre",        "node_id": "NODE-07", "load_kw": 1.5, "priority": 4, "active": True, "type": "non-essential"},
}

# Simulated battery state (no physical hardware)
battery = {
    "capacity_kwh": 40.0,
    "charge_kwh":   28.0,
    "charge_pct":   70.0,
    "voltage_v":    48.0,
    "status":       "nominal",
}

balance_history = []

class ZoneUpdate(BaseModel):
    active: bool
    load_kw: Optional[float] = None

def now_iso():
    return datetime.now(timezone.utc).isoformat()

async def update_battery_sim():
    """Simulates battery charge/discharge every 10 seconds."""
    while True:
        total_generation = 5.0 + (battery["charge_pct"] / 100) * 3.0  # rough sim
        active_load = sum(z["load_kw"] for z in zones.values() if z["active"])
        net_kw = total_generation - active_load
        delta_kwh = net_kw * (10 / 3600)
        battery["charge_kwh"] = max(0, min(battery["capacity_kwh"], battery["charge_kwh"] + delta_kwh))
        battery["charge_pct"] = round((battery["charge_kwh"] / battery["capacity_kwh"]) * 100, 1)
        battery["status"] = (
            "critical" if battery["charge_pct"] < 15 else
            "low"      if battery["charge_pct"] < 30 else
            "nominal"
        )
        await asyncio.sleep(10)

@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(update_battery_sim())
    yield
    task.cancel()

app = FastAPI(title="Load Management Service", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
security = HTTPBearer(auto_error=False)

def verify_token(credentials: HTTPAuthorizationCredentials = Depends(security)):
    if not credentials:
        raise HTTPException(401, "Token required")
    try:
        return jwt.decode(credentials.credentials, JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid token")

@app.get("/health")
def health():
    return {"status": "ok", "service": "load-management"}

@app.get("/zones")
def get_zones(payload=Depends(verify_token)):
    return zones

@app.get("/battery")
def get_battery(payload=Depends(verify_token)):
    return battery

@app.get("/summary")
def get_summary(payload=Depends(verify_token)):
    active_load = sum(z["load_kw"] for z in zones.values() if z["active"])
    total_load  = sum(z["load_kw"] for z in zones.values())
    return {
        "active_load_kw": round(active_load, 2),
        "total_load_kw":  round(total_load, 2),
        "active_zones":   [k for k, v in zones.items() if v["active"]],
        "shed_zones":     [k for k, v in zones.items() if not v["active"]],
        "load_shedding":  any(not v["active"] for v in zones.values()),
        "battery":        battery,
        "timestamp":      now_iso(),
    }

@app.put("/zones/{zone_id}")
def update_zone(zone_id: str, update: ZoneUpdate, payload=Depends(verify_token)):
    if zone_id not in zones:
        raise HTTPException(404, "Zone not found")
    if zones[zone_id]["type"] == "critical" and not update.active:
        raise HTTPException(400, "Cannot shed critical zones")
    zones[zone_id]["active"] = update.active
    if update.load_kw:
        zones[zone_id]["load_kw"] = update.load_kw
    return {"updated": zone_id, "zone": zones[zone_id]}

@app.post("/auto-balance")
async def auto_balance(payload=Depends(verify_token)):
    """
    Demand-response algorithm. Sheds non-critical zones when battery is low.
    Pure software — no physical meter disconnect.
    """
    available_kw = (battery["charge_pct"] / 100) * 8.0
    if battery["charge_pct"] > 50:
        for z in zones.values():
            z["active"] = True
        shed = []
    else:
        shed = []
        sorted_zones = sorted(zones.items(), key=lambda x: (-x[1]["priority"], x[0]))
        remaining = available_kw
        for zone_id, zone in sorted_zones:
            if zone["type"] == "critical":
                zone["active"] = True
                remaining -= zone["load_kw"]
            elif remaining >= zone["load_kw"]:
                zone["active"] = True
                remaining -= zone["load_kw"]
            else:
                zone["active"] = False
                shed.append(zone_id)

    result = {
        "battery_pct":   battery["charge_pct"],
        "available_kw":  round(available_kw, 2),
        "shed_zones":    shed,
        "active_zones":  [k for k, v in zones.items() if v["active"]],
        "timestamp":     now_iso(),
    }
    balance_history.append(result)
    if len(balance_history) > 100:
        balance_history.pop(0)
    return result

@app.get("/history")
def get_history(payload=Depends(verify_token)):
    return balance_history[-50:]

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", 5002)), reload=False)
