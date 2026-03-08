import asyncio
import hashlib
import json
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
import httpx
import websockets

from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, Response
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import delete, func, inspect, or_, select, text
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError

from app.core.security import create_access_token, get_password_hash, verify_password
from app.database import SessionLocal, engine, get_db
from app.models import (
    AuditLog,
    Base,
    CloudInstance,
    HostNode,
    InstanceAllocation,
    InstanceQueue,
    InstanceStatus,
    LoginEvent,
    QueueRequestType,
    QueueStatus,
    RemoteAccessToken,
    RemoteSessionAudit,
    SystemImage,
    User,
    UserRole,
)
from app.schemas import (
    AcademicRecommendationResponse,
    AuditLogsResponse,
    AuditIntegrityResponse,
    AuditSummaryResponse,
    RemoteSessionAuditListResponse,
    AuditRiskResponse,
    LoginAnomalyResponse,
    CloudInstanceCreate,
    InstanceCreatePrecheckResponse,
    InstanceCreationProgressResponse,
    InstanceCreationStep,
    InstanceCreateResultResponse,
    InstanceMetricRead,
    CloudInstanceRead,
    HealthResponse,
    HostNodeRead,
    ImageProfileItem,
    InstanceConnectResponse,
    MessageResponse,
    QueueItemRead,
    RecommendationResponse,
    ExperimentSummaryResponse,
    SchedulerDispatchResponse,
    SystemImageCreate,
    SystemImageRead,
    Token,
    UserCreate,
    UserRead,
)
from app.services.runtime import (
    delete_runtime,
    get_profile_meta,
    get_runtime_metrics,
    is_container_not_found_error,
    list_runtime_profiles,
    normalize_profile_key,
    provision_runtime,
    start_runtime,
    stop_runtime,
    wait_remote_desktop_ready,
)
from app.services.decision_engine import detect_audit_anomalies, recommend_instance_plans
from app.services.decision_engine import recommend_instance_plans_ewm_topsis
from app.services.scheduler import (
    estimate_capacity,
    ensure_default_node,
    enqueue_request,
    list_pending_queue,
    mark_queue_failed,
    mark_queue_scheduled,
    move_expired_to_dead_letter,
    recommend_fit_specs,
    release_allocation,
    try_allocate_instance,
)

app = FastAPI(title="CloudHub API", version="1.1.0")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

