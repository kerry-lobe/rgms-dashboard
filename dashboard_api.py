"""
RGMS Dashboard API — dashboard_api.py
======================================
A single-file FastAPI backend that simulates:
  • solar-simulator  → solar generation + battery state
  • weather-simulator → irradiance & temperature
  • grid-controller  → zone load, load-shedding logic
  • alert-service    → active alerts based on thresholds

Endpoints consumed by the React frontend:
  GET  /api/dashboard          → full snapshot (solar, weather, grid, alerts)
  PUT  /api/grid/zones/{id}    → override a zone active/shed state
  GET  /api/health             → simple health check

Run:
  pip install fastapi uvicorn
  python dashboard_api.py

The frontend's Vite dev proxy (or VITE_API_BASE) should point to http://localhost:8000
"""

import math
import os
import time
import random
import threading
import logging
from datetime import datetime
from typing import Dict, Any, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn
from sqlalchemy import (
    create_engine,
    Column,
    Integer,
    String,
    Float,
    DateTime,
    ForeignKey,
    Text,
    Boolean,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

app = FastAPI(title="RGMS Dashboard API")

logging.basicConfig(level=logging.INFO)


def _build_database_url() -> str:
    env_url = os.getenv("DATABASE_URL")
    if env_url:
        return env_url

    mysql_host = os.getenv("MYSQL_HOST")
    if mysql_host:
        user = os.getenv("MYSQL_USER", "rgmsuser")
        password = os.getenv("MYSQL_PASSWORD", "rgmssecret")
        port = os.getenv("MYSQL_PORT", "3306")
        database = os.getenv("MYSQL_DATABASE", "rgms")
        return f"mysql+pymysql://{user}:{password}@{mysql_host}:{port}/{database}"

    # Fallback for local development when MySQL isn't configured.
    return "sqlite:///./rgms.db"

DATABASE_URL = _build_database_url()
ENGINE = create_engine(DATABASE_URL, echo=False, future=True, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=ENGINE, autoflush=False, autocommit=False, future=True)
Base = declarative_base()


def row_to_dict(instance):
    return {column.name: getattr(instance, column.name) for column in instance.__table__.columns}


class Customer(Base):
    __tablename__ = "customers"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    address = Column(String(512), nullable=False)
    meter_number = Column(String(128), nullable=False)
    phone = Column(String(64), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    bills = relationship("Bill", back_populates="customer", cascade="all, delete-orphan")
    meter_readings = relationship("MeterReading", back_populates="customer", cascade="all, delete-orphan")
    payments = relationship("Payment", back_populates="customer", cascade="all, delete-orphan")
    faults = relationship("Fault", back_populates="customer", cascade="all, delete-orphan")
    maintenances = relationship("Maintenance", back_populates="customer", cascade="all, delete-orphan")


class MeterReading(Base):
    __tablename__ = "meter_readings"

    id = Column(Integer, primary_key=True, index=True)
    customer_id = Column(Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False)
    reading_kwh = Column(Float, nullable=False)
    recorded_at = Column(DateTime, default=datetime.utcnow)

    customer = relationship("Customer", back_populates="meter_readings")


class Bill(Base):
    __tablename__ = "bills"

    id = Column(Integer, primary_key=True, index=True)
    customer_id = Column(Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False)
    description = Column(String(512), nullable=False)
    amount = Column(Float, nullable=False)
    consumption_kwh = Column(Float, nullable=False)
    due_date = Column(DateTime, nullable=False)
    issued_at = Column(DateTime, default=datetime.utcnow)
    paid_amount = Column(Float, default=0.0)
    status = Column(String(32), nullable=False, default="unpaid")

    customer = relationship("Customer", back_populates="bills")
    payments = relationship("Payment", back_populates="bill", cascade="all, delete-orphan")


class Payment(Base):
    __tablename__ = "payments"

    id = Column(Integer, primary_key=True, index=True)
    bill_id = Column(Integer, ForeignKey("bills.id", ondelete="CASCADE"), nullable=False)
    customer_id = Column(Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False)
    amount = Column(Float, nullable=False)
    method = Column(String(64), nullable=False, default="cash")
    timestamp = Column(DateTime, default=datetime.utcnow)

    customer = relationship("Customer", back_populates="payments")
    bill = relationship("Bill", back_populates="payments")


class Fault(Base):
    __tablename__ = "faults"

    id = Column(Integer, primary_key=True, index=True)
    customer_id = Column(Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False)
    description = Column(Text, nullable=False)
    severity = Column(String(32), nullable=False, default="medium")
    status = Column(String(32), nullable=False, default="open")
    reported_at = Column(DateTime, default=datetime.utcnow)

    customer = relationship("Customer", back_populates="faults")


class Maintenance(Base):
    __tablename__ = "maintenance_records"

    id = Column(Integer, primary_key=True, index=True)
    customer_id = Column(Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False)
    description = Column(Text, nullable=False)
    status = Column(String(64), nullable=False, default="pending")
    created_at = Column(DateTime, default=datetime.utcnow)
    scheduled_for = Column(DateTime, nullable=True)
    resolved_at = Column(DateTime, nullable=True)

    customer = relationship("Customer", back_populates="maintenances")


class AdminUser(Base):
    __tablename__ = "admin_users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(128), nullable=False, unique=True)
    email = Column(String(255), nullable=False, unique=True)
    role = Column(String(64), nullable=False, default="admin")
    active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


def init_db():
    Base.metadata.create_all(bind=ENGINE)

try:
    init_db()
except Exception as e:
    logging.warning("Database initialization failed: %s", e)

# ── CORS: allow the Vite dev server (port 5173) to talk to us ─────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],          # tighten in production
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─────────────────────────────────────────────────────────────────────────────
# ZONE DEFINITIONS  (id → name, base load kW, priority tier 1=highest)
# ─────────────────────────────────────────────────────────────────────────────
ZONES_STATIC: Dict[str, Dict[str, Any]] = {
    "health_clinic":     {"name": "Village Health Clinic", "base_kw": 1.2, "priority": 1},
    "primary_school":    {"name": "Primary School",        "base_kw": 0.8, "priority": 1},
    "water_pump":        {"name": "Water Pump Station",    "base_kw": 3.5, "priority": 2},
    "village_market":    {"name": "Village Market",        "base_kw": 2.1, "priority": 2},
    "residential_a":     {"name": "Residential Block A",   "base_kw": 2.8, "priority": 3},
    "residential_b":     {"name": "Residential Block B",   "base_kw": 2.4, "priority": 3},
    "community_centre":  {"name": "Community Centre",      "base_kw": 1.5, "priority": 4},
}

# ─────────────────────────────────────────────────────────────────────────────
# SHARED SIMULATION STATE  (updated by background thread every 4 s)
# ─────────────────────────────────────────────────────────────────────────────
state_lock = threading.Lock()

state: Dict[str, Any] = {
    # solar
    "irradiance_wm2": 491.0,
    "panel_area_m2": 80.0,
    "panel_efficiency": 0.18,
    # battery
    "battery_charge_ah": 160.0,
    "battery_capacity_ah": 400.0,
    # weather
    "temperature_c": 28.0,
    "cloud_cover_pct": 10.0,
    # zone overrides: None = auto (grid-controller decides), True/False = manual
    "zone_overrides": {k: None for k in ZONES_STATIC},
    # simulation tick
    "tick": 5400,
}

CUSTOMERS: Dict[int, Dict[str, Any]] = {}
METER_READINGS: List[Dict[str, Any]] = []
BILLS: Dict[int, Dict[str, Any]] = {}
PAYMENTS: Dict[int, Dict[str, Any]] = {}
FAULTS: Dict[int, Dict[str, Any]] = {}
NEXT_IDS = {
    "customer": 1,
    "bill": 1,
    "payment": 1,
    "fault": 1,
}
SOLAR_HISTORY: List[Dict[str, Any]] = []
BILL_RATE_PER_KWH = 0.18
BILL_FIXED_CHARGE = 5.0


# ─────────────────────────────────────────────────────────────────────────────
# SIMULATOR HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def _solar_irradiance(tick: int) -> float:
    """Sine-wave day cycle + random cloud flicker."""
    hour = (tick * 4 / 3600) % 24          # each tick = 4 s → full day every 21600 ticks
    solar_angle = math.sin(math.pi * (hour - 6) / 12)  # 0 at 6am, peak noon, 0 at 6pm
    base = max(0.0, solar_angle) * 1050.0   # max ~1050 W/m²
    flicker = random.gauss(0, 30)
    cloud_factor = 1.0 - state["cloud_cover_pct"] / 100 * 0.7
    return max(0.0, (base + flicker) * cloud_factor)


def _generation_w(irradiance: float) -> float:
    return irradiance * state["panel_area_m2"] * state["panel_efficiency"]


def _zone_load_kw(zone_id: str, tick: int) -> float:
    """Add small random variation around base load."""
    base = ZONES_STATIC[zone_id]["base_kw"]
    noise = random.gauss(0, base * 0.04)
    return max(0.0, base + noise)


def _battery_status(charge_pct: float) -> str:
    if charge_pct <= 5:
        return "critical"
    elif charge_pct <= 30:
        return "low"
    elif charge_pct >= 90:
        return "full"
    return "ok"


def _auto_shed(zones_live: Dict, generation_w: float, battery_charge_pct: float) -> Dict:
    """
    Grid-controller logic:
      - If generation + battery is plenty → serve all
      - If deficit → shed lowest-priority zones first
    Returns {zone_id: bool(active)}
    """
    available_kw = generation_w / 1000.0
    # Battery can contribute up to 2 kW discharge when charge > 20%
    if battery_charge_pct > 20:
        available_kw += 2.0

    # Sort by priority (1=highest kept first), then name for determinism
    sorted_ids = sorted(zones_live.keys(), key=lambda z: (ZONES_STATIC[z]["priority"], z))

    active_map = {}
    remaining = available_kw
    for zid in sorted_ids:
        override = state["zone_overrides"].get(zid)
        if override is True:
            active_map[zid] = True          # manual force-on
            remaining -= zones_live[zid]
        elif override is False:
            active_map[zid] = False         # manual force-off
        else:
            # auto: serve if we still have headroom
            need = zones_live[zid]
            if remaining >= need * 0.5:     # 50% threshold to keep zone on
                active_map[zid] = True
                remaining -= need
            else:
                active_map[zid] = False

    return active_map


def simulate_tick():
    """Called every 4 s by the background thread."""
    with state_lock:
        t = state["tick"]
        state["tick"] = t + 1

        # Weather drift
        state["temperature_c"] += random.gauss(0, 0.2)
        state["temperature_c"] = max(18.0, min(42.0, state["temperature_c"]))
        state["cloud_cover_pct"] += random.gauss(0, 2)
        state["cloud_cover_pct"] = max(0.0, min(95.0, state["cloud_cover_pct"]))

        # Solar
        irr = _solar_irradiance(t)
        state["irradiance_wm2"] = irr
        gen_w = _generation_w(irr)

        # Zone loads
        zone_loads = {zid: _zone_load_kw(zid, t) for zid in ZONES_STATIC}

        # Battery: charge from surplus, discharge on deficit
        total_load_w = sum(zone_loads.values()) * 1000
        surplus_w = gen_w - total_load_w
        # 80% charge efficiency, full discharge efficiency
        delta_ah = (surplus_w * 0.8 if surplus_w > 0 else surplus_w) * (4 / 3600)
        state["battery_charge_ah"] = max(
            0.0, min(state["battery_capacity_ah"], state["battery_charge_ah"] + delta_ah)
        )

        state["_gen_w"] = gen_w
        state["_zone_loads"] = zone_loads

        SOLAR_HISTORY.append({
            "timestamp": time.time(),
            "generation_w": gen_w,
            "irradiance_wm2": irr,
            "battery_pct": round((state["battery_charge_ah"] / state["battery_capacity_ah"]) * 100, 1),
        })
        if len(SOLAR_HISTORY) > 6000:
            SOLAR_HISTORY.pop(0)


# ─────────────────────────────────────────────────────────────────────────────
# BACKGROUND SIMULATION THREAD
# ─────────────────────────────────────────────────────────────────────────────

def _sim_loop():
    while True:
        simulate_tick()
        time.sleep(4)


threading.Thread(target=_sim_loop, daemon=True).start()


# ─────────────────────────────────────────────────────────────────────────────
# BUILD SNAPSHOT  (called on every GET /api/dashboard request)
# ─────────────────────────────────────────────────────────────────────────────

def _bill_status(bill: Dict[str, Any]) -> str:
    return "paid" if bill["paid_amount"] >= bill["amount"] else "overdue" if time.time() > bill["due_date"] else "unpaid"


def _compute_stats() -> Dict[str, Any]:
    total_customers = len(CUSTOMERS)
    total_bills = len(BILLS)
    bills_paid = sum(1 for bill in BILLS.values() if bill["paid_amount"] >= bill["amount"])
    outstanding = sum(max(0.0, bill["amount"] - bill["paid_amount"]) for bill in BILLS.values())
    total_revenue = sum(payment["amount"] for payment in PAYMENTS.values())
    return {
        "total_customers": total_customers,
        "total_bills": total_bills,
        "bills_paid": bills_paid,
        "outstanding_bills": outstanding,
        "total_revenue": round(total_revenue, 2),
    }


def _next_id(kind: str) -> int:
    value = NEXT_IDS[kind]
    NEXT_IDS[kind] += 1
    return value


def _find_customer(customer_id: int) -> Dict[str, Any]:
    customer = CUSTOMERS.get(customer_id)
    if not customer:
        raise HTTPException(status_code=404, detail=f"Customer {customer_id} not found")
    return customer


def _current_customer_readings(customer_id: int) -> list[Dict[str, Any]]:
    return [reading for reading in METER_READINGS if reading["customer_id"] == customer_id]


def _create_bill(customer_id: int, consumption_kwh: float, description: str = "Energy usage") -> Dict[str, Any]:
    amount = round(BILL_FIXED_CHARGE + consumption_kwh * BILL_RATE_PER_KWH, 2)
    bill_id = _next_id("bill")
    bill = {
        "id": bill_id,
        "customer_id": customer_id,
        "description": description,
        "amount": amount,
        "consumption_kwh": round(consumption_kwh, 3),
        "due_date": time.time() + 14 * 24 * 3600,
        "issued_at": time.time(),
        "paid_amount": 0.0,
        "status": "unpaid",
    }
    BILLS[bill_id] = bill
    return bill


def _record_payment(bill_id: int, amount: float, method: str = "cash") -> Dict[str, Any]:
    if bill_id not in BILLS:
        raise HTTPException(status_code=404, detail=f"Bill {bill_id} not found")
    payment_id = _next_id("payment")
    bill = BILLS[bill_id]
    payment = {
        "id": payment_id,
        "bill_id": bill_id,
        "customer_id": bill["customer_id"],
        "amount": round(amount, 2),
        "method": method,
        "timestamp": time.time(),
    }
    PAYMENTS[payment_id] = payment
    bill["paid_amount"] = round(bill["paid_amount"] + amount, 2)
    bill["status"] = _bill_status(bill)
    return payment


def _customer_report(customer_id: int) -> Dict[str, Any]:
    customer = _find_customer(customer_id)
    readings = _current_customer_readings(customer_id)
    bills = [bill for bill in BILLS.values() if bill["customer_id"] == customer_id]
    payments = [payment for payment in PAYMENTS.values() if payment["customer_id"] == customer_id]
    return {
        "customer": customer,
        "meter_readings": readings,
        "bills": bills,
        "payments": payments,
    }


def build_snapshot() -> Dict:
    with state_lock:
        irr = state["irradiance_wm2"]
        gen_w = state.get("_gen_w", _generation_w(irr))
        zone_loads = state.get("_zone_loads", {zid: ZONES_STATIC[zid]["base_kw"] for zid in ZONES_STATIC})
        charge_ah = state["battery_charge_ah"]
        capacity_ah = state["battery_capacity_ah"]
        charge_pct = round((charge_ah / capacity_ah) * 100, 1)
        batt_status = _battery_status(charge_pct)

        active_map = _auto_shed(zone_loads, gen_w, charge_pct)

        zones_out = {}
        active_ids, shed_ids = [], []
        total_load = 0.0
        active_load = 0.0
        for zid, static in ZONES_STATIC.items():
            lkw = zone_loads.get(zid, static["base_kw"])
            is_active = active_map.get(zid, True)
            zones_out[zid] = {
                "name": static["name"],
                "priority": static["priority"],
                "load_kw": round(lkw, 2),
                "active": is_active,
            }
            total_load += lkw
            if is_active:
                active_load += lkw
                active_ids.append(zid)
            else:
                shed_ids.append(zid)

        # ── Alerts ────────────────────────────────────────────────────────────
        alerts = []
        if gen_w < 500:
            alerts.append({"severity": "info", "message": "Solar generation very low"})
        if charge_pct < 30:
            alerts.append({"severity": "warning", "message": "Battery below 30%"})
        if charge_pct <= 5:
            alerts.append({"severity": "critical", "message": "Battery critically low"})
        if shed_ids:
            names = ", ".join(ZONES_STATIC[z]["name"] for z in shed_ids)
            alerts.append({"severity": "warning", "message": f"Load shedding active: {names}"})
        if state["cloud_cover_pct"] > 70:
            alerts.append({"severity": "info", "message": f"Heavy cloud cover ({state['cloud_cover_pct']:.0f}%) — reduced solar"})

        temp_c = state["temperature_c"]

        return {
            "solar": {
                "totalGenerationW": round(gen_w, 1),
                "irradianceWm2": round(irr, 1),
                "panelEfficiency": state["panel_efficiency"],
                "battery": {
                    "chargePercent": charge_pct,
                    "chargeAh": round(charge_ah, 1),
                    "capacityAh": capacity_ah,
                    "status": batt_status,
                },
            },
            "weather": {
                "temperatureC": round(temp_c, 1),
                "cloudCoverPct": round(state["cloud_cover_pct"], 1),
                "irradianceWm2": round(irr, 1),
            },
            "grid": {
                "total_load_kw": round(total_load, 2),
                "active_load_kw": round(active_load, 2),
                "active_zones": active_ids,
                "shed_zones": shed_ids,
                "zones": zones_out,
            },
            "alerts": alerts,
            "timestamp": time.time(),
        }


# ─────────────────────────────────────────────────────────────────────────────
# ROUTES
# ─────────────────────────────────────────────────────────────────────────────

@app.get("/api/health")
def health():
    return {"status": "ok", "tick": state["tick"]}


@app.get("/api/dashboard")
def get_dashboard():
    return build_snapshot()


class ZoneUpdate(BaseModel):
    active: bool


@app.put("/api/grid/zones/{zone_id}")
def update_zone(zone_id: str, body: ZoneUpdate):
    if zone_id not in ZONES_STATIC:
        raise HTTPException(status_code=404, detail=f"Zone '{zone_id}' not found")
    with state_lock:
        state["zone_overrides"][zone_id] = body.active
    return {"zone_id": zone_id, "active": body.active, "status": "override set"}


@app.delete("/api/grid/zones/{zone_id}/override")
def clear_override(zone_id: str):
    """Return zone to automatic grid-controller management."""
    if zone_id not in ZONES_STATIC:
        raise HTTPException(status_code=404, detail=f"Zone '{zone_id}' not found")
    with state_lock:
        state["zone_overrides"][zone_id] = None
    return {"zone_id": zone_id, "status": "override cleared — auto mode"}


# ─────────────────────────────────────────────────────────────────────────────
# CUSTOMER + BILLING ROUTES
# ─────────────────────────────────────────────────────────────────────────────

class CustomerCreate(BaseModel):
    name: str
    address: str
    meter_number: str
    phone: str


class CustomerUpdate(BaseModel):
    name: Optional[str] = None
    address: Optional[str] = None
    meter_number: Optional[str] = None
    phone: Optional[str] = None


class MeterReadingCreate(BaseModel):
    customer_id: int
    reading_kwh: float
    recorded_at: Optional[float] = None


class BillCreate(BaseModel):
    customer_id: int
    consumption_kwh: float
    description: Optional[str] = "Energy usage"


class PaymentCreate(BaseModel):
    bill_id: int
    amount: float
    method: Optional[str] = "cash"


class FaultCreate(BaseModel):
    customer_id: int
    description: str
    severity: Optional[str] = "medium"


@app.post("/api/customers")
def create_customer(customer: CustomerCreate):
    customer_id = _next_id("customer")
    CUSTOMERS[customer_id] = {
        "id": customer_id,
        "name": customer.name,
        "address": customer.address,
        "meter_number": customer.meter_number,
        "phone": customer.phone,
        "created_at": time.time(),
    }
    return CUSTOMERS[customer_id]


@app.get("/api/customers")
def list_customers():
    return list(CUSTOMERS.values())


@app.get("/api/customers/{customer_id}")
def get_customer(customer_id: int):
    return _find_customer(customer_id)


@app.put("/api/customers/{customer_id}")
def update_customer(customer_id: int, body: CustomerUpdate):
    customer = _find_customer(customer_id)
    if body.name is not None:
        customer["name"] = body.name
    if body.address is not None:
        customer["address"] = body.address
    if body.meter_number is not None:
        customer["meter_number"] = body.meter_number
    if body.phone is not None:
        customer["phone"] = body.phone
    return customer


@app.delete("/api/customers/{customer_id}")
def delete_customer(customer_id: int):
    _find_customer(customer_id)
    del CUSTOMERS[customer_id]
    global METER_READINGS, BILLS, PAYMENTS, FAULTS
    METER_READINGS = [r for r in METER_READINGS if r["customer_id"] != customer_id]
    BILLS = {bid: bill for bid, bill in BILLS.items() if bill["customer_id"] != customer_id}
    PAYMENTS = {pid: payment for pid, payment in PAYMENTS.items() if payment["customer_id"] != customer_id}
    FAULTS = {fid: fault for fid, fault in FAULTS.items() if fault["customer_id"] != customer_id}
    return {"status": "deleted", "customer_id": customer_id}


@app.post("/api/meter-readings")
def add_meter_reading(reading: MeterReadingCreate):
    _find_customer(reading.customer_id)
    entry = {
        "customer_id": reading.customer_id,
        "reading_kwh": round(reading.reading_kwh, 3),
        "recorded_at": reading.recorded_at or time.time(),
    }
    METER_READINGS.append(entry)
    return entry


@app.get("/api/meter-readings/{customer_id}")
def get_meter_readings(customer_id: int):
    _find_customer(customer_id)
    return _current_customer_readings(customer_id)


@app.post("/api/bills")
def create_bill_endpoint(bill: BillCreate):
    _find_customer(bill.customer_id)
    return _create_bill(bill.customer_id, bill.consumption_kwh, bill.description)


@app.get("/api/bills")
def list_bills():
    return list(BILLS.values())


@app.get("/api/bills/{bill_id}")
def get_bill(bill_id: int):
    bill = BILLS.get(bill_id)
    if not bill:
        raise HTTPException(status_code=404, detail=f"Bill {bill_id} not found")
    return bill


@app.post("/api/payments")
def create_payment(payment: PaymentCreate):
    return _record_payment(payment.bill_id, payment.amount, payment.method)


@app.get("/api/payments")
def list_payments():
    return list(PAYMENTS.values())


@app.get("/api/payments/history/{customer_id}")
def payment_history(customer_id: int):
    _find_customer(customer_id)
    return [p for p in PAYMENTS.values() if p["customer_id"] == customer_id]


@app.post("/api/faults")
def record_fault(fault: FaultCreate):
    _find_customer(fault.customer_id)
    fault_id = _next_id("fault")
    record = {
        "id": fault_id,
        "customer_id": fault.customer_id,
        "description": fault.description,
        "severity": fault.severity,
        "status": "open",
        "reported_at": time.time(),
    }
    FAULTS[fault_id] = record
    return record


@app.get("/api/faults")
def list_faults():
    return list(FAULTS.values())


@app.get("/api/reports/overview")
def reports_overview():
    return _compute_stats()


@app.get("/api/reports/solar-daily")
def daily_solar_report():
    today = time.time() - 24 * 3600
    history = [entry for entry in SOLAR_HISTORY if entry["timestamp"] >= today]
    return {
        "period": "daily",
        "points": history,
        "total_generation_kwh": round(sum(entry["generation_w"] for entry in history) / 1000.0 * (4 / 3600), 3),
    }


@app.get("/api/reports/consumption-monthly")
def monthly_consumption_report():
    now = time.time()
    month_ago = now - 30 * 24 * 3600
    customer_consumption = {}
    for bill in BILLS.values():
        if bill["issued_at"] >= month_ago:
            customer_consumption.setdefault(bill["customer_id"], 0.0)
            customer_consumption[bill["customer_id"]] += bill["consumption_kwh"]
    return {
        "period": "monthly",
        "customer_consumption": customer_consumption,
        "total_consumption_kwh": round(sum(customer_consumption.values()), 3),
    }


@app.get("/api/reports/revenue")
def revenue_report():
    payments = list(PAYMENTS.values())
    total_revenue = round(sum(p["amount"] for p in payments), 2)
    return {
        "period": "all",
        "total_revenue": total_revenue,
        "payments": payments,
    }


@app.get("/api/reports/customer/{customer_id}")
def customer_report(customer_id: int):
    return _customer_report(customer_id)


# ─────────────────────────────────────────────────────────────────────────────
# ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("Starting RGMS Dashboard API on http://localhost:8000")
    print("  GET  http://localhost:8000/api/dashboard")
    print("  PUT  http://localhost:8000/api/grid/zones/{zone_id}  body: {active: bool}")
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")