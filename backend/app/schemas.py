from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserRole(str, Enum):
    ADMIN = "admin"
    USER = "user"


class InstanceStatus(str, Enum):
    RUNNING = "running"
    STOPPED = "stopped"
    PROVISIONING = "provisioning"


class UserBase(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    email: EmailStr
    role: UserRole = UserRole.USER


class UserCreate(UserBase):
    password: str = Field(min_length=6, max_length=128)


class UserRead(UserBase):
    id: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class SystemImageBase(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    docker_image_tag: str = Field(min_length=2, max_length=255)
    description: str | None = None
    default_cpu: int = Field(gt=0)
    default_ram: int = Field(gt=0)


class SystemImageCreate(SystemImageBase):
    pass


class SystemImageRead(SystemImageBase):
    id: int

    model_config = ConfigDict(from_attributes=True)


class ImageProfileItem(BaseModel):
    key: str
    label: str
    description: str
    recommended_cpu: int
    recommended_ram: int


class CloudInstanceBase(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    profile_key: str = Field(default="desktop_standard", min_length=2, max_length=64)
    status: InstanceStatus = InstanceStatus.PROVISIONING
    internal_ip: str | None = None
    vnc_port: int | None = Field(default=None, ge=1, le=65535)
    cpu_limit: int = Field(gt=0)
    ram_limit: int = Field(gt=0)


class CloudInstanceCreate(BaseModel):
    image_id: int = Field(gt=0)
    name: str = Field(min_length=2, max_length=100)
    profile_key: str = Field(default="desktop_standard", min_length=2, max_length=64)
    cpu_limit: int = Field(gt=0)
    ram_limit: int = Field(gt=0)


class CloudInstanceRead(CloudInstanceBase):
    id: int
    user_id: int
    image_id: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class InstanceCreatePrecheckResponse(BaseModel):
    ok: bool
    image_exists: bool
    image_name: str | None
    duplicate_name: bool
    capacity_ok: bool
    queue_reason: str | None
    normalized_name: str
    suggested_cpu: int
    suggested_ram: int


class InstanceCreateResultResponse(BaseModel):
    instance: CloudInstanceRead
    queued: bool
    queue_reason: str | None = None
    detail: str


class InstanceCreationStep(BaseModel):
    key: str
    title: str
    status: str
    timestamp: datetime | None = None
    detail: str | None = None


class InstanceCreationProgressResponse(BaseModel):
    instance_id: int
    instance_name: str
    current_stage: str
    done: bool
    steps: list[InstanceCreationStep]


class AuditLogBase(BaseModel):
    user_id: int = Field(gt=0)
    action: str = Field(min_length=2, max_length=100)
    target_id: int = Field(ge=0)


class AuditLogCreate(AuditLogBase):
    pass


class AuditLogRead(AuditLogBase):
    id: int
    timestamp: datetime

    model_config = ConfigDict(from_attributes=True)


class AuditLogItem(BaseModel):
    id: int
    user_id: int
    username: str
    user_role: UserRole
    action: str
    target_id: int
    timestamp: datetime
    category: str
    severity: str
    chain_valid: bool = True


class AuditLogsResponse(BaseModel):
    items: list[AuditLogItem]
    total: int
    page: int
    page_size: int


class RemoteSessionAuditItem(BaseModel):
    id: int
    session_id: str
    token_id: int | None
    user_id: int
    username: str
    instance_id: int
    source_ip: str | None
    login_source: str | None
    user_agent: str | None
    opened_at: datetime
    closed_at: datetime | None
    duration_seconds: int | None
    disconnect_reason: str | None
    abnormal_terminated: bool


class RemoteSessionAuditListResponse(BaseModel):
    items: list[RemoteSessionAuditItem]
    total: int
    page: int
    page_size: int

class AuditSummaryResponse(BaseModel):
    total: int
    by_category: dict[str, int]
    by_severity: dict[str, int]


class AuditIntegrityResponse(BaseModel):
    checked: int
    broken: int
    is_valid: bool


class LoginAnomalyItem(BaseModel):
    username: str
    user_id: int | None
    failed_count: int
    success_count: int
    unique_ip_count: int
    latest_ip: str | None
    risk_score: float
    reasons: list[str]


class LoginAnomalyResponse(BaseModel):
    generated_at: datetime
    window_minutes: int
    items: list[LoginAnomalyItem]


class MessageResponse(BaseModel):
    message: str


class HealthResponse(BaseModel):
    status: str
    service: str


class InstanceConnectResponse(BaseModel):
    instance_id: int
    status: InstanceStatus
    access_url: str


class RecommendationItem(BaseModel):
    image_id: int
    image_name: str
    docker_image_tag: str
    score: float
    recommended_cpu: int
    recommended_ram: int
    reason: str


class RecommendationResponse(BaseModel):
    generated_at: datetime
    items: list[RecommendationItem]


class AcademicRecommendationResponse(BaseModel):
    generated_at: datetime
    algorithm: str
    weights: dict[str, float]
    items: list[RecommendationItem]


class AuditRiskItem(BaseModel):
    user_id: int
    risk_score: float
    latest_hour_actions: int
    baseline_avg: float
    z_score: float
    reasons: list[str]


class AuditRiskResponse(BaseModel):
    generated_at: datetime
    items: list[AuditRiskItem]


class InstanceMetricRead(BaseModel):
    instance_id: int
    instance_name: str
    user_id: int
    status: InstanceStatus
    cpu_percent: float
    memory_usage_mb: float
    memory_limit_mb: float
    memory_percent: float
    net_rx_mb: float
    net_tx_mb: float
    blk_read_mb: float
    blk_write_mb: float
    sampled_at: datetime


class HostNodeRead(BaseModel):
    id: int
    name: str
    total_cpu: int
    total_ram: int
    used_cpu: int
    used_ram: int
    is_active: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class QueueItemRead(BaseModel):
    id: int
    instance_id: int
    user_id: int
    request_type: str
    priority: int
    status: str
    attempts: int
    max_retries: int
    reason: str | None
    last_error: str | None
    next_retry_at: datetime | None
    expires_at: datetime | None
    created_at: datetime
    processed_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class SchedulerDispatchResponse(BaseModel):
    processed: int
    scheduled: int
    failed: int


class ExperimentSummaryResponse(BaseModel):
    running_instances: int
    pending_queue: int
    dead_letter_queue: int
    avg_queue_wait_seconds: float
    scheduler_success_ratio: float
    cluster_cpu_util: float
    cluster_ram_util: float
    ewm_weights: dict[str, float]