PRESET_IMAGES: list[dict[str, object]] = [
    {
        "name": "Ubuntu Desktop 22.04",
        "docker_image_tag": "accetto/ubuntu-vnc-xfce-g3",
        "description": "Ubuntu XFCE desktop with browser-based noVNC",
        "default_cpu": 2,
        "default_ram": 4096,
    },
    {
        "name": "Fedora Workstation",
        "docker_image_tag": "accetto/fedora-vnc-xfce-g3",
        "description": "Fedora XFCE desktop with browser-based noVNC",
        "default_cpu": 2,
        "default_ram": 4096,
    },
    {
        "name": "Debian Desktop",
        "docker_image_tag": "accetto/debian-vnc-xfce-g3",
        "description": "Debian XFCE desktop with browser-based noVNC",
        "default_cpu": 2,
        "default_ram": 4096,
    },
    {
        "name": "Webtop Ubuntu XFCE",
        "docker_image_tag": "lscr.io/linuxserver/webtop:ubuntu-xfce",
        "description": "Ubuntu XFCE desktop with browser-based remote UI (webtop)",
        "default_cpu": 2,
        "default_ram": 4096,
    },
    {
        "name": "Webtop Debian XFCE",
        "docker_image_tag": "lscr.io/linuxserver/webtop:debian-xfce",
        "description": "Debian XFCE desktop with browser-based remote UI (webtop)",
        "default_cpu": 2,
        "default_ram": 4096,
    },
    {
        "name": "Webtop Fedora XFCE",
        "docker_image_tag": "lscr.io/linuxserver/webtop:fedora-xfce",
        "description": "Fedora XFCE desktop with browser-based remote UI (webtop)",
        "default_cpu": 1,
        "default_ram": 4096,
    },
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


AUTO_DISPATCH_INTERVAL_SEC = 5
DB_STARTUP_RETRY_SECONDS = int(os.getenv("DB_STARTUP_RETRY_SECONDS", "45"))
DB_STARTUP_RETRY_INTERVAL = float(os.getenv("DB_STARTUP_RETRY_INTERVAL", "2"))


def _wait_for_database_ready() -> None:
    """Wait for DB server (e.g. MySQL container) before running DDL on startup."""
    deadline = time.time() + max(DB_STARTUP_RETRY_SECONDS, 1)
    last_error: Exception | None = None
    while time.time() < deadline:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except OperationalError as exc:
            last_error = exc
            time.sleep(max(DB_STARTUP_RETRY_INTERVAL, 0.5))
    if last_error is not None:
        raise last_error


def _ensure_schema_compatibility() -> None:
    """Lightweight compatibility migration for existing dev databases."""
    inspector = inspect(engine)
    table_names = inspector.get_table_names()
    if "instance_queue" not in inspector.get_table_names():
        # Keep running; other lightweight migrations below may still apply.
        pass

    with engine.begin() as conn:
        if "instance_queue" in table_names:
            existing_cols = {c["name"] for c in inspector.get_columns("instance_queue")}
            alter_sql: list[str] = []
            if "attempts" not in existing_cols:
                alter_sql.append("ALTER TABLE instance_queue ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0")
            if "max_retries" not in existing_cols:
                alter_sql.append("ALTER TABLE instance_queue ADD COLUMN max_retries INTEGER NOT NULL DEFAULT 3")
            if "last_error" not in existing_cols:
                alter_sql.append("ALTER TABLE instance_queue ADD COLUMN last_error TEXT NULL")
            if "next_retry_at" not in existing_cols:
                alter_sql.append("ALTER TABLE instance_queue ADD COLUMN next_retry_at DATETIME NULL")
            if "expires_at" not in existing_cols:
                alter_sql.append("ALTER TABLE instance_queue ADD COLUMN expires_at DATETIME NULL")

            for stmt in alter_sql:
                conn.execute(text(stmt))

            # Expand legacy MySQL enum definition to include dead_letter state.
            if engine.dialect.name.startswith("mysql"):
                # Normalize legacy uppercase values before enum modify.
                conn.execute(text("UPDATE instance_queue SET status='pending' WHERE status='PENDING'"))
                conn.execute(text("UPDATE instance_queue SET status='scheduled' WHERE status='SCHEDULED'"))
                conn.execute(text("UPDATE instance_queue SET status='failed' WHERE status='FAILED'"))
                conn.execute(
                    text(
                        "UPDATE instance_queue SET status='dead_letter' "
                        "WHERE status IN ('DEAD_LETTER','deadletter')"
                    )
                )
                conn.execute(text("UPDATE instance_queue SET request_type='create' WHERE request_type='CREATE'"))
                conn.execute(text("UPDATE instance_queue SET request_type='start' WHERE request_type='START'"))
                conn.execute(text("UPDATE instance_queue SET request_type='stop' WHERE request_type='STOP'"))
                conn.execute(text("UPDATE instance_queue SET request_type='reboot' WHERE request_type='REBOOT'"))
                conn.execute(
                    text(
                        "ALTER TABLE instance_queue "
                        "MODIFY COLUMN status ENUM('pending','scheduled','failed','dead_letter') "
                        "NOT NULL DEFAULT 'pending'"
                    )
                )
                conn.execute(
                    text(
                        "ALTER TABLE instance_queue "
                        "MODIFY COLUMN request_type ENUM('create','start','stop','reboot') "
                        "NOT NULL DEFAULT 'create'"
                    )
                )

        if "audit_logs" in table_names:
            audit_cols = {c["name"] for c in inspector.get_columns("audit_logs")}
            audit_alter_sql: list[str] = []
            if "ip_address" not in audit_cols:
                audit_alter_sql.append("ALTER TABLE audit_logs ADD COLUMN ip_address VARCHAR(45) NULL")
            if "user_agent" not in audit_cols:
                audit_alter_sql.append("ALTER TABLE audit_logs ADD COLUMN user_agent VARCHAR(255) NULL")
            if "prev_hash" not in audit_cols:
                audit_alter_sql.append("ALTER TABLE audit_logs ADD COLUMN prev_hash VARCHAR(64) NULL")
            if "event_hash" not in audit_cols:
                audit_alter_sql.append("ALTER TABLE audit_logs ADD COLUMN event_hash VARCHAR(64) NULL")
            for stmt in audit_alter_sql:
                conn.execute(text(stmt))

        if "users" in table_names:
            # Normalize legacy enum values to lowercase to match current ORM value mapping.
            if engine.dialect.name.startswith("mysql"):
                conn.execute(text("UPDATE users SET role='user' WHERE role='USER'"))
                conn.execute(text("UPDATE users SET role='admin' WHERE role='ADMIN'"))
                conn.execute(
                    text(
                        "ALTER TABLE users "
                        "MODIFY COLUMN role ENUM('admin','user') NOT NULL DEFAULT 'user'"
                    )
                )
        if "cloud_instances" in table_names:
            cloud_cols = {c["name"] for c in inspector.get_columns("cloud_instances")}
            if "profile_key" not in cloud_cols:
                conn.execute(
                    text(
                        "ALTER TABLE cloud_instances "
                        "ADD COLUMN profile_key VARCHAR(64) NOT NULL DEFAULT 'desktop_standard'"
                    )
                )
            if engine.dialect.name.startswith("mysql"):
                conn.execute(text("UPDATE cloud_instances SET status='provisioning' WHERE status='PROVISIONING'"))
                conn.execute(text("UPDATE cloud_instances SET status='running' WHERE status='RUNNING'"))
                conn.execute(text("UPDATE cloud_instances SET status='stopped' WHERE status='STOPPED'"))
                conn.execute(
                    text(
                        "ALTER TABLE cloud_instances "
                        "MODIFY COLUMN status ENUM('running','stopped','provisioning') "
                        "NOT NULL DEFAULT 'provisioning'"
                    )
                )

        if "remote_access_tokens" in table_names:
            token_cols = {c["name"] for c in inspector.get_columns("remote_access_tokens")}
            token_alter_sql: list[str] = []
            if "bound_ip" not in token_cols:
                token_alter_sql.append("ALTER TABLE remote_access_tokens ADD COLUMN bound_ip VARCHAR(45) NULL")
            if "issued_user_agent" not in token_cols:
                token_alter_sql.append("ALTER TABLE remote_access_tokens ADD COLUMN issued_user_agent VARCHAR(255) NULL")
            if "ip_bound" not in token_cols:
                token_alter_sql.append("ALTER TABLE remote_access_tokens ADD COLUMN ip_bound INTEGER NOT NULL DEFAULT 0")
            for stmt in token_alter_sql:
                conn.execute(text(stmt))

        if "remote_session_audits" in table_names:
            remote_cols = {c["name"] for c in inspector.get_columns("remote_session_audits")}
            remote_alter_sql: list[str] = []
            if "source_ip" not in remote_cols:
                remote_alter_sql.append("ALTER TABLE remote_session_audits ADD COLUMN source_ip VARCHAR(45) NULL")
            if "login_source" not in remote_cols:
                remote_alter_sql.append("ALTER TABLE remote_session_audits ADD COLUMN login_source VARCHAR(100) NULL")
            if "user_agent" not in remote_cols:
                remote_alter_sql.append("ALTER TABLE remote_session_audits ADD COLUMN user_agent VARCHAR(255) NULL")
            if "opened_at" not in remote_cols:
                remote_alter_sql.append("ALTER TABLE remote_session_audits ADD COLUMN opened_at DATETIME NULL")
            if "closed_at" not in remote_cols:
                remote_alter_sql.append("ALTER TABLE remote_session_audits ADD COLUMN closed_at DATETIME NULL")
            if "duration_seconds" not in remote_cols:
                remote_alter_sql.append("ALTER TABLE remote_session_audits ADD COLUMN duration_seconds INTEGER NULL")
            if "disconnect_reason" not in remote_cols:
                remote_alter_sql.append("ALTER TABLE remote_session_audits ADD COLUMN disconnect_reason VARCHAR(255) NULL")
            if "abnormal_terminated" not in remote_cols:
                remote_alter_sql.append("ALTER TABLE remote_session_audits ADD COLUMN abnormal_terminated INTEGER NOT NULL DEFAULT 0")
            for stmt in remote_alter_sql:
                conn.execute(text(stmt))
        else:
            RemoteSessionAudit.__table__.create(bind=conn, checkfirst=True)

        if "login_events" not in table_names:
            LoginEvent.__table__.create(bind=conn, checkfirst=True)


async def _scheduler_loop() -> None:
    while True:
        try:
            db = SessionLocal()
            try:
                _process_scheduler_queue(db, limit=20)
            finally:
                db.close()
        except Exception:
            # Keep scheduler loop alive even if one dispatch cycle fails.
            pass
        await asyncio.sleep(AUTO_DISPATCH_INTERVAL_SEC)


@app.on_event("startup")
async def on_startup() -> None:
    _wait_for_database_ready()
    Base.metadata.create_all(bind=engine)
    _ensure_schema_compatibility()
    db = SessionLocal()
    try:
        ensure_default_node(db)
    finally:
        db.close()
    app.state.scheduler_task = asyncio.create_task(_scheduler_loop())


@app.on_event("shutdown")
async def on_shutdown() -> None:
    task = getattr(app.state, "scheduler_task", None)
    if task:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


def _auth_exception() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid authentication credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    from app.core.security import decode_access_token

    payload = decode_access_token(token)
    if not payload:
        raise _auth_exception()

    user_id = payload.get("sub")
    if not user_id:
        raise _auth_exception()
    try:
        user = db.get(User, int(user_id))
    except (TypeError, ValueError):
        raise _auth_exception() from None
    if not user:
        raise _auth_exception()
    return user


def get_current_admin_user(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Admin privileges required")
    return current_user


def _build_audit_hash(
    prev_hash: str,
    user_id: int,
    action: str,
    target_id: int,
    timestamp: datetime,
    ip_address: str,
    user_agent: str,
) -> str:
    payload = {
        "prev_hash": prev_hash,
        "user_id": user_id,
        "action": action,
        "target_id": target_id,
        "timestamp": timestamp.isoformat(),
        "ip_address": ip_address,
        "user_agent": user_agent[:255],
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _write_audit(
    db: Session,
    user_id: int,
    action: str,
    target_id: int,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> None:
    last = db.execute(select(AuditLog).order_by(AuditLog.id.desc()).limit(1)).scalar_one_or_none()
    prev_hash = str(last.event_hash or "") if last else ""
    now_ts = datetime.now(timezone.utc)
    ip = (ip_address or "")[:45]
    ua = (user_agent or "")[:255]
    event_hash = _build_audit_hash(prev_hash, user_id, action, target_id, now_ts, ip, ua)
    db.add(
        AuditLog(
            user_id=user_id,
            action=action,
            target_id=target_id,
            ip_address=ip or None,
            user_agent=ua or None,
            prev_hash=prev_hash or None,
            event_hash=event_hash,
            timestamp=now_ts,
        )
    )


def _extract_client_ip(headers: dict[str, str], fallback: str | None = None) -> str | None:
    forwarded = str(headers.get("x-forwarded-for", "")).strip()
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first[:45]
    real_ip = str(headers.get("x-real-ip", "")).strip()
    if real_ip:
        return real_ip[:45]
    if fallback:
        return str(fallback).strip()[:45] or None
    return None


def _request_client_ip(request: Request) -> str | None:
    fallback = request.client.host if request.client else None
    return _extract_client_ip(dict(request.headers), fallback=fallback)


def _websocket_client_ip(websocket: WebSocket) -> str | None:
    headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in websocket.headers.raw}
    fallback = websocket.client.host if websocket.client else None
    return _extract_client_ip(headers, fallback=fallback)


def _request_user_agent(request: Request) -> str | None:
    ua = str(request.headers.get("user-agent", "")).strip()
    return ua[:255] if ua else None


def _request_login_source(request: Request) -> str | None:
    origin = str(request.headers.get("origin", "")).strip()
    referer = str(request.headers.get("referer", "")).strip()
    for candidate in (origin, referer):
        if not candidate:
            continue
        try:
            host = urlparse(candidate).netloc or candidate
        except Exception:
            host = candidate
        host = str(host).strip()
        if host:
            return host[:100]
    ip = _request_client_ip(request)
    if ip:
        return f"ip:{ip}"[:100]
    return "unknown"

def _close_remote_session_audit(
    session_audit_id: int,
    reason: str,
    abnormal_terminated: bool,
) -> None:
    db = SessionLocal()
    try:
        row = db.get(RemoteSessionAudit, int(session_audit_id))
        if not row or row.closed_at is not None:
            return
        now_ts = datetime.now(timezone.utc)
        opened_at = row.opened_at
        if opened_at.tzinfo is None:
            opened_at = opened_at.replace(tzinfo=timezone.utc)
        duration = max(int((now_ts - opened_at).total_seconds()), 0)
        row.closed_at = now_ts
        row.duration_seconds = duration
        row.disconnect_reason = str(reason or "unknown")[:255]
        row.abnormal_terminated = 1 if abnormal_terminated else 0
        db.add(row)
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()


def _finalize_gateway_session(session_id: str, reason: str, abnormal_terminated: bool) -> None:
    data = REMOTE_GATEWAY_SESSIONS.pop(session_id, None)
    if not data:
        return
    audit_id = data.get("session_audit_id")
    if audit_id is None:
        return
    try:
        _close_remote_session_audit(int(audit_id), reason=reason, abnormal_terminated=abnormal_terminated)
    except Exception:
        pass


def _audit_remote_session_open(
    gateway_session_id: str,
    token_id: int,
    user_id: int,
    instance_id: int,
    source_ip: str | None,
    user_agent: str | None,
    opened_at: datetime,
) -> int | None:
    db = SessionLocal()
    try:
        record = RemoteSessionAudit(
            session_id=gateway_session_id,
            token_id=token_id,
            user_id=user_id,
            instance_id=instance_id,
            source_ip=(source_ip or "")[:45] or None,
            user_agent=(user_agent or "")[:255] or None,
            opened_at=opened_at,
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return int(record.id)
    except Exception:
        db.rollback()
        return None
    finally:
        db.close()

def _audit_category(action: str) -> str:
    upper = str(action or "").upper()
    if (
        "INSTANCE" in upper
        or "DESKTOP" in upper
        or "OPEN_REMOTE" in upper
        or "REBOOT" in upper
    ):
        return "instance"
    if "IMAGE" in upper:
        return "image"
    if "REGISTER" in upper or "LOGIN" in upper or "AUTH" in upper:
        return "auth"
    if "SYSTEM" in upper or "SCHEDULER" in upper or "QUEUE" in upper:
        return "system"
    return "other"


def _audit_severity(action: str) -> str:
    upper = str(action or "").upper()
    if any(k in upper for k in ("DELETE", "FAILED", "DEAD_LETTER", "RECOVERY", "ERROR")):
        return "high"
    if any(k in upper for k in ("CREATE", "START", "STOP", "REBOOT", "DISPATCH", "OPEN_REMOTE")):
        return "medium"
    return "low"


def _category_sql_condition(category: str):
    inst_cond = or_(
        AuditLog.action.ilike("%INSTANCE%"),
        AuditLog.action.ilike("%DESKTOP%"),
        AuditLog.action.ilike("%OPEN_REMOTE%"),
        AuditLog.action.ilike("%REBOOT%"),
    )
    image_cond = AuditLog.action.ilike("%IMAGE%")
    auth_cond = or_(
        AuditLog.action.ilike("%REGISTER%"),
        AuditLog.action.ilike("%LOGIN%"),
        AuditLog.action.ilike("%AUTH%"),
    )
    system_cond = or_(
        AuditLog.action.ilike("%SYSTEM%"),
        AuditLog.action.ilike("%SCHEDULER%"),
        AuditLog.action.ilike("%QUEUE%"),
    )

    if category == "instance":
        return inst_cond
    if category == "image":
        return image_cond
    if category == "auth":
        return auth_cond
    if category == "system":
        return system_cond
    if category == "other":
        return ~or_(inst_cond, image_cond, auth_cond, system_cond)
    return None


def _severity_sql_condition(severity: str):
    if severity == "high":
        return or_(
            AuditLog.action.ilike("%DELETE%"),
            AuditLog.action.ilike("%FAILED%"),
            AuditLog.action.ilike("%DEAD_LETTER%"),
            AuditLog.action.ilike("%RECOVERY%"),
            AuditLog.action.ilike("%ERROR%"),
        )
    if severity == "medium":
        return or_(
            AuditLog.action.ilike("%CREATE%"),
            AuditLog.action.ilike("%START%"),
            AuditLog.action.ilike("%STOP%"),
            AuditLog.action.ilike("%REBOOT%"),
            AuditLog.action.ilike("%DISPATCH%"),
            AuditLog.action.ilike("%OPEN_REMOTE%"),
        )
    if severity == "low":
        return ~or_(
            AuditLog.action.ilike("%DELETE%"),
            AuditLog.action.ilike("%FAILED%"),
            AuditLog.action.ilike("%DEAD_LETTER%"),
            AuditLog.action.ilike("%RECOVERY%"),
            AuditLog.action.ilike("%ERROR%"),
            AuditLog.action.ilike("%CREATE%"),
            AuditLog.action.ilike("%START%"),
            AuditLog.action.ilike("%STOP%"),
            AuditLog.action.ilike("%REBOOT%"),
            AuditLog.action.ilike("%DISPATCH%"),
            AuditLog.action.ilike("%OPEN_REMOTE%"),
        )
    return None


def _process_scheduler_queue(db: Session, limit: int = 10) -> tuple[int, int, int]:
    move_expired_to_dead_letter(db)
    pending = list_pending_queue(db, limit=limit)
    if not pending:
        return 0, 0, 0

    processed = 0
    scheduled = 0
    failed = 0

    for item in pending:
        instance = db.get(CloudInstance, item.instance_id)
        if not instance:
            mark_queue_failed(db, item, "Instance not found")
            processed += 1
            failed += 1
            continue

        ok, reason = try_allocate_instance(db, instance)
        if not ok:
            continue

        try:
            if item.request_type == QueueRequestType.CREATE:
                image = db.get(SystemImage, instance.image_id)
                if not image:
                    release_allocation(db, instance.id)
                    mark_queue_failed(db, item, "System image not found")
                    processed += 1
                    failed += 1
                    continue
                provision_runtime(instance, image)
                # Provision path only needs temporary capacity.
                release_allocation(db, instance.id)
            else:
                start_runtime(instance)

            db.add(instance)
            mark_queue_scheduled(db, item, reason)
            _write_audit(db, item.user_id, "QUEUE_DISPATCHED", instance.id)
            processed += 1
            scheduled += 1
        except RuntimeError as exc:
            release_allocation(db, instance.id)
            mark_queue_failed(db, item, str(exc))
            processed += 1
            failed += 1

    db.commit()
    return processed, scheduled, failed


def _resolve_login_credentials(payload: dict[str, object] | None) -> tuple[str, str]:
    data = payload or {}
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    if not username or not password:
        raise HTTPException(
            status_code=422,
            detail="Missing login credentials: username and password are required.",
        )
    return username, password


def _write_login_event(
    db: Session,
    username: str,
    success: bool,
    user_id: int | None,
    ip_address: str | None,
    user_agent: str | None,
    reason: str | None = None,
) -> None:
    db.add(
        LoginEvent(
            username=username[:50],
            user_id=user_id,
            success=1 if success else 0,
            ip_address=(ip_address or "")[:45] or None,
            user_agent=(user_agent or "")[:255] or None,
            reason=(reason or "")[:200] or None,
        )
    )


@app.get("/", response_model=MessageResponse)
def read_root() -> MessageResponse:
    return MessageResponse(message="Welcome to CloudHub API")


@app.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    return HealthResponse(status="ok", service="cloudhub-backend")


@app.post("/auth/register", response_model=UserRead, status_code=201)
def register(payload: UserCreate, request: Request, db: Session = Depends(get_db)) -> User:
    existing = db.execute(
        select(User).where(or_(User.username == payload.username, User.email == payload.email))
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=400, detail="Username or email already exists")

    try:
        hashed_password = get_password_hash(payload.password)
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail="Password hashing failed. Check bcrypt/passlib runtime versions.",
        ) from exc

    user = User(
        username=payload.username,
        email=payload.email,
        hashed_password=hashed_password,
        role=UserRole.USER,
    )
    try:
        db.add(user)
        db.commit()
        db.refresh(user)
        _write_audit(
            db,
            user.id,
            "REGISTER",
            user.id,
            ip_address=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Database write failed during registration.",
        ) from exc
    return user


@app.post("/auth/login", response_model=Token)
async def login(request: Request, db: Session = Depends(get_db)) -> Token:
    payload: dict[str, object] = {}
    content_type = request.headers.get("content-type", "").lower()
    if "application/x-www-form-urlencoded" in content_type or "multipart/form-data" in content_type:
        form = await request.form()
        payload = {"username": form.get("username"), "password": form.get("password")}
    else:
        try:
            parsed = await request.json()
            if isinstance(parsed, dict):
                payload = parsed
        except Exception:
            payload = {}

    login_username, login_password = _resolve_login_credentials(payload)
    login_ip = request.client.host if request.client else None
    login_ua = request.headers.get("user-agent")
    # Read login candidate via raw SQL first to avoid enum parse crash on legacy role values.
    user_row = db.execute(
        text(
            "SELECT id, username, hashed_password, role "
            "FROM users WHERE username = :username LIMIT 1"
        ),
        {"username": login_username},
    ).mappings().first()
    user = db.get(User, int(user_row["id"])) if user_row else None
    if user_row and (not user or str(user_row.get("role", "")).upper() in ("USER", "ADMIN")):
        # Best-effort normalization for legacy rows in running environments before restart.
        raw_role = str(user_row.get("role", "")).upper()
        if raw_role == "USER":
            db.execute(text("UPDATE users SET role='user' WHERE id=:id"), {"id": int(user_row["id"])})
            db.commit()
            user = db.get(User, int(user_row["id"]))
        elif raw_role == "ADMIN":
            db.execute(text("UPDATE users SET role='admin' WHERE id=:id"), {"id": int(user_row["id"])})
            db.commit()
            user = db.get(User, int(user_row["id"]))
    hashed_from_raw = str(user_row["hashed_password"]) if user_row else ""
    role_from_raw = str(user_row["role"]) if user_row else ""
    role_normalized = role_from_raw.lower() if role_from_raw else "user"

    valid_password = False
    if user:
        valid_password = verify_password(login_password, user.hashed_password)
    elif user_row:
        valid_password = verify_password(login_password, hashed_from_raw)

    if not user_row or not valid_password:
        _write_login_event(
            db=db,
            username=login_username,
            success=False,
            user_id=int(user_row["id"]) if user_row else None,
            ip_address=login_ip,
            user_agent=login_ua,
            reason="invalid_credentials",
        )
        db.commit()
        raise _auth_exception()

    _write_login_event(
        db=db,
        username=login_username,
        success=True,
        user_id=int(user_row["id"]),
        ip_address=login_ip,
        user_agent=login_ua,
    )
    _write_audit(
        db=db,
        user_id=int(user_row["id"]),
        action="LOGIN_SUCCESS",
        target_id=int(user_row["id"]),
        ip_address=login_ip,
        user_agent=login_ua,
    )
    db.commit()
    token_role = role_normalized if role_normalized in ("admin", "user") else "user"
    access_token = create_access_token(
        data={"sub": str(int(user_row["id"])), "role": token_role}
    )
    return Token(access_token=access_token)


@app.get("/auth/me", response_model=UserRead)
def get_me(current_user: User = Depends(get_current_user)) -> User:
    return current_user


@app.get("/users", response_model=list[UserRead])
def list_users(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_admin_user),
) -> list[User]:
    return db.execute(select(User).order_by(User.id.desc())).scalars().all()


@app.post("/system-images", response_model=SystemImageRead, status_code=201)
def create_system_image(
    payload: SystemImageCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_admin_user),
) -> SystemImage:
    existing = db.execute(
        select(SystemImage).where(
            or_(
                SystemImage.name == payload.name.strip(),
                SystemImage.docker_image_tag == payload.docker_image_tag.strip(),
            )
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=400, detail="Image name or docker tag already exists")

    image = SystemImage(**payload.model_dump())
    db.add(image)
    db.commit()
    db.refresh(image)
    return image


@app.post("/system-images/bootstrap", response_model=list[SystemImageRead], status_code=201)
def bootstrap_system_images(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_admin_user),
) -> list[SystemImage]:
    existing = db.execute(select(SystemImage)).scalars().all()
    by_tag = {str(img.docker_image_tag).strip().lower(): img for img in existing}
    by_name = {str(img.name).strip().lower(): img for img in existing}

    to_add: list[SystemImage] = []
    for preset in PRESET_IMAGES:
        preset_name = str(preset["name"]).strip()
        preset_tag = str(preset["docker_image_tag"]).strip()
        name_key = preset_name.lower()
        tag_key = preset_tag.lower()

        matched_by_tag = by_tag.get(tag_key)
        matched_by_name = by_name.get(name_key)
        target = matched_by_tag or matched_by_name

        if target:
            target.name = preset_name
            target.docker_image_tag = preset_tag
            target.description = preset.get("description")
            target.default_cpu = int(preset.get("default_cpu", 2))
            target.default_ram = int(preset.get("default_ram", 4096))
            continue

        created = SystemImage(**preset)
        to_add.append(created)
        by_name[name_key] = created
        by_tag[tag_key] = created

    try:
        if to_add:
            db.add_all(to_add)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Bootstrap has conflicting image names or tags. Please deduplicate existing system_images.",
        ) from exc

    return db.execute(select(SystemImage).order_by(SystemImage.id.desc())).scalars().all()


