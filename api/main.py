import asyncio
import datetime
import json
import logging
import mimetypes
import os
import re
import threading
import time
from typing import Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.security import OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException as StarletteHTTPException

from model.validation import StructuralIntegrityCheck
from semantiguard import events, manifest

from .auth import (_IS_PRODUCTION, ACCESS_TOKEN_EXPIRE_MINUTES,authenticate_user, create_access_token, get_current_user,
                   timedelta, token_expiry, verify_token)
from .database import DATABASE_URL

log = logging.getLogger("aegis.api")

# Rate limiting (bounded in-memory cache; use a shared store for multi-worker deployments)
request_history: Dict[str, float] = {}
RATE_LIMIT_SECONDS = float(os.getenv("RATE_LIMIT_SECONDS", "1.0"))
MAX_RATE_LIMIT_ENTRIES = 4096
MAX_PAYLOAD_SIZE = int(os.getenv("MAX_PAYLOAD_SIZE", "2048"))
RETENTION_DAYS = int(os.getenv("AEGIS_RETENTION_DAYS", "30"))

# FastAPI's /docs and /redoc load their scripts from a CDN, on the console's origin: not in production
API_DOCS = not _IS_PRODUCTION
app = FastAPI(title="Semantic-Aware SQL Injection Detection API",
              docs_url="/docs" if API_DOCS else None, redoc_url="/redoc" if API_DOCS else None)

_default_origins = "http://localhost:5173,http://127.0.0.1:5173"
ALLOWED_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", _default_origins).split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_credentials=True,
                   allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["Authorization", "Content-Type"])

SECURITY_HEADERS = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                    "Referrer-Policy": "strict-origin-when-cross-origin"}
# the site shares an origin with the console and its sign-in token: run no script from anywhere else
mimetypes.add_type("text/javascript", ".mjs")  # some Windows registries call it text/plain
SCRIPT_POLICY = ("script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; worker-src 'self' blob:; "
                 "object-src 'none'; base-uri 'self'")
CONSOLE_POLICY = "script-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    path = request.url.path
    if not (API_DOCS and path.startswith(("/docs", "/redoc"))):  # those two need their CDN
        console = path == "/app" or path.startswith("/app/")  # built files only, so no inline script
        response.headers.setdefault("Content-Security-Policy", CONSOLE_POLICY if console else SCRIPT_POLICY)
    return response


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError):
    """FastAPI's own answer repeats the input back, which fails to encode when the input is not valid Unicode."""
    return JSONResponse(status_code=422, content={"detail": [
        {key: item[key] for key in ("type", "loc", "msg")} for item in error.errors()]})


predictor = None
store: Optional[events.Store] = None
model_lock = threading.Lock()  # /predict runs in worker threads; the model takes turns
failed_logins: Dict[str, List[float]] = {}
MAX_FAILED_LOGINS, FAILED_LOGIN_WINDOW = 5, 60.0
TOKEN_WAIT = 10.0  # seconds a new live-feed socket has to send its token


def load_predictor(kind: str):
    """The detector that was asked for, or no start at all: never a silent swap for a weaker one."""
    if kind == "ensemble":
        from model.ensemble import SQLiEnsemblePredictor  # imports TensorFlow, so only when chosen
        loaded = SQLiEnsemblePredictor()
        loaded.name, loaded.version = "ensemble", "saved_models"
        return loaded
    if kind != "semantiguard":
        raise RuntimeError(f"AEGIS_DETECTOR must be 'semantiguard' or 'ensemble', not {kind!r}")
    try:
        from .semantic_predictor import SemanticPredictor
        return SemanticPredictor(manifest.MODEL_DIR)
    except Exception as error:
        raise RuntimeError(f"SQL-SemantiGuard cannot load from {manifest.MODEL_DIR}: {error}. Put the model there "
                           "(AEGIS_MODEL_DIR) or set AEGIS_DETECTOR=ensemble to run the older one.") from error


SEND_TIMEOUT = 5.0  # seconds one live-feed socket may take to accept a message


class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    def connect(self, websocket: WebSocket):
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: str):
        for connection in self.active_connections.copy():
            try:
                await asyncio.wait_for(connection.send_text(message), SEND_TIMEOUT)
            except Exception:  # gone, or not reading: it must not hold up the others or the purge
                log.warning("live-feed socket dropped", exc_info=True)
                self.disconnect(connection)
                try:
                    await asyncio.wait_for(connection.close(), SEND_TIMEOUT)  # so the dashboard reconnects
                except Exception:
                    pass


manager = ConnectionManager()


async def stream_decisions():
    """Push every new row, whether the API or the proxy wrote it, to the connected dashboards."""
    last = purged = None
    while True:
        if purged != datetime.date.today():  # rows expire while the API stays up, with or without a proxy
            purged = datetime.date.today()
            try:
                await asyncio.to_thread(store.purge)
            except Exception:
                log.warning("could not purge old decisions", exc_info=True)
        try:
            newest = await asyncio.to_thread(store.latest, 1)
            top = newest[0]["id"] if newest else 0
            if last is None:
                last = top
            elif top < last:  # a log made before ids were kept unique starts again once all of it has expired
                last = 0
            for row in await asyncio.to_thread(store.after, last):
                last = row["id"]
                await manager.broadcast(json.dumps(row))
        except Exception:
            log.warning("cannot read the decision log", exc_info=True)
        await asyncio.sleep(1)


@app.on_event("startup")
async def startup_event():
    global predictor, store
    predictor = load_predictor(os.getenv("AEGIS_DETECTOR", "semantiguard"))
    store = events.Store(DATABASE_URL, RETENTION_DAYS)
    app.state.stream = asyncio.create_task(stream_decisions())
    print(f"Detector: {predictor.name} (model {predictor.version})")


@app.websocket("/ws/alerts")
async def websocket_endpoint(websocket: WebSocket):
    """The token is the first message: a URL would put it in access logs."""
    await websocket.accept()
    try:
        token = await asyncio.wait_for(websocket.receive_text(), TOKEN_WAIT)
    except WebSocketDisconnect:
        return
    except (asyncio.TimeoutError, KeyError):  # silent, or not a text message
        token = None
    if verify_token(token) is None:
        await websocket.close(code=1008)
        return
    manager.connect(websocket)

    async def read_until_gone():
        while True:
            await websocket.receive_text()

    try:  # the feed ends with the token that opened it
        await asyncio.wait_for(read_until_gone(), max(token_expiry(token) - time.time(), 0))
    except WebSocketDisconnect:
        pass
    except asyncio.TimeoutError:
        manager.disconnect(websocket)
        await websocket.close(code=1008)
    finally:
        manager.disconnect(websocket)


class QueryRequest(BaseModel):
    query: str
    source_ip: Optional[str] = Field(None, max_length=64)  # default: the caller's own address
    endpoint: str = Field("/login", max_length=256)


class QueryResponse(BaseModel):
    id: Optional[int]  # null: the verdict stands, but it could not be written to the decision log
    prediction: int
    confidence: float
    risk_level: str
    individual_probabilities: Dict[str, float]
    attack_type: str = "Normal"
    keywords: List[str] = []
    consensus_data: Dict[str, float] = {}
    decided_by: str
    model_version: str
    latency_ms: float


class Token(BaseModel):
    access_token: str
    token_type: str


