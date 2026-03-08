from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.models import (
    CloudInstance,
    HostNode,
    InstanceAllocation,
    InstanceQueue,
    QueueRequestType,
    QueueStatus,
    User,
    UserRole,
)

BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")

DEFAULT_NODE_CPU = int(os.getenv("HOST_TOTAL_CPU", "16"))
DEFAULT_NODE_RAM = int(os.getenv("HOST_TOTAL_RAM", "32768"))
DEFAULT_NODE_NAME = os.getenv("HOST_NODE_NAME", "node-local-1")
QUEUE_MAX_RETRIES = int(os.getenv("QUEUE_MAX_RETRIES", "3"))
QUEUE_TIMEOUT_SEC = int(os.getenv("QUEUE_TIMEOUT_SEC", "900"))
QUEUE_RETRY_BASE_SEC = int(os.getenv("QUEUE_RETRY_BASE_SEC", "10"))
SCHEDULER_CPU_OVERCOMMIT = max(1.0, float(os.getenv("SCHEDULER_CPU_OVERCOMMIT", "1.0")))
SCHEDULER_RAM_OVERCOMMIT = max(1.0, float(os.getenv("SCHEDULER_RAM_OVERCOMMIT", "1.0")))


def _effective_total_cpu(raw_total_cpu: int) -> int:
    return max(1, int(int(raw_total_cpu) * SCHEDULER_CPU_OVERCOMMIT))


def _effective_total_ram(raw_total_ram: int) -> int:
    return max(512, int(int(raw_total_ram) * SCHEDULER_RAM_OVERCOMMIT))


def _available_on_node(node: HostNode) -> tuple[int, int]:
    eff_cpu = _effective_total_cpu(int(node.total_cpu))
    eff_ram = _effective_total_ram(int(node.total_ram))
    avail_cpu = max(0, eff_cpu - int(node.used_cpu))
    avail_ram = max(0, eff_ram - int(node.used_ram))
    return avail_cpu, avail_ram


def _detect_host_capacity() -> tuple[int, int]:
    cpu = DEFAULT_NODE_CPU
    ram = DEFAULT_NODE_RAM
    runtime_provider = os.getenv("RUNTIME_PROVIDER", "docker").lower()
    if runtime_provider != "docker":
        return cpu, ram

    try:
        import docker

        client = docker.from_env()
        info = client.info()
        detected_cpu = int(info.get("NCPU") or cpu)
        detected_mem_total = int(info.get("MemTotal") or (ram * 1024 * 1024))
        detected_ram_mb = max(512, int(detected_mem_total / (1024 * 1024)))
        return max(1, detected_cpu), detected_ram_mb
    except Exception:
        return cpu, ram


def ensure_default_node(db: Session) -> HostNode:
    detected_cpu, detected_ram = _detect_host_capacity()
    node = db.execute(select(HostNode).order_by(HostNode.id.asc())).scalar_one_or_none()
    if node:
        node.total_cpu = detected_cpu
        node.total_ram = detected_ram
        node.used_cpu = max(0, min(int(node.used_cpu), _effective_total_cpu(int(node.total_cpu))))
        node.used_ram = max(0, min(int(node.used_ram), _effective_total_ram(int(node.total_ram))))
        db.add(node)
        db.commit()
        db.refresh(node)
        return node

    node = HostNode(
        name=DEFAULT_NODE_NAME,
        total_cpu=detected_cpu,
        total_ram=detected_ram,
        used_cpu=0,
        used_ram=0,
        is_active=1,
    )
    db.add(node)
    db.commit()
    db.refresh(node)
    return node


def _active_nodes_stmt() -> Select[tuple[HostNode]]:
    return select(HostNode).where(HostNode.is_active == 1).order_by(HostNode.id.asc())


