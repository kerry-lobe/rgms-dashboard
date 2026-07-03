"""
API Gateway + Auth Service — FR-07
JWT authentication, RBAC, token generation.
NGINX Ingress handles routing; this Flask service handles auth.
Port: 8080
"""
from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from typing import Optional
import os, jwt, uuid, hashlib
from datetime import datetime, timezone, timedelta

JWT_SECRET  = os.getenv("JWT_SECRET",  "rgms-jwt-secret-key")
JWT_EXPIRY  = int(os.getenv("JWT_EXPIRY_HOURS", "24"))

# ── In-memory user store (replace with DB in production) ──────────────────────
USERS = {
    "admin":    {"password": hashlib.sha256(b"admin123").hexdigest(),  "role": "admin"},
    "operator": {"password": hashlib.sha256(b"operator123").hexdigest(),"role": "operator"},
    "consumer": {"password": hashlib.sha256(b"consumer123").hexdigest(),"role": "consumer"},
}

audit_log = []

class LoginRequest(BaseModel):
    username: str
    password: str

app = FastAPI(title="RGMS API Gateway / Auth", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
security = HTTPBearer(auto_error=False)

def verify_token(credentials: HTTPAuthorizationCredentials = Depends(security)):
    if not credentials:
        raise HTTPException(401, "Token required")
    try:
        return jwt.decode(credentials.credentials, JWT_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Token expired")
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid token")

@app.get("/health")
def health():
    return {"status": "ok", "service": "api-gateway"}

@app.post("/auth/login")
def login(req: LoginRequest, request: Request):
    user = USERS.get(req.username)
    if not user:
        raise HTTPException(401, "Invalid credentials")
    hashed = hashlib.sha256(req.password.encode()).hexdigest()
    if hashed != user["password"]:
        raise HTTPException(401, "Invalid credentials")
    payload = {
        "sub":  req.username,
        "role": user["role"],
        "jti":  str(uuid.uuid4()),
        "iat":  datetime.now(timezone.utc),
        "exp":  datetime.now(timezone.utc) + timedelta(hours=JWT_EXPIRY),
    }
    token = jwt.encode(payload, JWT_SECRET, algorithm="HS256")
    audit_log.append({
        "action": "login",
        "user":   req.username,
        "role":   user["role"],
        "ip":     request.client.host if request.client else "unknown",
        "time":   datetime.now(timezone.utc).isoformat(),
    })
    return {"access_token": token, "token_type": "bearer", "role": user["role"], "expires_in": JWT_EXPIRY * 3600}

@app.post("/auth/validate")
def validate_token(payload=Depends(verify_token)):
    return {"valid": True, "user": payload.get("sub"), "role": payload.get("role")}

@app.get("/auth/audit")
def get_audit_log(payload=Depends(verify_token)):
    if payload.get("role") != "admin":
        raise HTTPException(403, "Admin role required")
    return {"audit_log": audit_log[-100:]}

@app.get("/")
def root():
    return {
        "system": "Rural Grid Management System (RGMS)",
        "version": "1.0.0",
        "institution": "IUC — Institut Universitaire de la Côte",
        "endpoints": {
            "auth":        "/auth/login",
            "metering":    "http://energy-metering:5001",
            "load":        "http://load-management:5002",
            "faults":      "http://fault-detection:5003",
            "consumers":   "http://consumer-management:5004",
            "billing":     "http://billing-service:5005",
            "notify":      "http://notification-service:5006",
            "analytics":   "http://grid-analytics:5007",
        }
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", 8080)), reload=False)
