from fastapi import FastAPI, Depends, HTTPException, Request, status, WebSocket, WebSocketDisconnect
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import List, Dict, Any
import json
import time


from .auth import authenticate_user, create_access_token, get_current_user, verify_token, ACCESS_TOKEN_EXPIRE_MINUTES, timedelta, FAKE_USERS_DB
from .database import init_db, get_db, QueryLog
import sys
import os

# Add parent directory to sys.path to allow importing from model
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from model.ensemble import SQLiEnsemblePredictor
from model.validation import StructuralIntegrityCheck

# Rate Limiting (bounded in-memory cache; use Redis/SlowAPI for multi-worker deployments)
request_history: Dict[str, float] = {}
RATE_LIMIT_SECONDS = float(os.getenv("RATE_LIMIT_SECONDS", "1.0"))
MAX_RATE_LIMIT_ENTRIES = 4096
MAX_PAYLOAD_SIZE = int(os.getenv("MAX_PAYLOAD_SIZE", "2048"))

from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Semantic-Aware SQL Injection Detection API")

# Configure explicit CORS origins (avoid wildcard '*' with credentials)
_default_origins = "http://localhost:5173,http://127.0.0.1:5173"
ALLOWED_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", _default_origins).split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

predictor = None
sic = StructuralIntegrityCheck() # Single global instance for high performance

@app.on_event("startup")
def startup_event():
    global predictor
    init_db()
    try:
        from . import semantic_predictor

        if semantic_predictor.available():
            predictor = semantic_predictor.SemanticPredictor()
            print("Detector: SQL-SemantiGuard")
            return
    except Exception as e:
        print(f"Warning: SQL-SemantiGuard failed to load, using the older ensemble. {e}")
    try:
        predictor = SQLiEnsemblePredictor()
        print("Detector: older ensemble")
    except Exception as e:
        print(f"Warning: Predictor failed to load on startup. {e}")

class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: str):
        for connection in self.active_connections.copy():
            try:
                await connection.send_text(message)
            except Exception:
                self.disconnect(connection)

manager = ConnectionManager()

@app.websocket("/ws/alerts")
async def websocket_endpoint(websocket: WebSocket):
    token = websocket.query_params.get("token")
    if verify_token(token) is None:
        await websocket.close(code=1008)
        return
    await manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)


class QueryRequest(BaseModel):
    query: str
    source_ip: str = "192.168.1.105"
    endpoint: str = "/login"

class QueryResponse(BaseModel):
    prediction: int
    confidence: float
    risk_level: str
    individual_probabilities: Dict[str, float]
    attack_type: str = "Normal"
    keywords: List[str] = []
    consensus_data: Dict[str, float] = {}

class Token(BaseModel):
    access_token: str
    token_type: str

# authenticate_user is now imported from .auth

@app.post("/token", response_model=Token)
async def login_for_access_token(form_data: OAuth2PasswordRequestForm = Depends()):
    user = authenticate_user(form_data.username, form_data.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": user["username"]}, expires_delta=access_token_expires
    )
    return {"access_token": access_token, "token_type": "bearer"}

def _prune_rate_history(now: float) -> None:
    if len(request_history) <= MAX_RATE_LIMIT_ENTRIES:
        return
    cutoff = now - max(RATE_LIMIT_SECONDS * 2.0, 60.0)
    stale = [ip for ip, ts in request_history.items() if ts < cutoff]
    for ip in stale:
        request_history.pop(ip, None)