def estimate_capacity(db: Session, cpu_limit: int, ram_limit: int) -> tuple[bool, str]:
    ensure_default_node(db)
    nodes = db.execute(_active_nodes_stmt()).scalars().all()
    if not nodes:
        return False, "No active host nodes"

    req_cpu = max(1, int(cpu_limit))
    req_ram = max(512, int(ram_limit))
    for node in nodes:
        avail_cpu, avail_ram = _available_on_node(node)
        if avail_cpu >= req_cpu and avail_ram >= req_ram:
            return True, f"Capacity available on {node.name}"

    return False, f"Insufficient cluster resources (need {req_cpu}C/{req_ram}MB)"


def recommend_fit_specs(db: Session, cpu_limit: int, ram_limit: int) -> tuple[int, int]:
    ensure_default_node(db)
    nodes = db.execute(_active_nodes_stmt()).scalars().all()

    req_cpu = max(1, int(cpu_limit))
    req_ram = max(1024, int(ram_limit))
    if not nodes:
        return req_cpu, req_ram

    max_cpu = 0
    max_ram = 0
    for node in nodes:
        avail_cpu, avail_ram = _available_on_node(node)
        if avail_cpu > max_cpu or (avail_cpu == max_cpu and avail_ram > max_ram):
            max_cpu = avail_cpu
            max_ram = avail_ram

    if max_cpu <= 0 or max_ram < 512:
        return req_cpu, req_ram

    suggested_cpu = max(1, min(req_cpu, max_cpu))
    suggested_ram = max(512, min(req_ram, max_ram))
    suggested_ram = max(512, (suggested_ram // 256) * 256)
    return suggested_cpu, suggested_ram


def _instance_priority(user: User) -> int:
    if user.role == UserRole.ADMIN:
        return 100
    return 50


def _upsert_allocation(
    db: Session,
    instance: CloudInstance,
    node: HostNode,
) -> InstanceAllocation:
    allocation = db.execute(
        select(InstanceAllocation)
        .where(InstanceAllocation.instance_id == instance.id)
        .with_for_update()
    ).scalar_one_or_none()
    if allocation:
        allocation.node_id = node.id
        allocation.cpu_reserved = int(instance.cpu_limit)
        allocation.ram_reserved = int(instance.ram_limit)
        allocation.is_active = 1
        db.add(allocation)
        return allocation

    allocation = InstanceAllocation(
        instance_id=instance.id,
        node_id=node.id,
        cpu_reserved=int(instance.cpu_limit),
        ram_reserved=int(instance.ram_limit),
        is_active=1,
    )
    db.add(allocation)
    return allocation


def try_allocate_instance(db: Session, instance: CloudInstance) -> tuple[bool, str]:
    existing_active = db.execute(
        select(InstanceAllocation).where(
            InstanceAllocation.instance_id == instance.id,
            InstanceAllocation.is_active == 1,
        )
    ).scalar_one_or_none()
    if existing_active:
        return True, "Allocation already active"

    nodes = db.execute(_active_nodes_stmt().with_for_update()).scalars().all()
    if not nodes:
        return False, "No active host nodes"

    req_cpu = int(instance.cpu_limit)
    req_ram = int(instance.ram_limit)

    candidates: list[tuple[HostNode, int, int]] = []
    for node in nodes:
        avail_cpu, avail_ram = _available_on_node(node)
        if avail_cpu >= req_cpu and avail_ram >= req_ram:
            candidates.append((node, avail_cpu, avail_ram))

    if not candidates:
        return False, "Insufficient cluster resources"

    chosen, _, _ = min(
        candidates,
        key=lambda item: ((item[1] - req_cpu) * 100000 + (item[2] - req_ram)),
    )

    chosen.used_cpu = int(chosen.used_cpu) + req_cpu
    chosen.used_ram = int(chosen.used_ram) + req_ram
    db.add(chosen)
    _upsert_allocation(db, instance, chosen)
    return True, f"Allocated on node={chosen.name}"


def release_allocation(db: Session, instance_id: int) -> None:
    allocation = db.execute(
        select(InstanceAllocation).where(
            InstanceAllocation.instance_id == instance_id,
            InstanceAllocation.is_active == 1,
        ).with_for_update()
    ).scalar_one_or_none()
    if not allocation:
        return

    node = db.get(HostNode, allocation.node_id)
    if node:
        node.used_cpu = max(0, int(node.used_cpu) - int(allocation.cpu_reserved))
        node.used_ram = max(0, int(node.used_ram) - int(allocation.ram_reserved))
        db.add(node)

    allocation.is_active = 0
    db.add(allocation)


def enqueue_request(
    db: Session,
    user: User,
    instance: CloudInstance,
    request_type: QueueRequestType,
    reason: str,
) -> InstanceQueue:
    existing = db.execute(
        select(InstanceQueue).where(
            InstanceQueue.instance_id == instance.id,
            InstanceQueue.request_type == request_type,
            InstanceQueue.status == QueueStatus.PENDING,
        )
    ).scalar_one_or_none()
    if existing:
        return existing

    item = InstanceQueue(
        instance_id=instance.id,
        user_id=user.id,
        request_type=request_type,
        priority=_instance_priority(user),
        status=QueueStatus.PENDING,
        attempts=0,
        max_retries=QUEUE_MAX_RETRIES,
        reason=reason,
        expires_at=datetime.now(timezone.utc) + timedelta(seconds=QUEUE_TIMEOUT_SEC),
    )
    db.add(item)
    return item


def list_pending_queue(db: Session, limit: int = 20) -> list[InstanceQueue]:
    now = datetime.now(timezone.utc)
    return (
        db.execute(
            select(InstanceQueue)
            .where(
                InstanceQueue.status == QueueStatus.PENDING,
                (InstanceQueue.next_retry_at.is_(None) | (InstanceQueue.next_retry_at <= now)),
                (InstanceQueue.expires_at.is_(None) | (InstanceQueue.expires_at > now)),
            )
            .order_by(InstanceQueue.priority.desc(), InstanceQueue.created_at.asc())
            .limit(limit)
        )
        .scalars()
        .all()
    )


def move_expired_to_dead_letter(db: Session) -> int:
    now = datetime.now(timezone.utc)
    expired = (
        db.execute(
            select(InstanceQueue).where(
                InstanceQueue.status == QueueStatus.PENDING,
                InstanceQueue.expires_at.is_not(None),
                InstanceQueue.expires_at <= now,
            )
        )
        .scalars()
        .all()
    )
    for item in expired:
        item.status = QueueStatus.DEAD_LETTER
        item.reason = item.reason or "Queue request expired before allocation"
        item.processed_at = now
        item.next_retry_at = None
        db.add(item)
    return len(expired)


def mark_queue_scheduled(db: Session, item: InstanceQueue, reason: str) -> None:
    item.status = QueueStatus.SCHEDULED
    item.reason = reason
    item.processed_at = datetime.now(timezone.utc)
    db.add(item)


def mark_queue_failed(db: Session, item: InstanceQueue, reason: str) -> None:
    item.attempts = int(item.attempts) + 1
    item.last_error = reason
    now = datetime.now(timezone.utc)
    if item.expires_at and item.expires_at <= now:
        item.status = QueueStatus.DEAD_LETTER
        item.reason = f"Expired: {reason}"
        item.processed_at = now
        item.next_retry_at = None
        db.add(item)
        return

    if item.attempts > int(item.max_retries):
        item.status = QueueStatus.DEAD_LETTER
        item.reason = f"Retry exhausted: {reason}"
        item.processed_at = now
        item.next_retry_at = None
        db.add(item)
        return

    backoff_sec = QUEUE_RETRY_BASE_SEC * (2 ** max(item.attempts - 1, 0))
    item.status = QueueStatus.PENDING
    item.reason = reason
    item.next_retry_at = now + timedelta(seconds=backoff_sec)
    item.processed_at = None
    db.add(item)

