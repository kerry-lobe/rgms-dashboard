"""
Notification Service — FR-11
SMS/push/email alerts via Africa's Talking API (stub for Cameroon).
Port: 5006
"""
from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from typing import Optional
import os, jwt
from datetime import datetime, timezone

JWT_SECRET     = os.getenv("JWT_SECRET",     "rgms-jwt-secret-key")
INTERNAL_TOKEN = os.getenv("INTERNAL_TOKEN", "internal-service-token")
AT_API_KEY     = os.getenv("AT_API_KEY",     "sandbox")   # Africa's Talking API key
AT_USERNAME    = os.getenv("AT_USERNAME",    "sandbox")

notification_log = []

class NotificationRequest(BaseModel):
    type:       str                   # fault, low_credit, bill_ready, outage
    severity:   Optional[str] = "info"
    message:    str
    recipient:  Optional[str] = None  # phone number e.g. +237XXXXXXXXX
    channel:    Optional[str] = "sms" # sms, push, email

app = FastAPI(title="Notification Service", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
security = HTTPBearer(auto_error=False)

def verify_token(credentials: HTTPAuthorizationCredentials = Depends(security)):
    if not credentials:
        raise HTTPException(401, "Token required")
    # accept both user JWT and internal service token
    if credentials.credentials == INTERNAL_TOKEN:
        return {"role": "service", "sub": "internal"}
    try:
        return jwt.decode(credentials.credentials, JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid token")

def send_sms_stub(phone: str, message: str) -> dict:
    """
    Africa's Talking SMS API stub.
    In production: replace with real AT API call.
    POST https://api.africastalking.com/version1/messaging
    """
    print(f"[SMS STUB] To: {phone} | Msg: {message}")
    return {"status": "sent_stub", "provider": "Africa's Talking", "recipient": phone}

@app.get("/health")
def health():
    return {"status": "ok", "service": "notification-service", "log_count": len(notification_log)}

@app.post("/notify")
def send_notification(req: NotificationRequest, payload=Depends(verify_token)):
    result = {"status": "queued", "channel": req.channel}

    if req.channel == "sms" and req.recipient:
        result = send_sms_stub(req.recipient, req.message)

    entry = {
        "id":        len(notification_log) + 1,
        "type":      req.type,
        "severity":  req.severity,
        "message":   req.message,
        "recipient": req.recipient,
        "channel":   req.channel,
        "result":    result,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    notification_log.append(entry)
    if len(notification_log) > 500:
        notification_log.pop(0)
    return entry

@app.get("/notifications")
def get_notifications(limit: int = 50, payload=Depends(verify_token)):
    return {"notifications": notification_log[-limit:], "total": len(notification_log)}

@app.delete("/notifications")
def clear_notifications(payload=Depends(verify_token)):
    notification_log.clear()
    return {"message": "Notifications cleared"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", 5006)), reload=False)
