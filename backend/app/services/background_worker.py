"""Durable database-backed background worker engine with atomic claiming, lease fencing, and heartbeats.

Conforms to Hire-Steward specification R3:
- Dialect-aware atomic claiming:
  - PostgreSQL: SELECT ... FOR UPDATE SKIP LOCKED
  - SQLite: single-writer serialized transaction claiming
- Background heartbeat daemon renewing lease_expires_at and worker liveness
- Strict lease fencing on task completion and failure
- Idempotency deduplication at enqueue and execution time
- Bounded retries with exponential backoff and jitter
- Periodic zombie task reaper
- Thread-safe lifecycle controls (start, pause, resume, stop)
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import nullcontext
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from functools import partial
import logging
import os
import random
import socket
import threading
import time
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import false, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from backend.app.adapters.source_registry import (
    SourceDisabledError,
    is_live_discovery_enabled,
    list_registered_sources,
    open_public_source,
    require_public_board_authorization,
)
from backend.app.db.models import (
    AuditEvent,
    BackgroundTask,
    BackgroundTaskRun,
    BackgroundWorker as BackgroundWorkerModel,
    DiscoveryRun,
    EmployerSubscription,
    JobSource,
)
from backend.app.domain.job_posting import DiscoveryRunStatus, JobDiscoveryError
from backend.app.logging_config import correlation_id_ctx
from backend.app.services.job_discovery import (
    DiscoveryRunResult,
    THROTTLED_RUN_MAX_AGE,
    get_subscription_checkpoint,
    orchestrate_discovery_run,
    verify_source_authorization_gate,
)
from backend.app.services.source_request_budget import SourceRequestBudget
from backend.app.services.redis_queue import QueueDelivery, RedisQueue, RedisQueueUnavailable

logger = logging.getLogger("hire_steward.background_worker")
_TASK_TRACE_KEY = "_trace_id"


def _task_trace(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return UUID(value).hex
    except ValueError:
        return None


class TaskStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    PAUSED = "PAUSED"


class WorkerStatus(str, Enum):
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    STOPPED = "STOPPED"
    DRAINING = "DRAINING"


class TaskRunStatus(str, Enum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    INTERRUPTED = "INTERRUPTED"
    FENCED_OUT = "FENCED_OUT"
    CANCELLED = "CANCELLED"


class WorkerEngineError(Exception):
    """Base class for background worker engine errors."""


class LeaseFencingError(WorkerEngineError):
    """Raised when lease token is invalid, expired, or superseded by another worker."""


class TaskHandlerNotFoundError(WorkerEngineError):
    """Raised when no handler is registered for a task type."""


# Handlers write through the supplied session. The worker owns its transaction.
TaskHandler = Callable[[dict[str, Any], Session], dict[str, Any] | None]


def _get_db_wall_clock(session: Session) -> datetime:
    """Retrieve current wall-clock time from the database.

    In PostgreSQL, clock_timestamp() advances in real time, unlike NOW()
    which is frozen at transaction start.
    """
    bind = session.get_bind()
    if bind.dialect.name == "postgresql":
        now = session.scalar(select(func.clock_timestamp()))
    else:
        now = datetime.now(timezone.utc)
    if now is not None and now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now or datetime.now(timezone.utc)


def _get_locked_task(session: Session, task_id: str) -> BackgroundTask | None:
    if session.get_bind().dialect.name == "sqlite":
        # SQLite has no row locks. Start its serialized write transaction before reading.
        session.execute(
            update(BackgroundTask)
            .where(BackgroundTask.id == task_id)
            .values(updated_at=BackgroundTask.updated_at)
        )
    return session.scalar(
        select(BackgroundTask)
        .where(BackgroundTask.id == task_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _lease_is_current(task: BackgroundTask, lease_token: str, now: datetime) -> bool:
    expires_at = task.lease_expires_at
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return (
        task.status == TaskStatus.RUNNING.value
        and task.lease_token == lease_token
        and expires_at is not None
        and expires_at > now
    )


def _dispatch_generation(updated_at: datetime) -> str:
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=timezone.utc)
    return updated_at.astimezone(timezone.utc).isoformat(timespec="microseconds")


def enqueue_task(
    session: Session,
    task_type: str,
    payload: dict[str, Any] | None = None,
    priority: int = 100,
    scheduled_at: datetime | None = None,
    idempotency_key: str | None = None,
    max_attempts: int = 3,
    backoff_base_seconds: int = 10,
    *,
    revive_existing: bool = True,
) -> tuple[BackgroundTask, bool]:
    """Enqueue a new background task with idempotency deduplication.

    Returns (task, created):
    - created=True: A new task row was inserted.
    - created=False: An existing task was returned due to idempotency deduplication.
    """
    now = _get_db_wall_clock(session)
    effective_scheduled_at = scheduled_at or now
    task_payload = dict(payload or {})
    task_payload.pop(_TASK_TRACE_KEY, None)
    trace_id = _task_trace(correlation_id_ctx.get())
    if trace_id is not None:
        task_payload[_TASK_TRACE_KEY] = trace_id

    values = dict(
        id=str(uuid4()),
        task_type=task_type,
        payload_json=task_payload,
        priority=priority,
        status=TaskStatus.PENDING.value,
        idempotency_key=idempotency_key,
        scheduled_at=effective_scheduled_at,
        attempts_count=0,
        max_attempts=max_attempts,
        backoff_base_seconds=backoff_base_seconds,
        created_at=now,
        updated_at=now,
    )
    if not idempotency_key:
        task = BackgroundTask(**values)
        session.add(task)
        session.flush()
        return task, True

    insert = sqlite_insert if session.get_bind().dialect.name == "sqlite" else postgres_insert
    task = session.scalar(
        insert(BackgroundTask)
        .values(**values)
        .on_conflict_do_nothing(index_elements=[BackgroundTask.idempotency_key])
        .returning(BackgroundTask)
    )
    if task is not None:
        return task, True

    existing = session.scalars(
        select(BackgroundTask)
        .where(BackgroundTask.idempotency_key == idempotency_key)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    if revive_existing and existing.status in (TaskStatus.FAILED.value, TaskStatus.CANCELLED.value, TaskStatus.PAUSED.value):
        existing.status = TaskStatus.PENDING.value
        existing.payload_json = task_payload
        existing.priority = priority
        existing.scheduled_at = effective_scheduled_at
        existing.attempts_count = 0
        existing.started_at = None
        existing.finished_at = None
        existing.worker_id = None
        existing.last_error = None
        existing.lease_token = None
        existing.lease_expires_at = None
        existing.result_json = None
        existing.updated_at = _get_db_wall_clock(session)
        session.flush()
    return existing, False


def claim_next_task(
    session: Session,
    worker_id: str,
    lease_duration_seconds: int = 60,
    max_claim_attempts: int = 5,
    *,
    delivery: QueueDelivery | None = None,
) -> tuple[BackgroundTask | None, str | None]:
    """Atomically claim the next eligible PENDING task using dialect-aware locking.

    Returns (task, lease_token) or (None, None).
    """
    bind = session.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"
    if is_sqlite and delivery is not None:
        # Serialize the generation check with the following conditional update.
        session.execute(update(BackgroundTask).where(false()).values(updated_at=BackgroundTask.updated_at))
    lease_token = str(uuid4())
    now = _get_db_wall_clock(session)
    new_lease = now + timedelta(seconds=lease_duration_seconds)

    for _ in range(max_claim_attempts if is_sqlite else 1):
        stmt = (
            select(BackgroundTask)
            .where(
                BackgroundTask.status == TaskStatus.PENDING.value,
                or_(
                    BackgroundTask.scheduled_at.is_(None),
                    BackgroundTask.scheduled_at <= now,
                ),
            )
            .order_by(BackgroundTask.priority.desc(), BackgroundTask.scheduled_at.asc())
            .limit(1)
        )
        if delivery is not None:
            stmt = stmt.where(BackgroundTask.id == delivery.task_id)
        if not is_sqlite:
            stmt = stmt.with_for_update(skip_locked=True)

        task = session.scalar(stmt)
        if task is None:
            return None, None
        if delivery is not None and _dispatch_generation(task.updated_at) != delivery.generation:
            return None, None

        if is_sqlite:
            # Atomic conditional update on SQLite to prevent race condition double claims
            updated_rows = session.execute(
                update(BackgroundTask)
                .where(
                    BackgroundTask.id == task.id,
                    BackgroundTask.status == TaskStatus.PENDING.value,
                )
                .values(
                    status=TaskStatus.RUNNING.value,
                    lease_token=lease_token,
                    worker_id=worker_id,
                    started_at=now,
                    lease_expires_at=new_lease,
                    attempts_count=BackgroundTask.attempts_count + 1,
                    updated_at=now,
                )
            ).rowcount
            if updated_rows > 0:
                session.refresh(task)
                return task, lease_token
            # Contention: another worker claimed this task, try next candidate
            continue

        task.status = TaskStatus.RUNNING.value
        task.lease_token = lease_token
        task.worker_id = worker_id
        task.started_at = now
        task.lease_expires_at = new_lease
        task.attempts_count += 1
        task.updated_at = now
        session.flush()
        return task, lease_token

    return None, None


def renew_task_lease(
    session: Session,
    task_id: str,
    lease_token: str,
    duration_seconds: int = 60,
) -> bool:
    """Extend runner lease expiry for active task. Returns True if lease renewed, False if fenced out."""
    task = _get_locked_task(session, task_id)
    now = _get_db_wall_clock(session)
    if task is None or not _lease_is_current(task, lease_token, now):
        return False
    task.lease_expires_at = now + timedelta(seconds=duration_seconds)
    task.updated_at = now
    session.flush()
    return True


def complete_task(
    session: Session,
    task_id: str,
    lease_token: str,
    worker_id: str,
    result_payload: dict[str, Any] | None = None,
    duration_ms: int = 0,
) -> bool:
    """Atomically complete a background task with strict lease fencing."""
    task = _get_locked_task(session, task_id)
    if task is None:
        raise LeaseFencingError(f"Task '{task_id}' no longer exists")
    now = _get_db_wall_clock(session)
    attempts = max(1, task.attempts_count)
    started = task.started_at or now

    if not _lease_is_current(task, lease_token, now):
        # Fenced out
        run_record = BackgroundTaskRun(
            id=str(uuid4()),
            task_id=task_id,
            attempt_number=attempts,
            worker_id=worker_id,
            started_at=started,
            finished_at=now,
            status=TaskRunStatus.FENCED_OUT.value,
            duration_ms=duration_ms,
            error_message="Lease fencing violation: worker token mismatch or expired lease",
        )
        session.add(run_record)
        session.flush()
        raise LeaseFencingError(
            f"Lease fencing error: Worker '{worker_id}' lost lease on task '{task_id}'"
        )

    task.status = TaskStatus.COMPLETED.value
    task.result_json = result_payload or {}
    task.finished_at = now
    task.lease_token = None
    task.lease_expires_at = None
    task.updated_at = now

    run_record = BackgroundTaskRun(
        id=str(uuid4()),
        task_id=task_id,
        attempt_number=attempts,
        worker_id=worker_id,
        started_at=started,
        finished_at=now,
        status=TaskRunStatus.SUCCEEDED.value,
        duration_ms=duration_ms,
        error_message=None,
    )
    session.add(run_record)
    session.flush()
    return True


def fail_task(
    session: Session,
    task_id: str,
    lease_token: str,
    worker_id: str,
    error: Exception | str,
    duration_ms: int = 0,
) -> bool:
    """Record task failure with lease fencing, bounded exponential backoff retry, or permanent failure."""
    error_msg = type(error).__name__ if isinstance(error, Exception) else error

    task = _get_locked_task(session, task_id)
    if task is None:
        return False

    now = _get_db_wall_clock(session)
    attempts = max(1, task.attempts_count)
    max_attempts = task.max_attempts
    started = task.started_at or now

    # Lease fencing check
    if not _lease_is_current(task, lease_token, now):
        run_record = BackgroundTaskRun(
            id=str(uuid4()),
            task_id=task_id,
            attempt_number=attempts,
            worker_id=worker_id,
            started_at=started,
            finished_at=now,
            status=TaskRunStatus.FENCED_OUT.value,
            duration_ms=duration_ms,
            error_message=f"Fenced out on failure: {error_msg}",
        )
        session.add(run_record)
        session.flush()
        raise LeaseFencingError(
            f"Lease fencing error: Worker '{worker_id}' lost lease on task '{task_id}'"
        )

    run_record = BackgroundTaskRun(
        id=str(uuid4()),
        task_id=task_id,
        attempt_number=attempts,
        worker_id=worker_id,
        started_at=started,
        finished_at=now,
        status=TaskRunStatus.FAILED.value,
        duration_ms=duration_ms,
        error_message=error_msg,
    )
    session.add(run_record)

    if attempts < max_attempts:
        # Exponential backoff with jitter
        delay = task.backoff_base_seconds * (2 ** (attempts - 1)) + random.uniform(0.1, 1.5)
        task.status = TaskStatus.PENDING.value
        task.scheduled_at = now + timedelta(seconds=delay)
        task.last_error = error_msg
        task.lease_token = None
        task.lease_expires_at = None
        task.updated_at = now
    else:
        # Permanent failure
        from backend.app.services.browser_dispatch import stop_unstarted_browser_task

        task.status = TaskStatus.FAILED.value
        task.finished_at = now
        task.last_error = error_msg
        task.lease_token = None
        task.lease_expires_at = None
        task.updated_at = now
        stop_unstarted_browser_task(session, task, now)

        audit = AuditEvent(
            id=str(uuid4()),
            event_type="TASK_PERMANENT_FAILURE",
            entity_type="BACKGROUND_TASK",
            entity_id=task_id,
            actor_type="WORKER",
            actor_id=worker_id,
            payload_json={
                "task_type": task.task_type,
                "attempts": attempts,
                "max_attempts": max_attempts,
                "error": error_msg,
            },
            created_at=now,
        )
        session.add(audit)

    session.flush()
    return True


def reap_zombies(session: Session, stale_threshold_seconds: int = 60) -> int:
    """Recover tasks abandoned by dead or partitioned workers whose lease has expired."""
    if session.get_bind().dialect.name == "sqlite":
        session.execute(update(BackgroundTask).where(false()).values(updated_at=BackgroundTask.updated_at))
    now = _get_db_wall_clock(session)

    stale_tasks = session.scalars(
        select(BackgroundTask).where(
            BackgroundTask.status == TaskStatus.RUNNING.value,
            BackgroundTask.lease_expires_at <= now,
        ).with_for_update(skip_locked=True).execution_options(populate_existing=True)
    ).all()

    reaped_count = 0
    for task in stale_tasks:
        reaped_count += 1
        run_record = BackgroundTaskRun(
            id=str(uuid4()),
            task_id=task.id,
            attempt_number=task.attempts_count,
            worker_id=task.worker_id or "unknown",
            started_at=task.started_at or now,
            finished_at=now,
            status=TaskRunStatus.INTERRUPTED.value,
            duration_ms=0,
            error_message="Worker lease expired; reclaimed by zombie reaper",
        )
        session.add(run_record)

        if task.attempts_count < task.max_attempts:
            delay = task.backoff_base_seconds * (2 ** task.attempts_count) + random.uniform(0.5, 2.0)
            task.status = TaskStatus.PENDING.value
            task.scheduled_at = now + timedelta(seconds=delay)
            task.lease_token = None
            task.lease_expires_at = None
            task.last_error = "REAPED_ZOMBIE_LEASE_EXPIRED"
            task.updated_at = now
        else:
            from backend.app.services.browser_dispatch import stop_unstarted_browser_task

            task.status = TaskStatus.FAILED.value
            task.finished_at = now
            task.lease_token = None
            task.lease_expires_at = None
            task.last_error = "REAPED_ZOMBIE_MAX_ATTEMPTS_EXCEEDED"
            task.updated_at = now
            stop_unstarted_browser_task(session, task, now)

            audit = AuditEvent(
                id=str(uuid4()),
                event_type="TASK_PERMANENT_FAILURE",
                entity_type="BACKGROUND_TASK",
                entity_id=task.id,
                actor_type="WORKER",
                actor_id=task.worker_id or "unknown",
                payload_json={
                    "task_type": task.task_type,
                    "attempts": task.attempts_count,
                    "max_attempts": task.max_attempts,
                    "error": "REAPED_ZOMBIE_MAX_ATTEMPTS_EXCEEDED",
                },
                created_at=now,
            )
            session.add(audit)

    # Reclaim stale active workers whose heartbeat has lapsed
    stale_cutoff = now - timedelta(seconds=stale_threshold_seconds)
    session.execute(
        update(BackgroundWorkerModel).where(
            BackgroundWorkerModel.status == WorkerStatus.ACTIVE.value,
            BackgroundWorkerModel.last_heartbeat_at <= stale_cutoff,
        ).values(status=WorkerStatus.STOPPED.value, current_task_id=None)
    )

    session.flush()
    return reaped_count


class BackgroundWorker:
    """Durable background worker engine executing local tasks."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        worker_id: str | None = None,
        lease_duration_seconds: int = 60,
        heartbeat_interval_seconds: float = 15.0,
        poll_interval_seconds: float = 1.0,
        zombie_reap_interval_seconds: float = 60.0,
        dispatch_queue: RedisQueue | None = None,
        on_queue_changed: Callable[[], None] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.worker_id = (
            worker_id or f"worker-{socket.gethostname()}-{os.getpid()}-{uuid4().hex[:8]}"
        )
        self.lease_duration_seconds = lease_duration_seconds
        self.heartbeat_interval_seconds = heartbeat_interval_seconds
        self.poll_interval_seconds = poll_interval_seconds
        self.zombie_reap_interval_seconds = zombie_reap_interval_seconds
        self._dispatch_queue = dispatch_queue
        self._on_queue_changed = on_queue_changed
        self._next_dispatch_at = 0.0
        self._redis_retry_at = 0.0

        self._status = WorkerStatus.STOPPED
        self._handlers: dict[str, TaskHandler] = {}
        self._current_lease: tuple[str, str] | None = None

        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._state_lock = threading.Lock()

        self._worker_thread: threading.Thread | None = None
        self._heartbeat_thread: threading.Thread | None = None
        self._last_zombie_reap = 0.0

        self._register_default_handlers()

    @property
    def status(self) -> WorkerStatus:
        with self._state_lock:
            return self._status

    def _register_default_handlers(self) -> None:
        from backend.app.services import browser_dispatch
        from backend.app.services.local_campaign import TASK_TYPE, run_campaign_task
        from backend.app.services import standing_lever

        self._handlers[browser_dispatch.TASK_TYPE] = browser_dispatch.run_browser_task
        self._handlers[browser_dispatch.INSPECT_TASK_TYPE] = browser_dispatch.run_candidate_inspection
        self._handlers[TASK_TYPE] = run_campaign_task
        self._handlers[standing_lever.TASK_TYPE] = standing_lever.run_delivery
        self._handlers["DISCOVERY_POLL"] = self._poll_scheduled_discovery
        self._handlers["MAINTENANCE_CHECKPOINT"] = self._inspect_checkpoints
        self._handlers["MAINTENANCE_RUNS"] = self._inspect_run_history

    def _poll_scheduled_discovery(self, payload: dict[str, Any], session: Session) -> dict[str, Any]:
        from backend.app.services.local_campaign import (
            campaign_poll_is_current, enqueue_discovered_campaign_scan, validate_campaign_discovery_request,
        )

        revision: int | None = None
        campaign_day = None
        campaign_request = None
        if "campaign_revision" in payload:
            value = payload.get("campaign_revision")
            try:
                day = payload.get("campaign_day")
                campaign_day = date.fromisoformat(day) if isinstance(day, str) else None
            except ValueError:
                campaign_day = None
            if campaign_day is None or type(value) is not int or not campaign_poll_is_current(session, value):
                return {"status": "SKIPPED", "reason": "CAMPAIGN_SETTINGS_CHANGED"}
            revision = value
            campaign_request = partial(validate_campaign_discovery_request, revision=revision)
            from backend.app.services.evidence_source_sync import await_campaign_evidence

            await_campaign_evidence(session)
        saved_results = payload.get("discovery_results")
        saved_results = {
            board_id: counts
            for board_id, counts in saved_results.items()
            if isinstance(counts, list) and len(counts) == 2
            and all(type(count) is int and count >= 0 for count in counts)
        } if isinstance(saved_results, dict) else {}
        live_enabled = is_live_discovery_enabled()
        if not live_enabled and not saved_results and campaign_day is None:
            return {"status": "SKIPPED", "reason": "LIVE_DISCOVERY_DISABLED"}
        if payload.get("dry_run"):
            return {"status": "SKIPPED", "reason": "DISCOVERY_DRY_RUN"}
        sources = list_registered_sources()
        requested_source = payload.get("source")
        if requested_source is not None:
            if requested_source not in sources:
                return {"status": "SKIPPED", "reason": "DISCOVERY_SOURCE_NOT_APPROVED"}
            sources = [requested_source]
        expected_run_id = payload.get("continuation_run_id")
        target_board = payload.get("subscription_id")
        if expected_run_id is not None and (not isinstance(expected_run_id, str) or not isinstance(target_board, str)):
            return {"status": "SKIPPED", "reason": "INVALID_DISCOVERY_CONTINUATION"}
        query = (
            select(EmployerSubscription.id, EmployerSubscription.source_name)
            .join(JobSource, JobSource.source_name == EmployerSubscription.source_name)
            .where(
                EmployerSubscription.is_enabled.is_(True),
                EmployerSubscription.source_name.in_(sources),
                JobSource.is_enabled.is_(True),
            )
            .order_by(EmployerSubscription.source_name, EmployerSubscription.id)
        )
        if expected_run_id is not None:
            query = query.where(EmployerSubscription.id == target_board)
        boards = session.execute(query).all() if live_enabled else []
        session.rollback()

        # Discovery commits a separately fenced run and each successful page.
        task_lease = session.info.get("background_task_lease")
        task_runs = payload.get("discovery_runs")
        if not isinstance(task_runs, dict):
            task_runs = {}
        completed = len(saved_results)
        ingested = sum(counts[0] for counts in saved_results.values())
        updated = sum(counts[1] for counts in saved_results.values())
        failed = skipped = deferred = 0
        continuations: list[tuple[str, str, DiscoveryRunResult, str | None]] = []
        for subscription_id, source_name in boards:
            if subscription_id in saved_results:
                continue
            if campaign_day is not None:
                current = campaign_poll_is_current(session, revision)
                session.rollback()
                if not current:
                    return {"status": "SKIPPED", "reason": "CAMPAIGN_SETTINGS_CHANGED"}
            resume_run_id = expected_run_id or task_runs.get(subscription_id)
            if not isinstance(resume_run_id, str):
                resume_run_id = None
            on_run_progress = None
            if task_lease is not None:
                on_run_progress = partial(self._remember_discovery_run, task_lease, subscription_id)
            try:
                with self.session_factory() as discovery:
                    result = self._poll_discovery_board(
                        discovery, source_name, subscription_id, resume_run_id, on_run_progress,
                        validate_request=campaign_request,
                    )
            except (JobDiscoveryError, SourceDisabledError):
                skipped += 1
                continue
            if result is None:
                skipped += 1
                continue
            if result.status == DiscoveryRunStatus.SUCCEEDED:
                completed += 1
            elif (
                result.error_code == "RATE_LIMIT_EXCEEDED"
                or (resume_run_id is not None and result.status == DiscoveryRunStatus.SKIPPED_CONCURRENT_LEASE)
            ):
                continuations.append((subscription_id, source_name, result, resume_run_id))
            elif result.status == DiscoveryRunStatus.SKIPPED_CONCURRENT_LEASE:
                skipped += 1
            else:
                failed += 1
            ingested += result.items_new_this_attempt
            updated += result.items_updated_this_attempt

        # Queue successor rows only after all board reads. The caller commits them with
        # parent settlement, or rolls them back if the parent task lost its lease.
        campaign_context = {"campaign_revision": revision, "campaign_day": campaign_day.isoformat()} if campaign_day else None
        for subscription_id, source_name, result, resume_run_id in continuations:
            if self._defer_discovery_board(session, source_name, subscription_id, result, resume_run_id,
                                           campaign_context=campaign_context):
                deferred += 1
            elif result.status == DiscoveryRunStatus.SKIPPED_CONCURRENT_LEASE:
                skipped += 1
            else:
                failed += 1

        if completed:
            status = "PARTIAL" if failed or deferred else "COMPLETED"
        elif deferred:
            status = "DEFERRED"
        else:
            status = "FAILED" if failed else "SKIPPED"
        report = {
            "status": status,
            "boards_completed": completed,
            "boards_failed": failed,
            "boards_skipped": skipped,
            "boards_deferred": deferred,
            "jobs_ingested": ingested,
            "jobs_updated": updated,
        }
        if campaign_day is not None and revision is not None:
            task = enqueue_discovered_campaign_scan(session, revision, campaign_day)
            if task is not None:
                report["campaign_scan_task_id"] = task.id
        return report

    @staticmethod
    def _remember_discovery_run(
        task_lease: tuple[str, str],
        subscription_id: str,
        session: Session,
        run_id: str,
        result: DiscoveryRunResult | None,
    ) -> None:
        task_id, lease_token = task_lease
        task = _get_locked_task(session, task_id)
        if task is None or not _lease_is_current(task, lease_token, _get_db_wall_clock(session)):
            raise LeaseFencingError("Discovery task lost its lease before recording run progress.")
        payload = dict(task.payload_json or {})
        key = "discovery_runs" if result is None else "discovery_results"
        progress = payload.get(key)
        progress = dict(progress) if isinstance(progress, dict) else {}
        progress[subscription_id] = run_id if result is None else [
            result.items_new_this_attempt, result.items_updated_this_attempt,
        ]
        payload[key] = progress
        task.payload_json = payload

    @staticmethod
    def _defer_discovery_board(
        session: Session,
        source_name: str,
        subscription_id: str,
        result: DiscoveryRunResult,
        expected_run_id: str | None,
        *,
        campaign_context: dict[str, Any] | None = None,
    ) -> bool:
        now = _get_db_wall_clock(session)
        observation = session.get(DiscoveryRun, result.run_id)
        if observation is None or observation.subscription_id != subscription_id or observation.finished_at is None:
            return False
        if result.status == DiscoveryRunStatus.SKIPPED_CONCURRENT_LEASE:
            subscription = session.get(EmployerSubscription, subscription_id)
            run = session.get(DiscoveryRun, expected_run_id) if expected_run_id else None
            if subscription is None or run is None or run.subscription_id != subscription_id:
                return False
            lease_until = subscription.lease_expires_at or now
            retry_at = max(now, lease_until.replace(tzinfo=lease_until.tzinfo or timezone.utc)) + timedelta(seconds=1)
        else:
            run = observation
            delay = result.retry_after_seconds
            if run.status != DiscoveryRunStatus.FAILED or run.error_code != "RATE_LIMIT_EXCEEDED" or delay is None:
                return False
            if not 0 < delay < THROTTLED_RUN_MAX_AGE.total_seconds():
                return False
            retry_at = max(now, run.finished_at.replace(tzinfo=run.finished_at.tzinfo or timezone.utc) + timedelta(seconds=delay))
        started_at = run.started_at.replace(tzinfo=run.started_at.tzinfo or timezone.utc)
        if retry_at >= started_at + THROTTLED_RUN_MAX_AGE:
            return False
        task_key = f"discovery:continue:{observation.id}:{observation.finished_at.isoformat()}"
        if campaign_context:
            task_key += f":campaign:{campaign_context['campaign_revision']}"
        queued, _ = enqueue_task(
            session,
            "DISCOVERY_POLL",
            {"source": source_name, "subscription_id": subscription_id, "continuation_run_id": run.id,
             **(campaign_context or {})},
            scheduled_at=retry_at,
            idempotency_key=task_key,
            revive_existing=False,
        )
        return queued.status in (TaskStatus.PENDING.value, TaskStatus.RUNNING.value)

    @staticmethod
    def _poll_discovery_board(
        session: Session,
        source_name: str,
        subscription_id: str,
        expected_run_id: str | None = None,
        on_run_progress: Callable[[Session, str, DiscoveryRunResult | None], None] | None = None,
        *,
        validate_request: Callable[[Session], None] | None = None,
    ) -> DiscoveryRunResult | None:
        source, subscription = verify_source_authorization_gate(session, source_name, subscription_id)
        assert subscription is not None
        require_public_board_authorization(source_name, subscription.employer_handle)
        interval = timedelta(seconds=source.min_poll_interval_seconds)
        session.rollback()
        with open_public_source(
            source_name, SourceRequestBudget(session.get_bind(), source_name, subscription_id, validate_request=validate_request)
        ) as adapter:
            checkpoint = get_subscription_checkpoint(session, subscription_id)
            if checkpoint is not None and checkpoint.last_successful_run_at is not None:
                latest = checkpoint.last_successful_run_at
                if latest.tzinfo is None:
                    latest = latest.replace(tzinfo=timezone.utc)
                if _get_db_wall_clock(session) - latest < interval:
                    return None
            session.rollback()
            return orchestrate_discovery_run(
                session, subscription_id, adapter, expected_run_id=expected_run_id, on_run_progress=on_run_progress,
            )

    @staticmethod
    def _inspect_checkpoints(_payload: dict[str, Any], session: Session) -> dict[str, Any]:
        now = _get_db_wall_clock(session)
        expired = session.scalar(
            select(func.count()).select_from(EmployerSubscription).where(EmployerSubscription.lease_expires_at <= now)
        )
        return {"status": "INSPECTED", "expired_subscription_leases": expired}

    @staticmethod
    def _inspect_run_history(payload: dict[str, Any], session: Session) -> dict[str, Any]:
        retention_days = payload.get("retention_days", 30)
        if type(retention_days) is not int or not 1 <= retention_days <= 3650:
            raise ValueError("Invalid task-history retention period")
        cutoff = _get_db_wall_clock(session) - timedelta(days=retention_days)
        older_runs = session.scalar(
            select(func.count()).select_from(BackgroundTaskRun).where(BackgroundTaskRun.finished_at < cutoff)
        )
        return {"status": "INSPECTED", "runs_older_than_retention": older_runs}

    def register_handler(self, task_type: str, handler: TaskHandler) -> None:
        """Register a callable handler for a specific task type."""
        self._handlers[task_type] = handler

    def start(self) -> None:
        """Initialize worker registration and start background execution and heartbeat threads."""
        with self._state_lock:
            if self._status != WorkerStatus.STOPPED:
                return
            self._status = WorkerStatus.ACTIVE
            self._stop_event.clear()
            self._pause_event.set()

        try:
            with self.session_factory() as session:
                self._record_heartbeat(session, None)
                session.commit()
        except SQLAlchemyError as exc:
            logger.warning("Could not register worker row (%s)", type(exc).__name__)

        self._heartbeat_thread = threading.Thread(
            target=self._heartbeat_loop,
            name=f"worker-heartbeat-{self.worker_id}",
            daemon=True,
        )
        self._worker_thread = threading.Thread(
            target=self._worker_loop,
            name=f"worker-loop-{self.worker_id}",
            daemon=True,
        )
        self._heartbeat_thread.start()
        self._worker_thread.start()
        logger.info("BackgroundWorker '%s' started.", self.worker_id)

    def pause(self) -> None:
        """Pause worker task claiming; active task runs to completion."""
        with self._state_lock:
            if self._status != WorkerStatus.ACTIVE:
                return
            self._status = WorkerStatus.PAUSED
            self._pause_event.clear()

        self._update_worker_row_status(WorkerStatus.PAUSED.value)
        logger.info("BackgroundWorker '%s' paused.", self.worker_id)

    def resume(self) -> None:
        """Resume worker task claiming from paused state."""
        with self._state_lock:
            if self._status != WorkerStatus.PAUSED:
                return
            self._status = WorkerStatus.ACTIVE
            self._pause_event.set()

        self._update_worker_row_status(WorkerStatus.ACTIVE.value)
        logger.info("BackgroundWorker '%s' resumed.", self.worker_id)

    def stop(self, drain_timeout_seconds: float = 5.0) -> None:
        """Gracefully drain active task and terminate background threads."""
        with self._state_lock:
            if self._status == WorkerStatus.STOPPED:
                return
            self._status = WorkerStatus.DRAINING

        self._update_worker_row_status(WorkerStatus.DRAINING.value)
        self._stop_event.set()
        self._pause_event.set()  # Unblock if paused

        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=drain_timeout_seconds)

        if self._heartbeat_thread and self._heartbeat_thread.is_alive():
            self._heartbeat_thread.join(timeout=2.0)

        with self._state_lock:
            self._status = WorkerStatus.STOPPED

        self._update_worker_row_status(WorkerStatus.STOPPED.value)
        logger.info("BackgroundWorker '%s' stopped.", self.worker_id)

    def _notify_queue_changed(self) -> None:
        if self._on_queue_changed is not None:
            try:
                self._on_queue_changed()
            except Exception as exc:
                logger.debug("Queue change notification failed (%s)", type(exc).__name__)

    def _defer_redis_retry(self) -> None:
        self._redis_retry_at = time.monotonic() + 5.0
        self._next_dispatch_at = 0.0

    def _receive_delivery(self, queue: RedisQueue) -> QueueDelivery | None:
        monotonic_now = time.monotonic()
        if monotonic_now >= self._next_dispatch_at:
            with self.session_factory() as session:
                now = _get_db_wall_clock(session)
                due = session.execute(
                    select(BackgroundTask.id, BackgroundTask.updated_at)
                    .where(BackgroundTask.status == TaskStatus.PENDING.value, BackgroundTask.scheduled_at <= now)
                    .order_by(BackgroundTask.priority.desc(), BackgroundTask.scheduled_at.asc())
                    .limit(32)
                ).all()
            for task_id, updated_at in due:
                queue.publish(task_id, _dispatch_generation(updated_at))
            self._next_dispatch_at = monotonic_now + self.poll_interval_seconds
        return queue.receive(self.worker_id)

    def _acknowledge(self, delivery: QueueDelivery) -> None:
        if self._dispatch_queue is not None:
            try:
                self._dispatch_queue.acknowledge(delivery)
            except RedisQueueUnavailable:
                self._defer_redis_retry()

    def run_once(self) -> bool:
        """Synchronously claim and execute at most one pending task.

        Returns True if a task was processed; False if no task was available.
        Ideal for deterministic test execution without background threads.
        """
        delivery = None
        if self._dispatch_queue is not None and time.monotonic() >= self._redis_retry_at:
            try:
                delivery = self._receive_delivery(self._dispatch_queue)
            except RedisQueueUnavailable:
                self._defer_redis_retry()
            else:
                if delivery is None:
                    return False
                try:
                    UUID(delivery.task_id)
                except ValueError:
                    self._acknowledge(delivery)
                    return False

        with self.session_factory() as session:
            task, lease_token = claim_next_task(
                session, self.worker_id, self.lease_duration_seconds, delivery=delivery,
            )
            if task is None or lease_token is None:
                obsolete = False
                if delivery is not None:
                    current = session.get(BackgroundTask, delivery.task_id)
                    obsolete = (
                        current is None
                        or current.status != TaskStatus.PENDING.value
                        or _dispatch_generation(current.updated_at) != delivery.generation
                    )
            else:
                task_id = task.id
                task_type = task.task_type
                payload_json = dict(task.payload_json or {})
                session.commit()

        if task is None or lease_token is None:
            if delivery is not None and obsolete:
                self._acknowledge(delivery)
            return False

        self._current_lease = (task_id, lease_token)
        self._notify_queue_changed()

        start_time = time.perf_counter()
        settled = False
        trace_id = _task_trace(payload_json.pop(_TASK_TRACE_KEY, None)) or task_id
        trace_context = correlation_id_ctx.set(trace_id)
        try:
            with self.session_factory() as session:
                handler = self._handlers.get(task_type)
                if handler is None:
                    raise TaskHandlerNotFoundError(
                        f"No handler registered for task type '{task_type}'"
                    )

                session.info["background_task_lease"] = (task_id, lease_token)
                result = handler(payload_json, session)
                duration_ms = int((time.perf_counter() - start_time) * 1000)

                complete_task(
                    session,
                    task_id=task_id,
                    lease_token=lease_token,
                    worker_id=self.worker_id,
                    result_payload=result,
                    duration_ms=duration_ms,
                )
                session.commit()
            settled = True
        except Exception as exc:
            duration_ms = int((time.perf_counter() - start_time) * 1000)
            try:
                with self.session_factory() as session:
                    try:
                        updated = fail_task(
                            session,
                            task_id=task_id,
                            lease_token=lease_token,
                            worker_id=self.worker_id,
                            error=exc,
                            duration_ms=duration_ms,
                        )
                    except LeaseFencingError:
                        # Preserve the fenced-out audit in its own transaction.
                        updated = False
                    session.commit()
                settled = updated
            except Exception as fail_exc:
                logger.warning("Error recording task failure (%s)", type(fail_exc).__name__)
        finally:
            self._current_lease = None
            correlation_id_ctx.reset(trace_context)

        if settled:
            if delivery is not None:
                self._acknowledge(delivery)
            self._notify_queue_changed()
        return True

    def get_status(self, session: Session | None = None) -> dict[str, Any]:
        """Report this worker's threads and its last durable heartbeat."""
        status = self.status.value
        heartbeat = None
        try:
            with (nullcontext(session) if session is not None else self.session_factory()) as reader:
                row = reader.get(BackgroundWorkerModel, self.worker_id)
                if row is not None:
                    heartbeat = row.last_heartbeat_at
                    if heartbeat.tzinfo is None:
                        heartbeat = heartbeat.replace(tzinfo=timezone.utc)
                if status in (WorkerStatus.ACTIVE.value, WorkerStatus.PAUSED.value):
                    if (
                        row is None or heartbeat is None or row.status != status
                        or not self._worker_thread or not self._worker_thread.is_alive()
                        or not self._heartbeat_thread or not self._heartbeat_thread.is_alive()
                        or _get_db_wall_clock(reader) - heartbeat >= timedelta(seconds=60)
                    ):
                        status = "UNAVAILABLE"
        except SQLAlchemyError:
            status = "UNAVAILABLE"
        return {
            "status": status,
            "last_heartbeat": heartbeat.isoformat() if heartbeat is not None else None,
            "active_tasks": 1 if self._current_lease else 0,
            "worker_id": self.worker_id,
        }

    def _worker_loop(self) -> None:
        """Continuous execution loop."""
        while not self._stop_event.is_set():
            self._pause_event.wait()
            if self._stop_event.is_set():
                break

            now_mono = time.monotonic()
            if now_mono - self._last_zombie_reap >= self.zombie_reap_interval_seconds:
                self._last_zombie_reap = now_mono
                try:
                    with self.session_factory() as session:
                        reaped = reap_zombies(session)
                        session.commit()
                    if reaped:
                        self._notify_queue_changed()
                except Exception as exc:
                    logger.debug("Zombie reap exception (%s)", type(exc).__name__)

            try:
                did_work = self.run_once()
                if not did_work:
                    self._stop_event.wait(timeout=self.poll_interval_seconds)
            except Exception as exc:
                logger.debug("Exception in worker loop (%s)", type(exc).__name__)
                self._stop_event.wait(timeout=self.poll_interval_seconds)

    def _heartbeat_loop(self) -> None:
        """Periodic heartbeat pulse renewing worker record and active task lease."""
        while not self._stop_event.is_set():
            self._stop_event.wait(timeout=self.heartbeat_interval_seconds)
            if self._stop_event.is_set():
                break

            try:
                with self.session_factory() as session:
                    lease = self._current_lease
                    if lease is not None:
                        renew_task_lease(session, *lease, self.lease_duration_seconds)
                    self._record_heartbeat(session, lease[0] if lease is not None else None)
                    session.commit()
            except Exception as exc:
                logger.debug("Heartbeat loop exception (%s)", type(exc).__name__)

    def _record_heartbeat(self, session: Session, current_task_id: str | None) -> None:
        """A later heartbeat can recover a registration missed during a database outage."""
        now = _get_db_wall_clock(session)
        row = session.get(BackgroundWorkerModel, self.worker_id)
        if row is None:
            row = BackgroundWorkerModel(
                worker_id=self.worker_id, hostname=socket.gethostname(), pid=os.getpid(), started_at=now,
            )
            session.add(row)
        row.last_heartbeat_at = now
        row.status = self.status.value
        row.current_task_id = current_task_id

    def _update_worker_row_status(self, status: str) -> None:
        """Update worker state in background_workers table."""
        try:
            with self.session_factory() as session:
                now = _get_db_wall_clock(session)
                session.execute(
                    update(BackgroundWorkerModel)
                    .where(BackgroundWorkerModel.worker_id == self.worker_id)
                    .values(status=status, last_heartbeat_at=now)
                )
                session.commit()
        except Exception as exc:
            logger.debug("Could not update worker row status (%s)", type(exc).__name__)
