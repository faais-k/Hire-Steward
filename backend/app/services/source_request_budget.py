"""Commit public-source request permits before dispatch."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from math import ceil, isfinite

from sqlalchemy import Connection, Engine, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.db.models import JobSource, JobSourceRequestState
from backend.app.domain.job_posting import JobDiscoveryError, SourceNotApprovedError, SourceRateLimitError
from backend.app.domain.provider_capabilities import Operation, ReadPermissionStamp, ReadScope
from backend.app.services.job_discovery import _get_db_wall_clock, verify_source_authorization_gate
from backend.app.services.source_permissions import record_read_permission, utc


_DAY_SECONDS = 86400
_MAX_DAILY_REQUESTS = 300


def _state_unavailable() -> JobDiscoveryError:
    return JobDiscoveryError("Discovery request limits could not be checked.", "SOURCE_RATE_STATE_UNAVAILABLE")


class SourceRequestBudget:
    """One source's rolling minute/day limits across manual and scheduled discovery."""

    def __init__(
        self, bind: Engine | Connection, source_name: str, subscription_id: str,
        *, validate_request: Callable[[Session], None] | None = None, operation: Operation = Operation.DISCOVER_LIST,
    ) -> None:
        if not isinstance(bind, Engine):
            raise _state_unavailable()
        self._engine = bind
        self._source_name = source_name
        self._subscription_id = subscription_id
        self._validate_request = validate_request
        self._operation = operation

    @contextmanager
    def _transaction(self) -> Iterator[tuple[Session, JobSourceRequestState, float]]:
        try:
            with self._engine.connect() as connection:
                if connection.dialect.name == "postgresql":
                    connection.execution_options(isolation_level="READ COMMITTED")
                with Session(connection) as session, session.begin():
                    name = JobSource.source_name
                    if connection.dialect.name == "sqlite":
                        # Take the SQLite writer lock before reading the source history.
                        stmt = (
                            update(JobSource)
                            .where(name == self._source_name)
                            .values(updated_at=JobSource.updated_at)
                            .returning(name)
                        )
                    else:
                        stmt = select(name).where(name == self._source_name).with_for_update()
                    if session.scalar(stmt) is None:
                        raise SourceNotApprovedError("Discovery source is unavailable.")

                    state = session.get(JobSourceRequestState, self._source_name)
                    if state is None:
                        state = JobSourceRequestState(
                            source_name=self._source_name, request_times=[], blocked_until=0,
                        )
                        session.add(state)
                    yield session, state, _get_db_wall_clock(session).timestamp()
        except SQLAlchemyError:
            raise _state_unavailable() from None

    def claim(self, scope: ReadScope) -> ReadPermissionStamp:
        with self._transaction() as (session, state, now):
            source, subscription = verify_source_authorization_gate(session, self._source_name, self._subscription_id)
            assert subscription is not None
            if scope.operation != self._operation:
                raise JobDiscoveryError("Request does not match the approved operation", "SOURCE_OPERATION_NOT_ALLOWED")
            if self._validate_request is not None:
                self._validate_request(session)
            stamp = record_read_permission(session, source, subscription, scope, utc(_get_db_wall_clock(session)))
            timestamps = state.request_times
            if (
                not isinstance(timestamps, list)
                or len(timestamps) > _MAX_DAILY_REQUESTS
                or any(
                    type(stamp) not in (int, float) or not isfinite(stamp) or stamp < 0
                    for stamp in timestamps
                )
                or not isfinite(state.blocked_until)
            ):
                raise _state_unavailable()
            if state.blocked_until > now:
                raise SourceRateLimitError("Public source requested a pause", ceil(state.blocked_until - now))
            recent = sorted(stamp for stamp in timestamps if stamp > now - _DAY_SECONDS)
            if len(recent) >= _MAX_DAILY_REQUESTS:
                raise SourceRateLimitError("Daily discovery limit reached", ceil(_DAY_SECONDS - now + recent[0]))
            limit = min(120, source.rate_limit_requests_per_minute)
            if len(recent) >= limit and recent[-limit] > now - 60:
                raise SourceRateLimitError("Discovery rate limit reached", ceil(60 - now + recent[-limit]))
            state.request_times = [*recent, now]
            return stamp

    def pause(self, wait_seconds: int) -> None:
        with self._transaction() as (_session, state, now):
            state.blocked_until = max(state.blocked_until, now + wait_seconds)
