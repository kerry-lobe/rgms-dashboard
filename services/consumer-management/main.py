"""
Consumer Management Service — FR-04
Manages consumer accounts, meter assignments, tariff allocation.
Uses MySQL (via SQLAlchemy). No IoT dependency.
Port: 5004
"""
from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from typing import Optional
import os, jwt, uuid
from datetime import datetime, timezone
from sqlalchemy import create_engine, Column, String, Float, Boolean, DateTime, Text
from sqlalchemy.orm import declarative_base, sessionmaker, Session

JWT_SECRET = os.getenv("JWT_SECRET", "rgms-jwt-secret-key")
DB_URL     = os.getenv("DATABASE_URL", "mysql+pymysql://rgms:rgmspass@mysql:3306/rgms")

# ── Database ──────────────────────────────────────────────────────────────────
engine = None
SessionLocal = None
Base = declarative_base()

class Consumer(Base):
    __tablename__ = "consumers"
    id             = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name           = Column(String(100), nullable=False)
    phone          = Column(String(20), nullable=False)
    location       = Column(String(200))
    meter_id       = Column(String(50), unique=True)
    tariff_tier    = Column(String(20), default="standard")  # lifeline, standard, commercial
    prepaid_credit = Column(Float, default=0.0)
    status         = Column(String(20), default="active")    # active, suspended, prepaid_depleted
    created_at     = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    notes          = Column(Text, nullable=True)

def init_db():
    global engine, SessionLocal
    try:
        engine = create_engine(DB_URL, pool_pre_ping=True)
        Base.metadata.create_all(bind=engine)
        SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        print("MySQL connected and schema created.")
    except Exception as e:
        print(f"DB init warning: {e} — running without persistence")

def get_db():
    if not SessionLocal:
        raise HTTPException(503, "Database unavailable")
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# ── Pydantic schemas ──────────────────────────────────────────────────────────
class ConsumerCreate(BaseModel):
    name:          str
    phone:         str
    location:      Optional[str] = None
    meter_id:      Optional[str] = None
    tariff_tier:   Optional[str] = "standard"
    prepaid_credit:Optional[float] = 0.0
    notes:         Optional[str] = None

class ConsumerUpdate(BaseModel):
    name:          Optional[str]  = None
    phone:         Optional[str]  = None
    status:        Optional[str]  = None
    tariff_tier:   Optional[str]  = None
    prepaid_credit:Optional[float]= None

app = FastAPI(title="Consumer Management Service", version="1.0.0")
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

def require_role(*roles):
    def checker(payload=Depends(verify_token)):
        if payload.get("role") not in roles:
            raise HTTPException(403, f"Role required: {roles}")
        return payload
    return checker

@app.get("/health")
def health():
    return {"status": "ok", "service": "consumer-management"}

@app.post("/consumers", status_code=201)
def create_consumer(data: ConsumerCreate, db: Session = Depends(get_db), payload=Depends(require_role("admin", "operator"))):
    if data.meter_id:
        existing = db.query(Consumer).filter(Consumer.meter_id == data.meter_id).first()
        if existing:
            raise HTTPException(400, f"Meter ID {data.meter_id} already assigned")
    consumer = Consumer(**data.dict())
    db.add(consumer)
    db.commit()
    db.refresh(consumer)
    return consumer

@app.get("/consumers")
def list_consumers(status: str = None, db: Session = Depends(get_db), payload=Depends(require_role("admin", "operator"))):
    q = db.query(Consumer)
    if status:
        q = q.filter(Consumer.status == status)
    return {"consumers": q.all(), "total": q.count()}

@app.get("/consumers/{consumer_id}")
def get_consumer(consumer_id: str, db: Session = Depends(get_db), payload=Depends(verify_token)):
    c = db.query(Consumer).filter(Consumer.id == consumer_id).first()
    if not c:
        raise HTTPException(404, "Consumer not found")
    return c

@app.put("/consumers/{consumer_id}")
def update_consumer(consumer_id: str, data: ConsumerUpdate, db: Session = Depends(get_db), payload=Depends(require_role("admin", "operator"))):
    c = db.query(Consumer).filter(Consumer.id == consumer_id).first()
    if not c:
        raise HTTPException(404, "Consumer not found")
    for k, v in data.dict(exclude_none=True).items():
        setattr(c, k, v)
    db.commit()
    db.refresh(c)
    return c

@app.post("/consumers/{consumer_id}/topup")
def topup_credit(consumer_id: str, amount: float, db: Session = Depends(get_db), payload=Depends(verify_token)):
    if amount <= 0:
        raise HTTPException(400, "Amount must be positive")
    c = db.query(Consumer).filter(Consumer.id == consumer_id).first()
    if not c:
        raise HTTPException(404, "Consumer not found")
    c.prepaid_credit += amount
    if c.status == "prepaid_depleted":
        c.status = "active"
    db.commit()
    return {"consumer_id": consumer_id, "new_balance": c.prepaid_credit}

@app.delete("/consumers/{consumer_id}")
def delete_consumer(consumer_id: str, db: Session = Depends(get_db), payload=Depends(require_role("admin"))):
    c = db.query(Consumer).filter(Consumer.id == consumer_id).first()
    if not c:
        raise HTTPException(404, "Consumer not found")
    db.delete(c)
    db.commit()
    return {"message": "Consumer deleted"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", 5004)), reload=False)
