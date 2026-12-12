from typing import Any, Literal, NotRequired, TypedDict


class DatabaseStatus(TypedDict):
    connected: bool
    error: str | None


class StorageStatus(TypedDict):
    path: str | None
    writable: bool


class WorkspaceMetrics(TypedDict):
    total_opportunities: int
    active_applications: int
    candidate_facts: int
    documents: int


class WorkerStatus(TypedDict):
    status: str
    last_heartbeat: str | None
    active_tasks: int
    worker_id: str | None
    controllable: bool


class Schedule(TypedDict):
    job_id: str
    task_type: str
    schedule_times: list[str]
    enabled: bool


class SchedulerStatus(TypedDict):
    status: str
    timezone: str
    next_scheduled_run: str | None
    next_run: str | None
    jobs_count: NotRequired[int]
    schedules: NotRequired[list[Schedule]]


class TaskQueueStatus(TypedDict):
    counts_available: bool
    pending_tasks: int
    running_tasks: int
    completed_tasks: int
    failed_tasks: int
    pending: int
    failed: int


class RedisStatus(DatabaseStatus):
    configured: bool


class AiProviderStatus(TypedDict):
    anthropic_configured: bool
    openai_configured: bool
    paid_ai_enabled: bool
    budget_cap_usd: float | None
    committed_spend_usd: float | None


class SystemStatusResponse(TypedDict):
    workspace_mode: NotRequired[Literal["controlled", "candidate"]]
    status: str
    loopback_enforced: bool
    database: DatabaseStatus
    storage: StorageStatus
    metrics: WorkspaceMetrics
    worker: WorkerStatus
    scheduler: SchedulerStatus
    queue: TaskQueueStatus
    redis: RedisStatus
    ai_provider: AiProviderStatus


class WorkerActionResponse(TypedDict):
    status: str
    worker_id: str
    message: str


class DiscoveryTaskOutcome(TypedDict):
    status: str
    boards_completed: NotRequired[int]
    boards_failed: NotRequired[int]
    boards_skipped: NotRequired[int]
    boards_deferred: NotRequired[int]
    jobs_ingested: NotRequired[int]
    jobs_updated: NotRequired[int]


class TaskSummary(TypedDict):
    id: str
    task_type: str
    payload_json: dict[str, Any]
    priority: int
    status: str
    discovery_outcome: DiscoveryTaskOutcome | None
    idempotency_key: str | None
    scheduled_at: str | None
    started_at: str | None
    finished_at: str | None
    attempts_count: int
    max_attempts: int
    backoff_base_seconds: int
    last_error: str | None
    worker_id: str | None
    created_at: str | None
    updated_at: str | None


class TaskRun(TypedDict):
    id: str
    attempt_number: int
    worker_id: str | None
    status: str
    duration_ms: int | None
    started_at: str | None
    finished_at: str | None
    error_message: str | None


class TaskDetail(TaskSummary):
    runs: list[TaskRun]


class TaskPage(TypedDict):
    total: int
    limit: int
    offset: int
    tasks: list[TaskSummary]


class TaskActionResponse(TypedDict):
    status: str
    task_id: str
    message: str


class ActivityItem(TypedDict):
    id: str | int
    type: str
    timestamp: str | None
    title: str
    detail: str
    metadata: dict[str, Any]