@app.post("/predict", response_model=QueryResponse)
async def predict_query(req: QueryRequest, request: Request, db: Session = Depends(get_db), current_user: dict = Depends(get_current_user)):
    # 1. API Protection: Rate Limiting keyed on actual client address (not spoofable req.source_ip)
    now = time.time()
    _prune_rate_history(now)
    client_key = request.client.host if request.client else current_user["username"]
    last_req = request_history.get(client_key, 0)
    if now - last_req < RATE_LIMIT_SECONDS:
        raise HTTPException(status_code=429, detail="Too many requests. Rate limit active for security.")
    request_history[client_key] = now

    # 2. API Protection: Payload size capping
    if len(req.query) > MAX_PAYLOAD_SIZE:
        raise HTTPException(status_code=413, detail="Payload too large. Potential Denial of Service attempt.")

    if not predictor:
        raise HTTPException(status_code=500, detail="Model predictor not initialized.")
    
    # 3. Security Hardening: Structural Integrity Check (SIC)
    start_time = time.time()
    # SQL-SemantiGuard is measured without the old rule filter, so it runs without it here too.
    if isinstance(predictor, SQLiEnsemblePredictor):
        sic_result = sic.validate(req.query)
    else:
        sic_result = {"is_high_risk": False, "reasons": []}
    
    # Pre-inference block if SIC finds high risk (Fast Fail)
    if sic_result["is_high_risk"]:
        result = {
            "prediction": 1,
            "confidence": 1.0,
            "risk_level": "High (Auto-Block)",
            "individual_probabilities": {"SIC_Sensor": 1.0},
            "attack_type": f"Heuristic Block: {sic_result['reasons'][0]}",
            "keywords": sic_result["reasons"],
            "consensus_data": {
                "semantic": 10.0,
                "time": 90.0 if any("time" in r.lower() or "delay" in r.lower() for r in sic_result["reasons"]) else 10.0,
                "union": 90.0 if any("union" in r.lower() for r in sic_result["reasons"]) else 10.0,
                "boolean": 95.0 if any("unbalanced" in r.lower() or "tautology" in r.lower() for r in sic_result["reasons"]) else 10.0,
                "tautology": 95.0 if any("tautology" in r.lower() for r in sic_result["reasons"]) else 10.0,
                "obf": 90.0 if any("comment" in r.lower() or "chaining" in r.lower() for r in sic_result["reasons"]) else 10.0
            }
        }
    else:
        # Proceed to AI Ensemble but pass reasons as insights if any
        if isinstance(predictor, SQLiEnsemblePredictor):
            result = predictor.predict(req.query)
        else:  # session = the authenticated user; req.source_ip is client-supplied
            result = predictor.predict(req.query, session=current_user["username"], endpoint=req.endpoint)
        if sic_result["reasons"]:
             result["keywords"].extend(sic_result["reasons"])
             result["risk_level"] = "High" # Escalate if SIC had minor concerns
    
    # Check if we should block (simulate WAF rule)
    blocked = result["prediction"] == 1
    
    # Log to database
    log_entry = QueryLog(
        query=req.query,
        prediction=result["prediction"],
        confidence=result["confidence"],
        risk_level=result["risk_level"],
        blocked=blocked,
        source_ip=req.source_ip,
        endpoint=req.endpoint,
        attack_type=result.get("attack_type", "Normal")
    )
    db.add(log_entry)
    db.commit()
    db.refresh(log_entry)
    
    # Broadcast to websocket
    alert_data = {
        "timestamp": log_entry.timestamp.strftime('%H:%M:%S'),
        "source_ip": log_entry.source_ip,
        "endpoint": log_entry.endpoint,
        "prediction": log_entry.prediction,
        "confidence": log_entry.confidence,
        "risk_level": log_entry.risk_level,
        "attack_type": log_entry.attack_type,
        "query": log_entry.query
    }
    await manager.broadcast(json.dumps(alert_data))
    
    inference_time = (time.time() - start_time) * 1000
    print(f"DEBUG: Inference complete in {inference_time:.2f}ms | Verdict: {result['risk_level']}")
    
    return result

@app.get("/logs")
def get_logs(limit: int = 100, db: Session = Depends(get_db), current_user: dict = Depends(get_current_user)):
    logs = db.query(QueryLog).order_by(QueryLog.timestamp.desc()).limit(limit).all()
    return logs