@app.get("/system-images", response_model=list[SystemImageRead])
def list_system_images(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
) -> list[SystemImage]:
    _ = current_user
    return db.execute(select(SystemImage).order_by(SystemImage.id.desc())).scalars().all()


@app.get("/system-images/profiles", response_model=list[ImageProfileItem])
def list_system_image_profiles(
    current_user: User = Depends(get_current_user),
) -> list[ImageProfileItem]:
    _ = current_user
    profiles = list_runtime_profiles()
    return [
        ImageProfileItem(
            key=str(item.get("key", "desktop_standard")),
            label=str(item.get("label", "标准桌面")),
            description=str(item.get("description", "")),
            recommended_cpu=int(item.get("recommended_cpu", 2)),
            recommended_ram=int(item.get("recommended_ram", 4096)),
        )
        for item in profiles
    ]


@app.post("/instances", response_model=CloudInstanceRead, status_code=201)
def create_instance(
    payload: CloudInstanceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CloudInstance:
    instance, _, _, _ = _create_instance_internal(payload, db, current_user)
    return instance


def _create_instance_internal(
    payload: CloudInstanceCreate, db: Session, current_user: User
) -> tuple[CloudInstance, bool, str | None, str]:
    image = db.get(SystemImage, payload.image_id)
    if not image:
        raise HTTPException(status_code=404, detail="System image not found")

    normalized_name = _normalize_instance_name(payload.name)
    dup = db.execute(
        select(CloudInstance).where(
            CloudInstance.user_id == current_user.id, CloudInstance.name == normalized_name
        )
    ).scalar_one_or_none()
    if dup:
        raise HTTPException(status_code=400, detail="Instance name already exists for this user")

    profile_key = normalize_profile_key(payload.profile_key)

    instance = CloudInstance(
        user_id=current_user.id,
        image_id=payload.image_id,
        name=normalized_name,
        profile_key=profile_key,
        status=InstanceStatus.PROVISIONING,
        cpu_limit=payload.cpu_limit,
        ram_limit=payload.ram_limit,
    )
    db.add(instance)
    db.commit()
    db.refresh(instance)

    ensure_default_node(db)
    ok, reason = try_allocate_instance(db, instance)
    auto_resized = False

    if not ok:
        auto_downscale_enabled = os.getenv("SCHEDULER_AUTO_DOWNSCALE_ON_CREATE", "true").lower() in (
            "1", "true", "yes", "on"
        )
        if auto_downscale_enabled:
            suggested_cpu, suggested_ram = recommend_fit_specs(db, instance.cpu_limit, instance.ram_limit)
            if (
                (suggested_cpu < int(instance.cpu_limit) or suggested_ram < int(instance.ram_limit))
                and suggested_cpu >= 1
                and suggested_ram >= 512
            ):
                instance.cpu_limit = int(suggested_cpu)
                instance.ram_limit = int(suggested_ram)
                db.add(instance)
                db.commit()
                db.refresh(instance)
                ok, reason = try_allocate_instance(db, instance)
                auto_resized = ok

    if not ok:
        suggested_cpu, suggested_ram = recommend_fit_specs(db, instance.cpu_limit, instance.ram_limit)
        queue_reason = reason
        if suggested_cpu >= 1 and suggested_ram >= 512 and (
            suggested_cpu != int(instance.cpu_limit) or suggested_ram != int(instance.ram_limit)
        ):
            queue_reason = f"{reason}; suggested={suggested_cpu}C/{suggested_ram}MB"

        enqueue_request(
            db=db,
            user=current_user,
            instance=instance,
            request_type=QueueRequestType.CREATE,
            reason=queue_reason,
        )
        _write_audit(db, current_user.id, "CREATE_INSTANCE_QUEUED", instance.id)
        db.commit()
        db.refresh(instance)
        return instance, True, queue_reason, "Resources are temporarily insufficient; request has been queued"

    # Persist allocation early to release DB row locks before runtime provisioning.
    db.commit()
    db.refresh(instance)

    try:
        provision_runtime(instance, image)
        # Create-time provisioning is temporary; release compute allocation after container is stopped.
        release_allocation(db, instance.id)
        db.add(instance)
        _write_audit(db, current_user.id, "CREATE_INSTANCE", instance.id)
        db.commit()
        db.refresh(instance)
    except RuntimeError as exc:
        release_allocation(db, instance.id)
        db.delete(instance)
        db.commit()
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    detail = "Instance created successfully"
    if auto_resized:
        detail = f"Instance created with auto-downscale ({instance.cpu_limit}C/{instance.ram_limit}MB)"
    return instance, False, None, detail

@app.post("/instances/create", response_model=InstanceCreateResultResponse, status_code=201)
def create_instance_verbose(
    payload: CloudInstanceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> InstanceCreateResultResponse:
    instance, queued, queue_reason, detail = _create_instance_internal(payload, db, current_user)
    return InstanceCreateResultResponse(
        instance=instance,
        queued=queued,
        queue_reason=queue_reason,
        detail=detail,
    )


@app.post("/instances/precheck", response_model=InstanceCreatePrecheckResponse)
def precheck_instance_create(
    payload: CloudInstanceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> InstanceCreatePrecheckResponse:
    return _precheck_instance_create(payload, db, current_user)


@app.get(
    "/instances/{instance_id}/creation-progress",
    response_model=InstanceCreationProgressResponse,
)
def get_instance_creation_progress(
    instance_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> InstanceCreationProgressResponse:
    instance = _get_instance_with_permission(instance_id, current_user, db)

    queue_row = db.execute(
        text(
            "SELECT id, status, reason, last_error, created_at, processed_at "
            "FROM instance_queue "
            "WHERE instance_id = :instance_id AND request_type = :request_type "
            "ORDER BY id DESC LIMIT 1"
        ),
        {"instance_id": instance.id, "request_type": QueueRequestType.CREATE.value},
    ).mappings().first()

    audits = (
        db.execute(
            select(AuditLog)
            .where(
                AuditLog.target_id == instance.id,
                AuditLog.action.in_(
                    ["CREATE_INSTANCE_QUEUED", "QUEUE_DISPATCHED", "CREATE_INSTANCE"]
                ),
            )
            .order_by(AuditLog.id.asc())
        )
        .scalars()
        .all()
    )
    ts_by_action: dict[str, datetime] = {}
    for item in audits:
        ts_by_action[item.action] = item.timestamp

    queued_ts = ts_by_action.get("CREATE_INSTANCE_QUEUED") or (queue_row["created_at"] if queue_row else None)
    dispatched_ts = ts_by_action.get("QUEUE_DISPATCHED") or (
        queue_row["processed_at"] if queue_row and str(queue_row["status"]) == QueueStatus.SCHEDULED.value else None
    )
    created_ts = ts_by_action.get("CREATE_INSTANCE")

    failed = bool(
        queue_row and str(queue_row["status"]) in (QueueStatus.FAILED.value, QueueStatus.DEAD_LETTER.value)
    )
    ready = bool(created_ts or instance.status in (InstanceStatus.RUNNING, InstanceStatus.STOPPED))

    if failed:
        current_stage = "failed"
    elif ready:
        current_stage = "ready"
    elif queue_row and str(queue_row["status"]) == QueueStatus.PENDING.value:
        current_stage = "queued"
    elif queue_row and str(queue_row["status"]) == QueueStatus.SCHEDULED.value:
        current_stage = "provisioning"
    elif instance.status == InstanceStatus.PROVISIONING:
        current_stage = "provisioning"
    else:
        current_stage = "queued"

    def _status_for(step: str) -> str:
        order = ["request", "queued", "scheduling", "provisioning", "ready"]
        idx = {k: i for i, k in enumerate(order)}
        if failed and step in ("provisioning", "ready"):
            return "failed" if step == "provisioning" else "pending"
        if step == current_stage:
            return "in_progress"
        if step in idx and current_stage in idx and idx[step] < idx[current_stage]:
            return "done"
        if step == "ready" and ready:
            return "done"
        return "pending"

    steps = [
        InstanceCreationStep(
            key="request",
            title="提交请求",
            status=_status_for("request"),
            timestamp=instance.created_at,
        ),
        InstanceCreationStep(
            key="queued",
            title="进入队列",
            status=_status_for("queued"),
            timestamp=queued_ts,
            detail=queue_row["reason"] if queue_row and str(queue_row["status"]) == QueueStatus.PENDING.value else None,
        ),
        InstanceCreationStep(
            key="scheduling",
            title="调度分配",
            status=_status_for("scheduling"),
            timestamp=dispatched_ts,
        ),
        InstanceCreationStep(
            key="provisioning",
            title="实例启动",
            status=_status_for("provisioning"),
            timestamp=dispatched_ts or created_ts,
            detail=queue_row["last_error"] if failed and queue_row else None,
        ),
        InstanceCreationStep(
            key="ready",
            title="就绪可用",
            status=_status_for("ready"),
            timestamp=created_ts,
            detail=None if ready else "等待容器就绪并完成远程桌面服务初始化",
        ),
    ]

    return InstanceCreationProgressResponse(
        instance_id=instance.id,
        instance_name=instance.name,
        current_stage=current_stage,
        done=ready or failed,
        steps=steps,
    )


@app.get("/instances", response_model=list[CloudInstanceRead])
def list_instances(
    all_users: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[CloudInstance]:
    stmt = select(CloudInstance).order_by(CloudInstance.id.desc())
    if not all_users or current_user.role != UserRole.ADMIN:
        stmt = stmt.where(CloudInstance.user_id == current_user.id)
    return db.execute(stmt).scalars().all()


@app.get("/instances/metrics/running", response_model=list[InstanceMetricRead])
def list_running_instance_metrics(
    all_users: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict[str, object]]:
    stmt = (
        select(CloudInstance)
        .where(CloudInstance.status == InstanceStatus.RUNNING)
        .order_by(CloudInstance.id.desc())
    )
    if not all_users or current_user.role != UserRole.ADMIN:
        stmt = stmt.where(CloudInstance.user_id == current_user.id)

    running_instances = db.execute(stmt).scalars().all()
    metrics: list[dict[str, object]] = []
    for instance in running_instances:
        try:
            item = get_runtime_metrics(instance)
        except RuntimeError:
            continue
        if item:
            metrics.append(item)

    _write_audit(db, current_user.id, "VIEW_RUNNING_METRICS", 0)
    db.commit()
    return metrics


@app.get("/scheduler/nodes", response_model=list[HostNodeRead])
def list_scheduler_nodes(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[HostNode]:
    _ = current_user
    ensure_default_node(db)
    return db.execute(select(HostNode).order_by(HostNode.id.asc())).scalars().all()


@app.get("/scheduler/queue", response_model=list[QueueItemRead])
def list_scheduler_queue(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_admin_user),
) -> list[InstanceQueue]:
    return (
        db.execute(
            select(InstanceQueue).order_by(
                InstanceQueue.status.asc(),
                InstanceQueue.priority.desc(),
                InstanceQueue.created_at.asc(),
            )
        )
        .scalars()
        .all()
    )


@app.post("/scheduler/dispatch", response_model=SchedulerDispatchResponse)
def dispatch_scheduler_queue(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
) -> SchedulerDispatchResponse:
    processed, scheduled, failed = _process_scheduler_queue(db, limit=20)
    _write_audit(db, current_user.id, "DISPATCH_SCHEDULER_QUEUE", processed)
    db.commit()
    return SchedulerDispatchResponse(processed=processed, scheduled=scheduled, failed=failed)


@app.get("/analytics/recommendations", response_model=RecommendationResponse)
def get_recommendations(
    top_k: int = Query(default=3, ge=1, le=10),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecommendationResponse:
    images = db.execute(select(SystemImage).order_by(SystemImage.id.asc())).scalars().all()
    user_instances = (
        db.execute(
            select(CloudInstance)
            .where(CloudInstance.user_id == current_user.id)
            .order_by(CloudInstance.id.desc())
        )
        .scalars()
        .all()
    )
    items = recommend_instance_plans(images, user_instances, top_k=top_k)
    return RecommendationResponse(generated_at=datetime.now(timezone.utc), items=items)


@app.get("/analytics/recommendations/academic", response_model=AcademicRecommendationResponse)
def get_academic_recommendations(
    top_k: int = Query(default=3, ge=1, le=10),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AcademicRecommendationResponse:
    images = db.execute(select(SystemImage).order_by(SystemImage.id.asc())).scalars().all()
    user_instances = (
        db.execute(
            select(CloudInstance)
            .where(CloudInstance.user_id == current_user.id)
            .order_by(CloudInstance.id.desc())
        )
        .scalars()
        .all()
    )
    items, weights = recommend_instance_plans_ewm_topsis(images, user_instances, top_k=top_k)
    return AcademicRecommendationResponse(
        generated_at=datetime.now(timezone.utc),
        algorithm="EWM-TOPSIS",
        weights=weights,
        items=items,
    )


@app.get("/analytics/anomalies", response_model=AuditRiskResponse)
def get_audit_anomalies(
    window_hours: int = Query(default=24, ge=1, le=168),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AuditRiskResponse:
    stmt = select(AuditLog).order_by(AuditLog.id.desc())
    if current_user.role != UserRole.ADMIN:
        stmt = stmt.where(AuditLog.user_id == current_user.id)

    logs = db.execute(stmt).scalars().all()
    items = detect_audit_anomalies(logs, window_hours=window_hours)
    return AuditRiskResponse(generated_at=datetime.now(timezone.utc), items=items)


@app.get("/security/login-anomalies", response_model=LoginAnomalyResponse)
def login_anomalies(
    window_minutes: int = Query(default=60, ge=10, le=1440),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> LoginAnomalyResponse:
    window_start = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)
    stmt = select(LoginEvent).where(LoginEvent.created_at >= window_start).order_by(LoginEvent.id.desc())
    if current_user.role != UserRole.ADMIN:
        stmt = stmt.where(LoginEvent.user_id == current_user.id)
    events = db.execute(stmt).scalars().all()

    grouped: dict[str, dict[str, object]] = {}
    for item in events:
        k = item.username
        if k not in grouped:
            grouped[k] = {
                "username": item.username,
                "user_id": item.user_id,
                "failed_count": 0,
                "success_count": 0,
                "ips": set(),
                "latest_ip": item.ip_address,
            }
        g = grouped[k]
        if item.success:
            g["success_count"] = int(g["success_count"]) + 1
        else:
            g["failed_count"] = int(g["failed_count"]) + 1
        if item.ip_address:
            g["ips"].add(item.ip_address)
            g["latest_ip"] = item.ip_address

    items = []
    for _, g in grouped.items():
        failed = int(g["failed_count"])
        success = int(g["success_count"])
        unique_ips = len(g["ips"])
        reasons: list[str] = []
        risk_score = 0.0
        if failed >= 5:
            reasons.append("短时间内失败登录次数过高")
            risk_score += min(70.0, failed * 8.0)
        if unique_ips >= 3:
            reasons.append("来源 IP 频繁变化")
            risk_score += min(30.0, unique_ips * 6.0)
        if failed > 0 and success > 0 and failed >= success * 2:
            reasons.append("失败/成功比例异常")
            risk_score += 15.0
        if risk_score <= 0:
            continue
        items.append(
            {
                "username": g["username"],
                "user_id": g["user_id"],
                "failed_count": failed,
                "success_count": success,
                "unique_ip_count": unique_ips,
                "latest_ip": g["latest_ip"],
                "risk_score": round(min(100.0, risk_score), 2),
                "reasons": reasons or ["行为存在轻度异常"],
            }
        )

    items.sort(key=lambda x: x["risk_score"], reverse=True)
    return LoginAnomalyResponse(
        generated_at=datetime.now(timezone.utc),
        window_minutes=window_minutes,
        items=items[:20],
    )


def _get_instance_with_permission(
    instance_id: int, current_user: User, db: Session, for_update: bool = False
) -> CloudInstance:
    instance: CloudInstance | None = None
    if for_update:
        try:
            instance = db.execute(
                select(CloudInstance).where(CloudInstance.id == instance_id).with_for_update()
            ).scalar_one_or_none()
        except OperationalError as exc:
            # Degrade to non-locking read if row lock waits too long in concurrent operations.
            db.rollback()
            msg = str(exc).lower()
            if "lock wait timeout" in msg or "deadlock" in msg:
                instance = db.get(CloudInstance, instance_id)
            else:
                raise
    else:
        instance = db.get(CloudInstance, instance_id)
    if not instance:
        raise HTTPException(status_code=404, detail="Instance not found")
    if current_user.role != UserRole.ADMIN and instance.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="No permission for this instance")
    return instance

def _recover_missing_container(instance: CloudInstance, db: Session) -> None:
    image = db.get(SystemImage, instance.image_id)
    if not image:
        raise HTTPException(status_code=404, detail="System image not found for recovery")
    provision_runtime(instance, image)
    start_runtime(instance)


def _normalize_instance_name(name: str) -> str:
    normalized = " ".join(str(name or "").split()).strip()
    if not normalized:
        return "新建云桌面"
    return normalized[:100]


def _capacity_estimate(db: Session, cpu_limit: int, ram_limit: int) -> tuple[bool, str]:
    return estimate_capacity(db, cpu_limit, ram_limit)


def _precheck_instance_create(
    payload: CloudInstanceCreate, db: Session, current_user: User
) -> InstanceCreatePrecheckResponse:
    normalized_name = _normalize_instance_name(payload.name)
    image = db.get(SystemImage, payload.image_id)
    image_exists = image is not None

    duplicate_stmt = select(CloudInstance).where(
        CloudInstance.user_id == current_user.id,
        CloudInstance.name == normalized_name,
    )
    duplicate_name = db.execute(duplicate_stmt).scalar_one_or_none() is not None

    profile_meta = get_profile_meta(payload.profile_key)
    profile_cpu = max(1, int(profile_meta.get("recommended_cpu", 2)))
    profile_ram = max(1024, int(profile_meta.get("recommended_ram", 4096)))

    suggested_cpu = max(1, int(payload.cpu_limit), profile_cpu)
    suggested_ram = max(1024, int(payload.ram_limit), profile_ram)
    capacity_ok = False
    queue_reason = None

    if image_exists:
        capacity_ok, reason = _capacity_estimate(db, payload.cpu_limit, payload.ram_limit)
        if not capacity_ok:
            queue_reason = reason
            suggested_cpu, suggested_ram = recommend_fit_specs(db, payload.cpu_limit, payload.ram_limit)
            suggested_cpu = max(suggested_cpu, profile_cpu)
            suggested_ram = max(suggested_ram, profile_ram)

    ok = bool(image_exists and not duplicate_name)
    return InstanceCreatePrecheckResponse(
        ok=ok,
        image_exists=image_exists,
        image_name=image.name if image else None,
        duplicate_name=duplicate_name,
        capacity_ok=capacity_ok,
        queue_reason=queue_reason,
        normalized_name=normalized_name,
        suggested_cpu=suggested_cpu,
        suggested_ram=suggested_ram,
    )


@app.post("/instances/{instance_id}/start", response_model=CloudInstanceRead)
def start_instance(
    instance_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CloudInstance:
    instance = _get_instance_with_permission(instance_id, current_user, db, for_update=False)
    if instance.status == InstanceStatus.RUNNING:
        return instance

    ensure_default_node(db)
    ok, reason = try_allocate_instance(db, instance)
    if not ok:
        enqueue_request(
            db=db,
            user=current_user,
            instance=instance,
            request_type=QueueRequestType.START,
            reason=reason,
        )
        _write_audit(db, current_user.id, "START_INSTANCE_QUEUED", instance.id)
        db.commit()
        db.refresh(instance)
        return instance

    # Persist allocation early to release DB row locks before runtime start.
    db.commit()

    try:
        start_runtime(instance)
    except RuntimeError as exc:
        if is_container_not_found_error(exc):
            try:
                _recover_missing_container(instance, db)
            except RuntimeError as recover_exc:
                release_allocation(db, instance.id)
                db.commit()
                raise HTTPException(status_code=502, detail=str(recover_exc)) from recover_exc
        else:
            release_allocation(db, instance.id)
            db.commit()
            raise HTTPException(status_code=502, detail=str(exc)) from exc
    db.add(instance)
    _write_audit(db, current_user.id, "START_INSTANCE", instance.id)
    db.commit()
    db.refresh(instance)
    return instance

@app.post("/instances/{instance_id}/stop", response_model=CloudInstanceRead)
def stop_instance(
    instance_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CloudInstance:
    instance = _get_instance_with_permission(instance_id, current_user, db, for_update=False)
    try:
        stop_runtime(instance)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    release_allocation(db, instance.id)
    db.add(instance)
    _write_audit(db, current_user.id, "STOP_INSTANCE", instance.id)
    db.commit()
    _process_scheduler_queue(db, limit=10)
    db.refresh(instance)
    return instance


@app.post("/instances/{instance_id}/reboot", response_model=CloudInstanceRead)
def reboot_instance(
    instance_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CloudInstance:
    instance = _get_instance_with_permission(instance_id, current_user, db, for_update=False)
    ensure_default_node(db)
    ok, reason = try_allocate_instance(db, instance)
    if not ok:
        enqueue_request(
            db=db,
            user=current_user,
            instance=instance,
            request_type=QueueRequestType.START,
            reason=f"Reboot blocked: {reason}",
        )
        _write_audit(db, current_user.id, "REBOOT_INSTANCE_QUEUED", instance.id)
        db.commit()
        db.refresh(instance)
        return instance

    # Persist allocation early to release DB row locks before runtime reboot.
    db.commit()

    try:
        stop_runtime(instance)
        start_runtime(instance)
    except RuntimeError as exc:
        if is_container_not_found_error(exc):
            try:
                _recover_missing_container(instance, db)
            except RuntimeError as recover_exc:
                release_allocation(db, instance.id)
                db.commit()
                raise HTTPException(status_code=502, detail=str(recover_exc)) from recover_exc
        else:
            release_allocation(db, instance.id)
            db.commit()
            raise HTTPException(status_code=502, detail=str(exc)) from exc
    db.add(instance)
    _write_audit(db, current_user.id, "REBOOT_INSTANCE", instance.id)
    db.commit()
    db.refresh(instance)
    return instance

@app.delete("/instances/{instance_id}", response_model=MessageResponse)
def delete_instance(
    instance_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MessageResponse:
    instance = _get_instance_with_permission(instance_id, current_user, db, for_update=False)
    try:
        delete_runtime(instance)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    release_allocation(db, instance.id)
    # Explicit cleanup for FK-linked rows before deleting parent instance.
    db.execute(delete(InstanceAllocation).where(InstanceAllocation.instance_id == instance.id))
    db.execute(delete(InstanceQueue).where(InstanceQueue.instance_id == instance.id))
    db.execute(delete(RemoteAccessToken).where(RemoteAccessToken.instance_id == instance.id))
    _write_audit(db, current_user.id, "DELETE_INSTANCE", instance.id)
    db.delete(instance)
    db.commit()
    _process_scheduler_queue(db, limit=10)
    return MessageResponse(message="Instance deleted")


@app.get("/instances/{instance_id}/connect", response_model=InstanceConnectResponse)
def connect_instance(
    instance_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> InstanceConnectResponse:
    instance = _get_instance_with_permission(instance_id, current_user, db, for_update=False)

    try:
        if instance.status != InstanceStatus.RUNNING:
            ensure_default_node(db)
            ok, reason = try_allocate_instance(db, instance)
            if not ok:
                raise HTTPException(
                    status_code=409,
                    detail=f"Instance start blocked by scheduler: {reason}",
                )

            # Persist allocation early to release DB row locks before runtime start.
            db.commit()

            try:
                start_runtime(instance)
            except RuntimeError as exc:
                if is_container_not_found_error(exc):
                    _recover_missing_container(instance, db)
                else:
                    raise
            _write_audit(db, current_user.id, "START_INSTANCE_AUTO", instance.id)
    except RuntimeError as exc:
        release_allocation(db, instance.id)
        db.commit()
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    if not instance.vnc_port:
        raise HTTPException(
            status_code=500,
            detail="Instance has no exposed remote access port. Check image/template settings.",
        )

    is_ready, ready_reason = wait_remote_desktop_ready("127.0.0.1", int(instance.vnc_port), timeout_sec=90)
    if not is_ready:
        raise HTTPException(
            status_code=504,
            detail=(
                "Remote desktop application is not ready yet. "
                f"Readiness probe: {ready_reason}"
            ),
        )

    db.add(instance)
    _write_audit(db, current_user.id, "OPEN_REMOTE_DESKTOP", instance.id)
    db.commit()
    db.refresh(instance)

    access_token = secrets.token_urlsafe(32)
    issued_at = datetime.now(timezone.utc)
    expires_at = issued_at + timedelta(seconds=max(30, REMOTE_ACCESS_TOKEN_TTL_SEC))
    issued_ip = _request_client_ip(request)
    issued_user_agent = _request_user_agent(request)
    bound_ip = issued_ip if (REMOTE_ACCESS_BIND_IP and issued_ip) else None

    # Keep only one active token per user-instance pair to reduce replay surface.
    db.execute(
        delete(RemoteAccessToken).where(
            RemoteAccessToken.user_id == current_user.id,
            RemoteAccessToken.instance_id == instance.id,
        )
    )

    db.add(
        RemoteAccessToken(
            token=access_token,
            user_id=current_user.id,
            instance_id=instance.id,
            bound_ip=bound_ip,
            issued_user_agent=issued_user_agent,
            ip_bound=1 if bound_ip else 0,
            expires_at=expires_at,
        )
    )
    db.commit()

    base = str(request.base_url).rstrip("/")
    return InstanceConnectResponse(
        instance_id=instance.id,
        status=instance.status,
        access_url=f"{base}/remote/access/{access_token}",
    )

REMOTE_PROXY_HTTP_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]
REMOTE_ACCESS_TOKEN_TTL_SEC = int(os.getenv("REMOTE_ACCESS_TOKEN_TTL_SEC", "120"))
REMOTE_ACCESS_BIND_IP = os.getenv("REMOTE_ACCESS_BIND_IP", "true").strip().lower() in ("1", "true", "yes", "on")
REMOTE_GATEWAY_SESSION_TTL_SEC = int(os.getenv("REMOTE_GATEWAY_SESSION_TTL_SEC", "300"))
REMOTE_PROXY_TIMEOUT_SEC = float(os.getenv("REMOTE_PROXY_TIMEOUT_SEC", "75"))
REMOTE_GATEWAY_SESSIONS: dict[str, dict[str, object]] = {}


def _prune_remote_gateway_sessions() -> None:
    now_ts = datetime.now(timezone.utc).timestamp()
    expired_ids = [
        sid
        for sid, data in REMOTE_GATEWAY_SESSIONS.items()
        if float(data.get("expires_at_ts", 0.0)) <= now_ts
    ]
    for sid in expired_ids:
        _finalize_gateway_session(
            sid,
            reason="gateway_session_expired",
            abnormal_terminated=True,
        )


def _create_remote_gateway_session(
    user_id: int,
    instance_id: int,
    vnc_port: int,
    session_audit_id: int | None = None,
    source_ip: str | None = None,
    login_source: str | None = None,
    user_agent: str | None = None,
) -> str:
    _prune_remote_gateway_sessions()
    session_id = secrets.token_urlsafe(24)
    REMOTE_GATEWAY_SESSIONS[session_id] = {
        "user_id": int(user_id),
        "instance_id": int(instance_id),
        "vnc_port": int(vnc_port),
        "source_ip": (source_ip or "")[:45] or None,
        "login_source": (login_source or "")[:100] or None,
        "user_agent": (user_agent or "")[:255] or None,
        "session_audit_id": int(session_audit_id) if session_audit_id else None,
        "opened_at_ts": datetime.now(timezone.utc).timestamp(),
        "expires_at_ts": datetime.now(timezone.utc).timestamp() + max(REMOTE_GATEWAY_SESSION_TTL_SEC, 30),
    }
    return session_id
    return session_id


def _get_remote_gateway_session(session_id: str) -> dict[str, object]:
    _prune_remote_gateway_sessions()
    data = REMOTE_GATEWAY_SESSIONS.get(session_id)
    if not data:
        raise HTTPException(status_code=404, detail="Remote gateway session not found")

    now_ts = datetime.now(timezone.utc).timestamp()
    expires_at_ts = float(data.get("expires_at_ts", 0.0))
    if expires_at_ts <= now_ts:
        _finalize_gateway_session(
            session_id,
            reason="gateway_session_expired",
            abnormal_terminated=True,
        )
        raise HTTPException(status_code=410, detail="Remote gateway session expired")

    # Sliding expiration while active.
    data["expires_at_ts"] = now_ts + max(REMOTE_GATEWAY_SESSION_TTL_SEC, 30)
    return data


def _gateway_ip_binding_ok(session: dict[str, object], client_ip: str | None) -> bool:
    if not REMOTE_ACCESS_BIND_IP:
        return True
    bound_ip = str(session.get("source_ip") or "").strip()
    if not bound_ip:
        return True
    if not client_ip:
        return False
    return client_ip == bound_ip


def _build_remote_target_http_url(vnc_port: int, proxy_path: str, query: str) -> str:
    path = f"/{str(proxy_path or '').lstrip('/')}"
    target = f"http://127.0.0.1:{int(vnc_port)}{path}"
    if query:
        target = f"{target}?{query}"
    return target


def _build_remote_target_ws_url(vnc_port: int, proxy_path: str, query: str) -> str:
    path = f"/{str(proxy_path or '').lstrip('/')}"
    target = f"ws://127.0.0.1:{int(vnc_port)}{path}"
    if query:
        target = f"{target}?{query}"
    return target


def _proxy_request_headers(request: Request, target_port: int) -> dict[str, str]:
    excluded = {
        "host",
        "content-length",
        "connection",
        "keep-alive",
        "proxy-connection",
        "transfer-encoding",
        "upgrade",
    }
    headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in excluded
    }
    headers["host"] = f"127.0.0.1:{int(target_port)}"
    headers["accept-encoding"] = "identity"
    return headers


def _proxy_response_headers(headers: httpx.Headers) -> dict[str, str]:
    excluded = {
        "content-length",
        "connection",
        "keep-alive",
        "transfer-encoding",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "upgrade",
    }
    result: dict[str, str] = {}
    for key, value in headers.items():
        if key.lower() in excluded:
            continue
        result[key] = value
    return result


def _rewrite_remote_html(html: str, session_id: str) -> str:
    prefix = f"/remote/gateway/{session_id}"
    rewrites = {
        'href="/': f'href="{prefix}/',
        "href='/": f"href='{prefix}/",
        'src="/': f'src="{prefix}/',
        "src='/": f"src='{prefix}/",
        'action="/': f'action="{prefix}/',
        "action='/": f"action='{prefix}/",
        "url(/": f"url({prefix}/",
        '"/websockify"': f'"{prefix}/websockify"',
        "'/websockify'": f"'{prefix}/websockify'",
    }
    rewritten = html
    for old, new in rewrites.items():
        rewritten = rewritten.replace(old, new)
    return rewritten


@app.get("/remote/access/{token}")
def open_remote_access(
    token: str,
    request: Request,
    db: Session = Depends(get_db),
) -> RedirectResponse:
    record = db.execute(
        select(RemoteAccessToken).where(RemoteAccessToken.token == token).with_for_update()
    ).scalar_one_or_none()
    if not record:
        raise HTTPException(status_code=404, detail="Access token not found")

    now = datetime.now(timezone.utc)
    exp = record.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if record.used_at is not None or exp <= now:
        raise HTTPException(status_code=410, detail="Access token expired or already used")

    request_ip = _request_client_ip(request)
    if int(record.ip_bound or 0) == 1 and record.bound_ip:
        if not request_ip or request_ip != str(record.bound_ip):
            raise HTTPException(status_code=403, detail="Access token IP binding mismatch")

    instance = db.get(CloudInstance, record.instance_id)
    if not instance or not instance.vnc_port:
        raise HTTPException(status_code=404, detail="Instance unavailable for remote access")

    request_ua = _request_user_agent(request)
    login_source = _request_login_source(request)
    gateway_session_id = _create_remote_gateway_session(
        user_id=int(record.user_id),
        instance_id=int(instance.id),
        vnc_port=int(instance.vnc_port),
        source_ip=request_ip,
        login_source=login_source,
        user_agent=request_ua,
    )
    session_audit = RemoteSessionAudit(
        session_id=gateway_session_id,
        token_id=int(record.id),
        user_id=int(record.user_id),
        instance_id=int(instance.id),
        source_ip=(request_ip or "")[:45] or None,
        login_source=(login_source or "")[:100] or None,
        user_agent=(request_ua or record.issued_user_agent or "")[:255] or None,
        opened_at=now,
    )
    db.add(session_audit)
    db.flush()

    session = REMOTE_GATEWAY_SESSIONS.get(gateway_session_id)
    if session is not None:
        session["session_audit_id"] = int(session_audit.id)

    record.used_at = now
    db.add(record)
    _write_audit(
        db,
        record.user_id,
        "OPEN_REMOTE_DESKTOP_BY_TOKEN",
        instance.id,
        ip_address=request_ip,
        user_agent=request_ua,
    )
    db.commit()

    return RedirectResponse(url=f"/remote/gateway/{gateway_session_id}/", status_code=307)


@app.api_route("/remote/gateway/{session_id}", methods=REMOTE_PROXY_HTTP_METHODS)
@app.api_route("/remote/gateway/{session_id}/{proxy_path:path}", methods=REMOTE_PROXY_HTTP_METHODS)
async def remote_gateway_http_proxy(
    session_id: str,
    request: Request,
    proxy_path: str = "",
) -> Response:
    session = _get_remote_gateway_session(session_id)
    request_ip = _request_client_ip(request)
    if not _gateway_ip_binding_ok(session, request_ip):
        _finalize_gateway_session(session_id, reason="gateway_ip_mismatch_http", abnormal_terminated=True)
        raise HTTPException(status_code=403, detail="Remote gateway IP binding mismatch")
    vnc_port = int(session["vnc_port"])
    target_url = _build_remote_target_http_url(vnc_port=vnc_port, proxy_path=proxy_path, query=request.url.query)

    body = await request.body()
    request_headers = _proxy_request_headers(request, target_port=vnc_port)

    timeout = httpx.Timeout(REMOTE_PROXY_TIMEOUT_SEC)
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            upstream = await client.request(
                request.method,
                target_url,
                headers=request_headers,
                content=body if body else None,
            )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Remote desktop proxy request failed: {exc}") from exc

    response_headers = _proxy_response_headers(upstream.headers)
    content = upstream.content

    content_type = str(upstream.headers.get("content-type", "")).lower()
    if "text/html" in content_type:
        encoding = upstream.encoding or "utf-8"
        try:
            html = content.decode(encoding, errors="ignore")
        except LookupError:
            html = content.decode("utf-8", errors="ignore")
            encoding = "utf-8"
        html = _rewrite_remote_html(html, session_id=session_id)
        content = html.encode(encoding, errors="ignore")

    return Response(content=content, status_code=upstream.status_code, headers=response_headers)


@app.websocket("/remote/gateway/{session_id}")
@app.websocket("/remote/gateway/{session_id}/{proxy_path:path}")
async def remote_gateway_ws_proxy(websocket: WebSocket, session_id: str, proxy_path: str = "") -> None:
    disconnect_reason = "unknown"
    abnormal_terminated = True

    try:
        session = _get_remote_gateway_session(session_id)
    except HTTPException as exc:
        disconnect_reason = f"session_unavailable:{exc.status_code}"
        try:
            await websocket.close(code=4404)
        except RuntimeError:
            pass
        _finalize_gateway_session(session_id, reason=disconnect_reason, abnormal_terminated=True)
        return

    client_ip = _websocket_client_ip(websocket)
    if not _gateway_ip_binding_ok(session, client_ip):
        disconnect_reason = "gateway_ip_mismatch_ws"
        abnormal_terminated = True
        try:
            await websocket.close(code=4403)
        except RuntimeError:
            pass
        _finalize_gateway_session(session_id, reason=disconnect_reason, abnormal_terminated=True)
        return

    vnc_port = int(session["vnc_port"])
    target_url = _build_remote_target_ws_url(vnc_port=vnc_port, proxy_path=proxy_path, query=websocket.url.query)

    subprotocols = list(websocket.scope.get("subprotocols") or [])
    accept_subprotocol = subprotocols[0] if subprotocols else None
    await websocket.accept(subprotocol=accept_subprotocol)

    try:
        async with websockets.connect(
            target_url,
            open_timeout=15,
            ping_interval=20,
            ping_timeout=20,
            max_size=None,
            subprotocols=(subprotocols or None),
        ) as upstream:

            async def client_to_upstream() -> None:
                nonlocal disconnect_reason, abnormal_terminated
                while True:
                    try:
                        message = await websocket.receive()
                    except WebSocketDisconnect as exc:
                        code = int(getattr(exc, "code", 1001) or 1001)
                        disconnect_reason = f"client_disconnect:{code}"
                        abnormal_terminated = code not in (1000, 1001)
                        break

                    mtype = message.get("type")
                    if mtype == "websocket.disconnect":
                        code = int(message.get("code") or 1001)
                        disconnect_reason = f"client_disconnect:{code}"
                        abnormal_terminated = code not in (1000, 1001)
                        break

                    text_data = message.get("text")
                    if text_data is not None:
                        await upstream.send(text_data)
                        continue

                    bytes_data = message.get("bytes")
                    if bytes_data is not None:
                        await upstream.send(bytes_data)

            async def upstream_to_client() -> None:
                nonlocal disconnect_reason, abnormal_terminated
                while True:
                    try:
                        data = await upstream.recv()
                    except websockets.exceptions.ConnectionClosed as exc:
                        code = int(getattr(exc, "code", 1001) or 1001)
                        reason = str(getattr(exc, "reason", "") or "").strip()
                        disconnect_reason = f"upstream_closed:{code}:{reason}"[:255]
                        abnormal_terminated = code not in (1000, 1001)
                        break
                    if isinstance(data, bytes):
                        await websocket.send_bytes(data)
                    else:
                        await websocket.send_text(str(data))

            tasks = [
                asyncio.create_task(client_to_upstream()),
                asyncio.create_task(upstream_to_client()),
            ]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            for task in done:
                try:
                    _ = task.exception()
                except Exception:
                    pass
            if disconnect_reason == "unknown":
                disconnect_reason = "session_completed"
                abnormal_terminated = False
    except Exception as exc:
        disconnect_reason = f"gateway_error:{type(exc).__name__}"[:255]
        abnormal_terminated = True
        try:
            await websocket.close(code=1011)
        except RuntimeError:
            pass
    finally:
        _finalize_gateway_session(
            session_id,
            reason=disconnect_reason,
            abnormal_terminated=abnormal_terminated,
        )

@app.get("/audit-logs/remote-sessions", response_model=RemoteSessionAuditListResponse)
def list_remote_session_audits(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    abnormal_only: bool = Query(default=False),
    keyword: str = Query(default=""),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RemoteSessionAuditListResponse:
    stmt = select(RemoteSessionAudit, User.username).join(User, User.id == RemoteSessionAudit.user_id)
    if current_user.role != UserRole.ADMIN:
        stmt = stmt.where(RemoteSessionAudit.user_id == current_user.id)
    if abnormal_only:
        stmt = stmt.where(RemoteSessionAudit.abnormal_terminated == 1)

    key = keyword.strip()
    if key:
        fuzzy = f"%{key}%"
        conds = [
            User.username.ilike(fuzzy),
            RemoteSessionAudit.session_id.ilike(fuzzy),
            RemoteSessionAudit.source_ip.ilike(fuzzy),
            RemoteSessionAudit.login_source.ilike(fuzzy),
            RemoteSessionAudit.disconnect_reason.ilike(fuzzy),
        ]
        if key.isdigit():
            num = int(key)
            conds.extend([
                RemoteSessionAudit.user_id == num,
                RemoteSessionAudit.instance_id == num,
            ])
        stmt = stmt.where(or_(*conds))

    total = int(db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one() or 0)

    rows = db.execute(
        stmt.order_by(RemoteSessionAudit.opened_at.desc(), RemoteSessionAudit.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    items: list[dict[str, object]] = []
    for row in rows:
        item = row[0]
        username = row[1]
        items.append(
            {
                "id": item.id,
                "session_id": item.session_id,
                "token_id": item.token_id,
                "user_id": item.user_id,
                "username": username,
                "instance_id": item.instance_id,
                "source_ip": item.source_ip,
                "login_source": item.login_source,
                "user_agent": item.user_agent,
                "opened_at": item.opened_at,
                "closed_at": item.closed_at,
                "duration_seconds": item.duration_seconds,
                "disconnect_reason": item.disconnect_reason,
                "abnormal_terminated": bool(item.abnormal_terminated),
            }
        )

    return RemoteSessionAuditListResponse(items=items, total=total, page=page, page_size=page_size)


@app.get("/audit-logs", response_model=AuditLogsResponse)
def list_audit_logs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    keyword: str = Query(default=""),
    category: str = Query(default="all"),
    severity: str = Query(default="all"),
    sort: str = Query(default="desc", pattern="^(asc|desc)$"),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AuditLogsResponse:
    stmt = select(AuditLog, User.username, User.role).join(User, User.id == AuditLog.user_id)
    if current_user.role != UserRole.ADMIN:
        stmt = stmt.where(AuditLog.user_id == current_user.id)
    if start_time is not None:
        stmt = stmt.where(AuditLog.timestamp >= start_time)
    if end_time is not None:
        stmt = stmt.where(AuditLog.timestamp <= end_time)

    key = keyword.strip()
    if key:
        fuzzy = f"%{key}%"
        conds = [AuditLog.action.ilike(fuzzy), User.username.ilike(fuzzy)]
        if key.isdigit():
            num = int(key)
            conds.extend([AuditLog.id == num, AuditLog.user_id == num, AuditLog.target_id == num])
        stmt = stmt.where(or_(*conds))

    category_cond = _category_sql_condition(category)
    if category_cond is not None and category != "all":
        stmt = stmt.where(category_cond)

    severity_cond = _severity_sql_condition(severity)
    if severity_cond is not None and severity != "all":
        stmt = stmt.where(severity_cond)

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = int(db.execute(count_stmt).scalar_one() or 0)

    order_expr = AuditLog.timestamp.asc() if sort == "asc" else AuditLog.timestamp.desc()
    rows = (
        db.execute(
            stmt.order_by(order_expr, AuditLog.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .all()
    )

    items = []
    for idx, row in enumerate(rows):
        log = row[0]
        expected_prev = ""
        if idx + 1 < len(rows):
            expected_prev = str(rows[idx + 1][0].event_hash or "")
        chain_valid = True
        if expected_prev:
            chain_valid = str(log.prev_hash or "") == expected_prev
        items.append(
            {
                "id": log.id,
                "user_id": log.user_id,
                "username": row[1],
                "user_role": row[2],
                "action": log.action,
                "target_id": log.target_id,
                "timestamp": log.timestamp,
                "category": _audit_category(log.action),
                "severity": _audit_severity(log.action),
                "chain_valid": chain_valid,
            }
        )
    return AuditLogsResponse(items=items, total=total, page=page, page_size=page_size)


@app.get("/audit-logs/summary", response_model=AuditSummaryResponse)
def audit_logs_summary(
    keyword: str = Query(default=""),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AuditSummaryResponse:
    stmt = select(AuditLog).order_by(AuditLog.id.desc())
    if current_user.role != UserRole.ADMIN:
        stmt = stmt.where(AuditLog.user_id == current_user.id)
    if start_time is not None:
        stmt = stmt.where(AuditLog.timestamp >= start_time)
    if end_time is not None:
        stmt = stmt.where(AuditLog.timestamp <= end_time)
    key = keyword.strip()
    if key:
        fuzzy = f"%{key}%"
        conds = [AuditLog.action.ilike(fuzzy)]
        if key.isdigit():
            num = int(key)
            conds.extend([AuditLog.id == num, AuditLog.user_id == num, AuditLog.target_id == num])
        stmt = stmt.where(or_(*conds))

    logs = db.execute(stmt).scalars().all()
    by_category: dict[str, int] = {"instance": 0, "image": 0, "auth": 0, "system": 0, "other": 0}
    by_severity: dict[str, int] = {"high": 0, "medium": 0, "low": 0}
    for item in logs:
        cat = _audit_category(item.action)
        sev = _audit_severity(item.action)
        by_category[cat] = by_category.get(cat, 0) + 1
        by_severity[sev] = by_severity.get(sev, 0) + 1
    return AuditSummaryResponse(total=len(logs), by_category=by_category, by_severity=by_severity)


@app.get("/audit-logs/integrity", response_model=AuditIntegrityResponse)
def audit_logs_integrity(
    sample_limit: int = Query(default=1000, ge=10, le=5000),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
) -> AuditIntegrityResponse:
    _ = current_user
    logs = db.execute(select(AuditLog).order_by(AuditLog.id.desc()).limit(sample_limit)).scalars().all()
    broken = 0
    for idx, item in enumerate(logs):
        expected_prev = ""
        if idx + 1 < len(logs):
            expected_prev = str(logs[idx + 1].event_hash or "")
        if expected_prev and str(item.prev_hash or "") != expected_prev:
            broken += 1
    return AuditIntegrityResponse(checked=len(logs), broken=broken, is_valid=(broken == 0))


@app.get("/analytics/experiment/summary", response_model=ExperimentSummaryResponse)
def experiment_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ExperimentSummaryResponse:
    running_stmt = select(func.count()).select_from(CloudInstance).where(
        CloudInstance.status == InstanceStatus.RUNNING
    )
    queue_stmt = select(InstanceQueue)
    if current_user.role != UserRole.ADMIN:
        running_stmt = running_stmt.where(CloudInstance.user_id == current_user.id)
        queue_stmt = queue_stmt.where(InstanceQueue.user_id == current_user.id)

    running_instances = int(db.execute(running_stmt).scalar_one() or 0)
    queue_items = db.execute(queue_stmt).scalars().all()
    pending_queue = sum(1 for i in queue_items if i.status == QueueStatus.PENDING)
    dead_letter_queue = sum(1 for i in queue_items if i.status == QueueStatus.DEAD_LETTER)

    completed = [i for i in queue_items if i.status == QueueStatus.SCHEDULED and i.processed_at]
    wait_seconds = []
    for i in completed:
        created = i.created_at
        processed = i.processed_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if processed.tzinfo is None:
            processed = processed.replace(tzinfo=timezone.utc)
        wait_seconds.append(max((processed - created).total_seconds(), 0.0))
    avg_queue_wait_seconds = sum(wait_seconds) / len(wait_seconds) if wait_seconds else 0.0

    processed_count = sum(1 for i in queue_items if i.status in (QueueStatus.SCHEDULED, QueueStatus.FAILED, QueueStatus.DEAD_LETTER))
    scheduled_count = sum(1 for i in queue_items if i.status == QueueStatus.SCHEDULED)
    scheduler_success_ratio = (scheduled_count / processed_count * 100.0) if processed_count > 0 else 100.0

    nodes = db.execute(select(HostNode).where(HostNode.is_active == 1)).scalars().all()
    total_cpu = sum(int(n.total_cpu) for n in nodes)
    used_cpu = sum(int(n.used_cpu) for n in nodes)
    total_ram = sum(int(n.total_ram) for n in nodes)
    used_ram = sum(int(n.used_ram) for n in nodes)
    cluster_cpu_util = (used_cpu / total_cpu * 100.0) if total_cpu > 0 else 0.0
    cluster_ram_util = (used_ram / total_ram * 100.0) if total_ram > 0 else 0.0

    images = db.execute(select(SystemImage).order_by(SystemImage.id.asc())).scalars().all()
    user_instances = (
        db.execute(
            select(CloudInstance)
            .where(CloudInstance.user_id == current_user.id)
            .order_by(CloudInstance.id.desc())
        )
        .scalars()
        .all()
    )
    _, weights = recommend_instance_plans_ewm_topsis(images, user_instances, top_k=3)

    return ExperimentSummaryResponse(
        running_instances=running_instances,
        pending_queue=pending_queue,
        dead_letter_queue=dead_letter_queue,
        avg_queue_wait_seconds=round(avg_queue_wait_seconds, 2),
        scheduler_success_ratio=round(scheduler_success_ratio, 2),
        cluster_cpu_util=round(cluster_cpu_util, 2),
        cluster_ram_util=round(cluster_ram_util, 2),
        ewm_weights=weights,
    )



































