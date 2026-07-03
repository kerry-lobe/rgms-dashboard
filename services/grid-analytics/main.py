"""
Grid Analytics Service — FR-08 (reporting side)
Aggregates production/consumption metrics, feeds Grafana dashboards.
Port: 5007
"""
from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import os, jwt, httpx, asyncio
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from influxdb_client import InfluxDBClient
from influxdb_client.client.query_api import QueryApi

JWT_SECRET    = os.getenv("JWT_SECRET",    "rgms-jwt-secret-key")
INTERNAL_TOKEN= os.getenv("INTERNAL_TOKEN","internal-service-token")
INFLUX_URL    = os.getenv("INFLUX_URL",    "http://influxdb:8086")
INFLUX_TOKEN  = os.getenv("INFLUX_TOKEN",  "rgms-token")
INFLUX_ORG    = os.getenv("INFLUX_ORG",    "rgms")
INFLUX_BUCKET = os.getenv("INFLUX_BUCKET", "energy")
METERING_URL  = os.getenv("METERING_URL",  "http://energy-metering:5001")
LOAD_URL      = os.getenv("LOAD_URL",      "http://load-management:5002")
FAULT_URL     = os.getenv("FAULT_URL",     "http://fault-detection:5003")

query_api: QueryApi = None
analytics_cache: dict = {}

def init_influx():
    global query_api
    try:
        client = InfluxDBClient(url=INFLUX_URL, token=INFLUX_TOKEN, org=INFLUX_ORG)
        query_api = client.query_api()
        print("InfluxDB query API ready.")
    except Exception as e:
        print(f"InfluxDB query init warning: {e}")

async def refresh_cache():
    """Refreshes aggregated analytics every 30 seconds."""
    while True:
        try:
            async with httpx.AsyncClient() as c:
                metering = await c.get(f"{METERING_URL}/summary",
                    headers={"Authorization": f"Bearer {INTERNAL_TOKEN}"}, timeout=5)
                load = await c.get(f"{LOAD_URL}/summary",
                    headers={"Authorization": f"Bearer {INTERNAL_TOKEN}"}, timeout=5)
                faults = await c.get(f"{FAULT_URL}/faults/active",
                    headers={"Authorization": f"Bearer {INTERNAL_TOKEN}"}, timeout=5)
            analytics_cache["last_updated"] = datetime.now(timezone.utc).isoformat()
            analytics_cache["metering"]     = metering.json() if metering.status_code == 200 else {}
            analytics_cache["load"]         = load.json()    if load.status_code == 200    else {}
            analytics_cache["active_faults"]= faults.json() if faults.status_code == 200  else []
            # compute grid efficiency
            total_gen  = analytics_cache["metering"].get("total_power_kw", 0)
            active_load= analytics_cache["load"].get("active_load_kw", 0)
            analytics_cache["grid_efficiency_pct"] = round(
                (active_load / total_gen * 100) if total_gen > 0 else 0, 1
            )
        except Exception as e:
            print(f"[Analytics] Cache refresh error: {e}")
        await asyncio.sleep(30)

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_influx()
    task = asyncio.create_task(refresh_cache())
    yield
    task.cancel()

app = FastAPI(title="Grid Analytics Service", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
security = HTTPBearer(auto_error=False)

def verify_token(credentials: HTTPAuthorizationCredentials = Depends(security)):
    if not credentials:
        raise HTTPException(401, "Token required")
    if credentials.credentials == INTERNAL_TOKEN:
        return {"role": "service"}
    try:
        return jwt.decode(credentials.credentials, JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid token")

@app.get("/health")
def health():
    return {"status": "ok", "service": "grid-analytics"}

@app.get("/dashboard")
def get_dashboard(payload=Depends(verify_token)):
    """
    Master dashboard endpoint — aggregated data for Grafana and React UI.
    Grafana Infinity datasource points to this endpoint.
    """
    return {
        "summary":          analytics_cache.get("metering", {}),
        "load":             analytics_cache.get("load", {}),
        "active_faults":    analytics_cache.get("active_faults", []),
        "grid_efficiency":  analytics_cache.get("grid_efficiency_pct", 0),
        "last_updated":     analytics_cache.get("last_updated"),
        "timestamp":        datetime.now(timezone.utc).isoformat(),
    }

@app.get("/report/daily")
def daily_report(payload=Depends(verify_token)):
    """
    Daily energy report. Queries InfluxDB for aggregated metrics.
    Falls back to current cache if InfluxDB unavailable.
    """
    if not query_api:
        return {"error": "InfluxDB unavailable", "cache": analytics_cache}
    try:
        flux = f'''
        from(bucket: "{INFLUX_BUCKET}")
          |> range(start: -24h)
          |> filter(fn: (r) => r._measurement == "energy_metrics")
          |> filter(fn: (r) => r._field == "power_kw")
          |> mean()
          |> group(columns: ["node_id"])
        '''
        tables = query_api.query(flux, org=INFLUX_ORG)
        rows = []
        for table in tables:
            for record in table.records:
                rows.append({
                    "node_id":       record.values.get("node_id"),
                    "avg_power_kw":  round(record.get_value(), 3),
                })
        return {"period": "last_24h", "nodes": rows, "generated_at": datetime.now(timezone.utc).isoformat()}
    except Exception as e:
        return {"error": str(e), "cache": analytics_cache}

@app.get("/report/weekly")
def weekly_report(payload=Depends(verify_token)):
    if not query_api:
        return {"error": "InfluxDB unavailable"}
    try:
        flux = f'''
        from(bucket: "{INFLUX_BUCKET}")
          |> range(start: -7d)
          |> filter(fn: (r) => r._measurement == "energy_metrics" and r._field == "power_kw")
          |> aggregateWindow(every: 1d, fn: mean, createEmpty: false)
          |> group(columns: ["_time"])
          |> sum()
        '''
        tables = query_api.query(flux, org=INFLUX_ORG)
        rows = []
        for table in tables:
            for record in table.records:
                rows.append({
                    "date":          str(record.get_time().date()),
                    "total_power_kw":round(record.get_value(), 3),
                })
        return {"period": "last_7d", "daily_totals": rows}
    except Exception as e:
        return {"error": str(e)}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", 5007)), reload=False)
