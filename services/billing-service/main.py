"""
Billing Service — FR-05, FR-12
Automated bill generation, prepaid credit management, mobile money stub.
Africa's Talking SMS API stub for Cameroon market.
Port: 5005
"""
from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from typing import Optional
import os, jwt, uuid, httpx
from datetime import datetime, timezone
from sqlalchemy import create_engine, Column, String, Float, DateTime, Text, Integer
from sqlalchemy.orm import declarative_base, sessionmaker, Session

JWT_SECRET       = os.getenv("JWT_SECRET",       "rgms-jwt-secret-key")
DB_URL           = os.getenv("DATABASE_URL",      "mysql+pymysql://rgms:rgmspass@mysql:3306/rgms")
METERING_URL     = os.getenv("METERING_URL",      "http://energy-metering:5001")
CONSUMER_URL     = os.getenv("CONSUMER_URL",      "http://consumer-management:5004")
NOTIFICATION_URL = os.getenv("NOTIFICATION_URL",  "http://notification-service:5006")
INTERNAL_TOKEN   = os.getenv("INTERNAL_TOKEN",    "internal-service-token")

# ── Tariff configuration (XAF per kWh) ───────────────────────────────────────
TARIFFS = {
    "lifeline":   {"rate_per_kwh": 50,   "free_units": 10,  "description": "Subsidised — households < 30 kWh/month"},
    "standard":   {"rate_per_kwh": 100,  "free_units": 0,   "description": "Standard residential rate"},
    "commercial": {"rate_per_kwh": 150,  "free_units": 0,   "description": "Commercial / productive use rate"},
}

Base = declarative_base()
engine = None
SessionLocal = None

class Invoice(Base):
    __tablename__ = "invoices"
    id              = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    consumer_id     = Column(String(36), nullable=False)
    meter_id        = Column(String(50))
    period_start    = Column(String(20))
    period_end      = Column(String(20))
    units_consumed  = Column(Float, default=0.0)
    tariff_tier     = Column(String(20), default="standard")
    rate_per_kwh    = Column(Float)
    amount_xaf      = Column(Float)
    status          = Column(String(20), default="unpaid")   # unpaid, paid, overdue
    payment_ref     = Column(String(100), nullable=True)
    created_at      = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    paid_at         = Column(DateTime, nullable=True)
    notes           = Column(Text, nullable=True)

class Payment(Base):
    __tablename__ = "payments"
    id              = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    invoice_id      = Column(String(36))
    consumer_id     = Column(String(36))
    amount_xaf      = Column(Float)
    method          = Column(String(50), default="mobile_money")  # mobile_money, cash
    provider        = Column(String(50), nullable=True)           # MTN, Orange
    transaction_ref = Column(String(100), nullable=True)
    status          = Column(String(20), default="pending")       # pending, confirmed, failed
    created_at      = Column(DateTime, default=lambda: datetime.now(timezone.utc))

def init_db():
    global engine, SessionLocal
    try:
        engine = create_engine(DB_URL, pool_pre_ping=True)
        Base.metadata.create_all(bind=engine)
        SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        print("Billing DB ready.")
    except Exception as e:
        print(f"DB init warning: {e}")

def get_db():
    if not SessionLocal:
        raise HTTPException(503, "Database unavailable")
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

class InvoiceRequest(BaseModel):
    consumer_id:    str
    meter_id:       str
    units_consumed: float
    tariff_tier:    Optional[str] = "standard"
    period_start:   Optional[str] = None
    period_end:     Optional[str] = None

class PaymentRequest(BaseModel):
    invoice_id:      str
    consumer_id:     str
    amount_xaf:      float
    method:          Optional[str] = "mobile_money"
    provider:        Optional[str] = "MTN"
    transaction_ref: Optional[str] = None

app = FastAPI(title="Billing Service", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
security = HTTPBearer(auto_error=False)

@app.on_event("startup")
def startup():
    init_db()

def verify_token(credentials: HTTPAuthorizationCredentials = Depends(security)):
    if not credentials:
        raise HTTPException(401, "Token required")
    try:
        return jwt.decode(credentials.credentials, JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid token")

@app.get("/health")
def health():
    return {"status": "ok", "service": "billing-service"}

@app.get("/tariffs")
def get_tariffs():
    return TARIFFS

@app.post("/invoices", status_code=201)
def generate_invoice(req: InvoiceRequest, db: Session = Depends(get_db), payload=Depends(verify_token)):
    tariff = TARIFFS.get(req.tariff_tier, TARIFFS["standard"])
    billable_units = max(0, req.units_consumed - tariff["free_units"])
    amount = round(billable_units * tariff["rate_per_kwh"], 2)
    now = datetime.now(timezone.utc)
    inv = Invoice(
        consumer_id    = req.consumer_id,
        meter_id       = req.meter_id,
        period_start   = req.period_start or now.strftime("%Y-%m-01"),
        period_end     = req.period_end   or now.strftime("%Y-%m-%d"),
        units_consumed = req.units_consumed,
        tariff_tier    = req.tariff_tier,
        rate_per_kwh   = tariff["rate_per_kwh"],
        amount_xaf     = amount,
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)
    return inv

@app.get("/invoices")
def list_invoices(consumer_id: str = None, status: str = None, db: Session = Depends(get_db), payload=Depends(verify_token)):
    q = db.query(Invoice)
    if consumer_id:
        q = q.filter(Invoice.consumer_id == consumer_id)
    if status:
        q = q.filter(Invoice.status == status)
    return {"invoices": q.all(), "total": q.count()}

@app.post("/payments")
def process_payment(req: PaymentRequest, db: Session = Depends(get_db), payload=Depends(verify_token)):
    """
    Mobile money payment processing stub.
    In production: calls Africa's Talking / MTN Mobile Money / Orange Money APIs.
    """
    inv = db.query(Invoice).filter(Invoice.id == req.invoice_id).first()
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv.status == "paid":
        raise HTTPException(400, "Invoice already paid")

    # Stub: simulate payment confirmation
    payment = Payment(
        invoice_id      = req.invoice_id,
        consumer_id     = req.consumer_id,
        amount_xaf      = req.amount_xaf,
        method          = req.method,
        provider        = req.provider,
        transaction_ref = req.transaction_ref or f"TXN-{uuid.uuid4().hex[:8].upper()}",
        status          = "confirmed",
    )
    db.add(payment)
    inv.status   = "paid"
    inv.paid_at  = datetime.now(timezone.utc)
    inv.payment_ref = payment.transaction_ref
    db.commit()
    return {"message": "Payment confirmed", "transaction_ref": payment.transaction_ref, "invoice_id": req.invoice_id}

@app.get("/payments/{consumer_id}")
def get_payments(consumer_id: str, db: Session = Depends(get_db), payload=Depends(verify_token)):
    payments = db.query(Payment).filter(Payment.consumer_id == consumer_id).all()
    return {"payments": payments}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", 5005)), reload=False)