@app.post("/token", response_model=Token)
def login_for_access_token(request: Request, form_data: OAuth2PasswordRequestForm = Depends()):
    client, now = request.client.host if request.client else "unknown", time.time()
    recent = [t for t in failed_logins.get(client, []) if now - t < FAILED_LOGIN_WINDOW]
    if len(recent) >= MAX_FAILED_LOGINS:  # before bcrypt: guessing must not tie up the workers
        raise HTTPException(status_code=429, detail="Too many failed logins. Try again in a minute.")
    if len(failed_logins) >= MAX_RATE_LIMIT_ENTRIES:
        failed_logins.clear()  # ponytail: coarse cap; a shared store is needed for several workers anyway
    failed_logins[client] = recent + [now]  # counted before the check, so parallel guesses count too
    user = authenticate_user(form_data.username, form_data.password)
    if user:
        failed_logins.pop(client, None)
    else:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect username or password",
                            headers={"WWW-Authenticate": "Bearer"})
    token = create_access_token(data={"sub": user["username"]},
                                expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    return {"access_token": token, "token_type": "bearer"}


def _prune_rate_history(now: float) -> None:
    if len(request_history) <= MAX_RATE_LIMIT_ENTRIES:
        return
    cutoff = now - max(RATE_LIMIT_SECONDS * 2.0, 60.0)
    for ip in [ip for ip, ts in list(request_history.items()) if ts < cutoff]:
        request_history.pop(ip, None)


@app.post("/predict", response_model=QueryResponse)
def predict(req: QueryRequest, request: Request, current_user: dict = Depends(get_current_user)):
    # Rate limit keyed on the actual client address, not the spoofable req.source_ip
    now = time.time()
    _prune_rate_history(now)
    client_key = request.client.host if request.client else current_user["username"]
    if now - request_history.get(client_key, 0) < RATE_LIMIT_SECONDS:
        raise HTTPException(status_code=429, detail="Too many requests. Rate limit active for security.")
    request_history[client_key] = now
    try:  # JSON can carry half of a character, which neither the model nor the log can hold
        f"{req.query}{req.endpoint}{req.source_ip}".encode("utf-8")
    except UnicodeEncodeError:
        raise HTTPException(status_code=422, detail="The text is not valid Unicode.")
    if len(req.query) > MAX_PAYLOAD_SIZE:
        raise HTTPException(status_code=413, detail="Payload too large. Potential Denial of Service attempt.")
    if not predictor:
        raise HTTPException(status_code=503, detail="Model predictor not initialized.")

    start = time.perf_counter()
    decided_by = "model"
    rules = StructuralIntegrityCheck.validate(req.query) if predictor.name == "ensemble" else None
    if rules and rules["is_high_risk"]:
        decided_by = "rules"
        result = {"prediction": 1, "confidence": 1.0, "risk_level": "High", "individual_probabilities": {},
                  "attack_type": f"Heuristic Block: {rules['reasons'][0]}", "keywords": rules["reasons"],
                  "consensus_data": {}}  # no model ran, so there are no model scores to show
    else:
        with model_lock:
            if rules is None:
                result = predictor.predict(req.query, endpoint=req.endpoint)
            else:
                result = predictor.predict(req.query)
        if rules and rules["reasons"]:
            result["keywords"].extend(rules["reasons"])
    latency = 1000 * (time.perf_counter() - start)

    attack = result["prediction"]
    record = dict(
        source="api", query=req.query, verdict=attack, blocked=bool(attack), decided_by=decided_by, mode="block",
        probability=result["confidence"] if attack else 1 - result["confidence"], confidence=result["confidence"],
        risk_level=result["risk_level"], attack_type=result.get("attack_type", "Normal"), endpoint=req.endpoint,
        source_ip=req.source_ip or client_key, model_version=predictor.version, latency_ms=latency)
    try:
        [row_id] = store.write([record])
    except SQLAlchemyError:  # the caller asked for a verdict; a log that is locked or full must not withhold it
        log.error("decision not recorded", exc_info=True)
        row_id = None
    return {**result, "id": row_id, "decided_by": decided_by, "model_version": predictor.version,
            "latency_ms": latency}


@app.get("/logs")
def get_logs(limit: int = 100, verdict: Optional[int] = None, source: Optional[str] = None,
             current_user: dict = Depends(get_current_user)):
    return store.latest(max(1, min(limit, 500)), verdict, source)


@app.get("/decision")
def get_decision(id: int = Query(..., ge=0, le=2**63 - 1), current_user: dict = Depends(get_current_user)):
    row = store.get(id)
    if row is None:
        raise HTTPException(status_code=404, detail="No such decision")
    return row


@app.post("/logs/review")
def review_decision(id: int, mark: Optional[str] = None, current_user: dict = Depends(get_current_user)):
    """Queue a decision for a person ('false_positive'), or clear the mark. It never changes what is allowed."""
    if mark not in events.REVIEWS:
        raise HTTPException(status_code=422, detail=f"mark must be one of {events.REVIEWS}")
    if not store.review(id, mark):
        raise HTTPException(status_code=404, detail="No such decision")
    return {"id": id, "review": mark}


@app.get("/endpoints")
def endpoints(current_user: dict = Depends(get_current_user)):
    """Endpoint names the detector has behaviour profiles for; any other name is scored as unknown."""
    return getattr(predictor, "endpoints", [])


@app.get("/healthz")
def healthz():
    try:
        store.latest(1)
    except Exception:
        raise HTTPException(status_code=503, detail="decision log unavailable")
    if not predictor:
        raise HTTPException(status_code=503, detail="no detector loaded")
    return {"status": "ok", "detector": predictor.name, "model_version": predictor.version}


class Dashboard(StaticFiles):
    """The Sentinel Aegis site served directly as the frontend."""

    PAGES = re.compile(r"/(api-docs|privacy-policy|terms-of-service)(\.html)?|/")
    NOT_PAGES = {"token", "predict", "logs", "decision", "endpoints", "healthz", "ws", "docs", "redoc", "openapi.json", "assets"}

    async def get_response(self, path, scope):
        # a page's links are relative, so "/api-docs/" must become "/api-docs" in the browser too
        page = scope["path"].rstrip("/")
        if page != scope["path"] and self.PAGES.fullmatch(page):
            query = scope.get("query_string", b"").decode("latin-1")
            return RedirectResponse(page + ("?" + query if query else ""))
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as error:
            url = scope["path"].rstrip("/") or "/"  # not `path`, which has backslashes on Windows
            parts = url.split("/")
            if error.status_code == 404 and url in ("/api-docs", "/privacy-policy", "/terms-of-service"):
                candidate = os.path.join(self.directory, url.lstrip("/") + ".html")
                if os.path.isfile(candidate):
                    return FileResponse(candidate, status_code=200)
            if (error.status_code != 404 or parts[1] in self.NOT_PAGES or "." in parts[-1]
                    or "text/html" not in Headers(scope=scope).get("accept", "")):
                raise
            if self.PAGES.fullmatch(url):
                return FileResponse(os.path.join(self.directory, "index.html"))
            return FileResponse(os.path.join(self.directory, "not-found.html"), status_code=404)


class Console(StaticFiles):
    """The built operator console (frontend-simple). It routes in the browser, so each of its pages is index.html."""

    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as error:
            name = scope["path"].rsplit("/", 1)[-1]  # a missing file stays a 404, never a page
            if error.status_code != 404 or "." in name or "text/html" not in Headers(scope=scope).get("accept", ""):
                raise
            return FileResponse(os.path.join(self.directory, "index.html"))


# the console lives under /app/ (the `base` in vite.config.js), beside the site; must stay above the "/" mount
_console = os.getenv("DASHBOARD_DIR", os.path.join(manifest.ROOT, "frontend-simple", "dist"))
if os.path.isfile(os.path.join(_console, "index.html")):
    app.add_api_route("/app", lambda: RedirectResponse("/app/"), include_in_schema=False)
    app.mount("/app", Console(directory=_console, html=True), name="console")

# serve sentinel-aegis directly by default (STATIC_DIR env var can override); must stay below API routes
_static = os.getenv("STATIC_DIR", os.path.join(manifest.ROOT, "sentinel-aegis"))
if os.path.isdir(_static):
    app.mount("/", Dashboard(directory=_static, html=True), name="dashboard")
