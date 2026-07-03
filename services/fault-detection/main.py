"""
Fault Detection Service — FR-02
Analyses simulated energy readings for anomalies.
Classifies overvoltage, undervoltage, phase imbalance, low frequency.
Port: 5003
"""
from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import os, jwt, httpx, asyncio
from datetime import datetime, timezone
from contextlib import asynccontextmanager

METERING_URL      = os.getenv("METERING_URL",      "http://energy-metering:5001")
NOTIFICATION_URL  = os.getenv("NOTIFICATION_URL",  "http://notification-service:5006")
JWT_SECRET        = os.getenv("JWT_SECRET",         "rgms-jwt-secret-key")
INTERNAL_TOKEN    = os.getenv("INTERNAL_TOKEN",     "internal-service-token")

# ── Fault rules ───────────────────────────────────────────────────────────────
RULES = [
    {"id": "overvoltage",   "field": "voltage_v",    "op": "gt", "threshold": 235,  "severity": "critical", "msg": "Overvoltage detected"},
    {"id": "undervoltage",  "field": "voltage_v",    "op": "lt", "threshold": 195,  "severity": "critical", "msg": "Undervoltage detected"},
    {"id": "overload",      "field": "power_kw",     "op": "gt", "threshold": 9.5,  "severity": "warning",  "msg": "Node overload — power exceeds safe threshold"},
    {"id": "low_frequency", "field": "frequency_hz", "op": "lt", "threshold": 49.5, "severity": "warning",  "msg": "Grid frequency below nominal"},
    {"id": "high_frequency","field": "frequency_hz", "op": "gt", "threshold": 50.5, "severity": "warning",  "msg": "Grid frequency above nominal"},
    {"id": "low_pf",        "field": "power_factor", "op": "lt", "threshold": 0.75, "severity": "info",     "msg": "Low power factor — possible reactive load issue"},
]

fault_log = []
suppression_window: dict = {}  # avoid duplicate alerts within 60s

async def run_fault_checks():
    while True:
        try:
            async with httpx.AsyncClient() as client:
                r = await client.get(
                    f"{METERING_URL}/readings",
                    headers={"Authorization": f"Bearer {INTERNAL_TOKEN}"},
                    timeout=5
                )
                r.raise_for_status()
                readings = r.json().get("readings", [])

            now = datetime.now(timezone.utc)
            for reading in readings:
                node_id = reading.get("node_id", "unknown")
                for rule in RULES:
                    val = reading.get(rule["field"])
                    if val is None:
                        continue
                    triggered = (
                        (rule["op"] == "gt" and val > rule["threshold"]) or
                        (rule["op"] == "lt" and val < rule["threshold"])
                    )
                    if triggered:
                        key = f"{node_id}:{rule['id']}"
                        last = suppression_window.get(key)
                        if last and (now.timestamp() - last) < 60:
                            continue  # suppress duplicate
                        suppression_window[key] = now.timestamp()
                        fault = {
                            "fault_id":   f"FLT-{len(fault_log)+1:04d}",
                            "rule_id":    rule["id"],
                            "node_id":    node_id,
                            "location":   reading.get("location", ""),
                            "severity":   rule["severity"],
                            "message":    f"{rule['msg']} (node {node_id}, value={val})",
                            "value":      val,
                            "threshold":  rule["threshold"],
                            "status":     "open",
                            "timestamp":  now.isoformat(),
                        }
                        fault_log.append(fault)
                        print(f"[FAULT] {fault['severity'].upper()}: {fault['message']}")
                        # notify (fire and forget)
                        try:
                            async with httpx.AsyncClient() as nc:
                                await nc.post(
                                    f"{NOTIFICATION_URL}/notify",
                                    json={"type": "fault", "severity": fault["severity"], "message": fault["message"]},
                                    headers={"Authorization": f"Bearer {INTERNAL_TOKEN}"},
                                    timeout=3
                                )
                        except Exception:
                            pass  # notification failure should not block fault detection

        except Exception as e:
            print(f"[FaultDetection] Check error: {e}")
        await asyncio.sleep(10)

@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(run_fault_checks())
    yield
    task.cancel()

app = FastAPI(title="Fault Detection Service", version="1.0.0", lifespan=lifespan)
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
    return {"status": "ok", "service": "fault-detection", "open_faults": sum(1 for f in fault_log if f["status"] == "open")}

@app.get("/faults")
def get_faults(limit: int = 50, severity: str = None, payload=Depends(verify_token)):
    result = fault_log[-limit:]
    if severity:
        result = [f for f in result if f["severity"] == severity]
    return {"faults": result, "total": len(fault_log)}

@app.get("/faults/active")
def active_faults(payload=Depends(verify_token)):
    return [f for f in fault_log if f["status"] == "open"]

@app.put("/faults/{fault_id}/resolve")
def resolve_fault(fault_id: str, payload=Depends(verify_token)):
    for f in fault_log:
        if f["fault_id"] == fault_id:
            f["status"] = "resolved"
            f["resolved_at"] = datetime.now(timezone.utc).isoformat()
            return {"message": "Fault resolved", "fault": f}
    raise HTTPException(404, "Fault not found")

@app.delete("/faults")
def clear_faults(payload=Depends(verify_token)):
    fault_log.clear()
    suppression_window.clear()
    return {"message": "All faults cleared"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", 5003)), reload=False)
