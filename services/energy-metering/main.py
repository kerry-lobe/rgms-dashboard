"""
Energy Metering Service — FR-01
Generates simulated voltage, current, frequency, power data.
Stores time-series into InfluxDB. No IoT hardware required.
Port: 5001
"""
from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from typing import Optional
import os, math, random, jwt, asyncio
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS

# ── Config ────────────────────────────────────────────────────────────────────
INFLUX_URL    = os.getenv("INFLUX_URL",    "http://influxdb:8086")
INFLUX_TOKEN  = os.getenv("INFLUX_TOKEN",  "rgms-token")
INFLUX_ORG    = os.getenv("INFLUX_ORG",    "rgms")
INFLUX_BUCKET = os.getenv("INFLUX_BUCKET", "energy")
JWT_SECRET    = os.getenv("JWT_SECRET",    "rgms-jwt-secret-key")

# ── Nodes simulated in software — no physical hardware ────────────────────────
GRID_NODES = [
    {"id": "NODE-01", "location": "Village Health Clinic",   "capacity_kw": 5.0},
    {"id": "NODE-02", "location": "Primary School",          "capacity_kw": 3.0},
    {"id": "NODE-03", "location": "Water Pump Station",      "capacity_kw": 8.0},
    {"id": "NODE-04", "location": "Village Market",          "capacity_kw": 4.0},
    {"id": "NODE-05", "location": "Residential Block A",     "capacity_kw": 6.0},
    {"id": "NODE-06", "location": "Residential Block B",     "capacity_kw": 5.5},
    {"id": "NODE-07", "location": "Community Centre",        "capacity_kw": 3.5},
]

# ── InfluxDB client ───────────────────────────────────────────────────────────
influx_client: Optional[InfluxDBClient] = None
write_api = None

def get_influx():
    global influx_client, write_api
    try:
        influx_client = InfluxDBClient(url=INFLUX_URL, token=INFLUX_TOKEN, org=INFLUX_ORG)
        write_api = influx_client.write_api(write_options=SYNCHRONOUS)
    except Exception as e:
        print(f"InfluxDB connection warning: {e} — buffering locally")

# ── Simulation helpers ────────────────────────────────────────────────────────
def simulate_solar_irradiance():
    hour = datetime.now().hour + datetime.now().minute / 60
    if hour < 6 or hour > 18:
        return 0.0
    peak = math.sin(((hour - 6) / 12) * math.pi)
    cloud_factor = 0.55 + random.random() * 0.45
    return round(max(0, peak * 1000 * cloud_factor), 2)

def simulate_node(node: dict, irradiance: float):
    load_factor = 0.3 + random.random() * 0.6
    power_kw    = round(node["capacity_kw"] * load_factor + random.uniform(-0.2, 0.2), 3)
    voltage_v   = round(220 + random.uniform(-8, 8), 2)
    current_a   = round((power_kw * 1000) / voltage_v, 3) if voltage_v else 0
    frequency   = round(50.0 + random.uniform(-0.3, 0.3), 3)
    power_factor= round(0.85 + random.uniform(-0.05, 0.10), 3)
    return {
        "node_id":      node["id"],
        "location":     node["location"],
        "voltage_v":    voltage_v,
        "current_a":    current_a,
        "power_kw":     power_kw,
        "frequency_hz": frequency,
        "power_factor": power_factor,
        "irradiance":   irradiance,
        "timestamp":    datetime.now(timezone.utc).isoformat(),
    }

latest_readings: dict = {}

async def simulation_loop():
    while True:
        irradiance = simulate_solar_irradiance()
        for node in GRID_NODES:
            reading = simulate_node(node, irradiance)
            latest_readings[node["id"]] = reading
            if write_api:
                try:
                    point = (
                        Point("energy_metrics")
                        .tag("node_id",   node["id"])
                        .tag("location",  node["location"])
                        .field("voltage_v",    reading["voltage_v"])
                        .field("current_a",    reading["current_a"])
                        .field("power_kw",     reading["power_kw"])
                        .field("frequency_hz", reading["frequency_hz"])
                        .field("power_factor", reading["power_factor"])
                        .field("irradiance",   irradiance)
                        .time(datetime.now(timezone.utc), WritePrecision.NANOSECONDS)
                    )
                    write_api.write(bucket=INFLUX_BUCKET, org=INFLUX_ORG, record=point)
                except Exception as e:
                    print(f"InfluxDB write error: {e}")
        await asyncio.sleep(5)

@asynccontextmanager
async def lifespan(app: FastAPI):
    get_influx()
    task = asyncio.create_task(simulation_loop())
    yield
    task.cancel()

# ── App ───────────────────────────────────────────────────────────────────────
app = FastAPI(title="Energy Metering Service", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
security = HTTPBearer(auto_error=False)

def verify_token(credentials: HTTPAuthorizationCredentials = Depends(security)):
    if not credentials:
        raise HTTPException(status_code=401, detail="Token required")
    try:
        return jwt.decode(credentials.credentials, JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid token")

@app.get("/health")
def health():
    return {"status": "ok", "service": "energy-metering", "nodes": len(GRID_NODES)}

@app.get("/readings")
def get_all_readings(payload=Depends(verify_token)):
    return {"readings": list(latest_readings.values()), "count": len(latest_readings)}

@app.get("/readings/{node_id}")
def get_node_reading(node_id: str, payload=Depends(verify_token)):
    if node_id not in latest_readings:
        raise HTTPException(404, f"Node {node_id} not found")
    return latest_readings[node_id]

@app.get("/nodes")
def get_nodes(payload=Depends(verify_token)):
    return {"nodes": GRID_NODES}

@app.get("/summary")
def get_summary(payload=Depends(verify_token)):
    if not latest_readings:
        return {"total_power_kw": 0, "avg_voltage_v": 0, "avg_frequency_hz": 50.0}
    readings = list(latest_readings.values())
    return {
        "total_power_kw":    round(sum(r["power_kw"] for r in readings), 3),
        "avg_voltage_v":     round(sum(r["voltage_v"] for r in readings) / len(readings), 2),
        "avg_frequency_hz":  round(sum(r["frequency_hz"] for r in readings) / len(readings), 3),
        "avg_power_factor":  round(sum(r["power_factor"] for r in readings) / len(readings), 3),
        "node_count":        len(readings),
        "irradiance_wm2":    readings[0]["irradiance"] if readings else 0,
        "timestamp":         datetime.now(timezone.utc).isoformat(),
    }

app = FastAPI(title="Energy Metering Service", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", 5001)), reload=False)
