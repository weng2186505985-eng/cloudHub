from datetime import datetime
from enum import Enum

from sqlalchemy import DateTime, Enum as SqlEnum, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, declarative_base, mapped_column, relationship

Base = declarative_base()


class UserRole(str, Enum):
    ADMIN = "admin"
    USER = "user"


class InstanceStatus(str, Enum):
    RUNNING = "running"
    STOPPED = "stopped"
    PROVISIONING = "provisioning"


class QueueRequestType(str, Enum):
    CREATE = "create"
    START = "start"


class QueueStatus(str, Enum):
    PENDING = "pending"
    SCHEDULED = "scheduled"
    FAILED = "failed"
    DEAD_LETTER = "dead_letter"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        SqlEnum(
            UserRole,
            name="user_role",
            values_callable=lambda enum_cls: [e.value for e in enum_cls],
        ),
        nullable=False,
        default=UserRole.USER,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    instances: Mapped[list["CloudInstance"]] = relationship(
        "CloudInstance", back_populates="user", cascade="all, delete-orphan"
    )
    audit_logs: Mapped[list["AuditLog"]] = relationship(
        "AuditLog", back_populates="user", cascade="all, delete-orphan"
    )


class SystemImage(Base):
    __tablename__ = "system_images"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    docker_image_tag: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_cpu: Mapped[int] = mapped_column(Integer, nullable=False)
    default_ram: Mapped[int] = mapped_column(Integer, nullable=False)

    instances: Mapped[list["CloudInstance"]] = relationship(
        "CloudInstance", back_populates="image"
    )


class CloudInstance(Base):
    __tablename__ = "cloud_instances"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    image_id: Mapped[int] = mapped_column(ForeignKey("system_images.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    profile_key: Mapped[str] = mapped_column(String(64), nullable=False, default="desktop_standard")
    status: Mapped[InstanceStatus] = mapped_column(
        SqlEnum(
            InstanceStatus,
            name="instance_status",
            values_callable=lambda enum_cls: [e.value for e in enum_cls],
        ),
        nullable=False,
        default=InstanceStatus.PROVISIONING,
    )
    internal_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    vnc_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cpu_limit: Mapped[int] = mapped_column(Integer, nullable=False)
    ram_limit: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    user: Mapped["User"] = relationship("User", back_populates="instances")
    image: Mapped["SystemImage"] = relationship("SystemImage", back_populates="instances")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    target_id: Mapped[int] = mapped_column(Integer, nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    event_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    user: Mapped["User"] = relationship("User", back_populates="audit_logs")


class HostNode(Base):
    __tablename__ = "host_nodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    total_cpu: Mapped[int] = mapped_column(Integer, nullable=False)
    total_ram: Mapped[int] = mapped_column(Integer, nullable=False)
    used_cpu: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    used_ram: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class InstanceAllocation(Base):
    __tablename__ = "instance_allocations"
    __table_args__ = (Index("idx_alloc_instance_active", "instance_id", "is_active"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    instance_id: Mapped[int] = mapped_column(
        ForeignKey("cloud_instances.id"), nullable=False, unique=True, index=True
    )
    node_id: Mapped[int] = mapped_column(ForeignKey("host_nodes.id"), nullable=False, index=True)
    cpu_reserved: Mapped[int] = mapped_column(Integer, nullable=False)
    ram_reserved: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class InstanceQueue(Base):
    __tablename__ = "instance_queue"
    __table_args__ = (
        Index("idx_queue_status_priority_created", "status", "priority", "created_at"),
        Index("idx_queue_retry_time", "status", "next_retry_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    instance_id: Mapped[int] = mapped_column(ForeignKey("cloud_instances.id"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    request_type: Mapped[QueueRequestType] = mapped_column(
        SqlEnum(
            QueueRequestType,
            name="queue_request_type",
            values_callable=lambda enum_cls: [e.value for e in enum_cls],
        ),
        nullable=False,
    )
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    status: Mapped[QueueStatus] = mapped_column(
        SqlEnum(
            QueueStatus,
            name="queue_status",
            values_callable=lambda enum_cls: [e.value for e in enum_cls],
        ),
        nullable=False,
        default=QueueStatus.PENDING,
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RemoteAccessToken(Base):
    __tablename__ = "remote_access_tokens"
    __table_args__ = (
        Index("idx_remote_access_token", "token"),
        Index("idx_remote_access_expiry", "expires_at"),
        Index("idx_remote_access_user_instance", "user_id", "instance_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    token: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    instance_id: Mapped[int] = mapped_column(
        ForeignKey("cloud_instances.id"), nullable=False, index=True
    )
    bound_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    issued_user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ip_bound: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class RemoteSessionAudit(Base):
    __tablename__ = "remote_session_audits"
    __table_args__ = (
        Index("idx_remote_session_user_opened", "user_id", "opened_at"),
        Index("idx_remote_session_instance_opened", "instance_id", "opened_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    token_id: Mapped[int | None] = mapped_column(
        ForeignKey("remote_access_tokens.id"), nullable=True, index=True
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    instance_id: Mapped[int] = mapped_column(ForeignKey("cloud_instances.id"), nullable=False, index=True)
    source_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    login_source: Mapped[str | None] = mapped_column(String(100), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    disconnect_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    abnormal_terminated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class LoginEvent(Base):
    __tablename__ = "login_events"
    __table_args__ = (
        Index("idx_login_events_created", "created_at"),
        Index("idx_login_events_username_created", "username", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    username: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    success: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )




