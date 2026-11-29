"""Durable spending authority for AI dispatch."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from hashlib import sha256
from math import isfinite

from sqlalchemy import Engine, case, func, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.db.models import AiSpendApproval, UserSettingsModel
from backend.app.domain.user_settings import UserSettings
from backend.app.evaluation.budget import MICROS_PER_USD, BudgetExceededError, BudgetSummary
from backend.app.services.user_settings import get_or_create_settings_record


def _micros(amount: float, *, round_up: bool = False) -> int:
    if not isfinite(amount) or amount < 0:
        raise BudgetExceededError("Spend amount must be finite and nonnegative.")
    rounding = ROUND_CEILING if round_up else ROUND_FLOOR
    return int((Decimal(str(amount)) * MICROS_PER_USD).to_integral_value(rounding=rounding))


def _digest(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


@contextmanager
def _transaction(session: Session) -> Iterator[Session]:
    """Commit only spend records, independently of application data in the caller."""
    try:
        bind = session.get_bind()
        if not isinstance(bind, Engine):
            raise BudgetExceededError("Durable spend requires a database engine.")
        with bind.connect() as connection:
            if connection.dialect.name == "postgresql":
                # Override the caller's connection setting before opening the billing transaction.
                connection.execution_options(isolation_level="READ COMMITTED")
            with Session(connection) as billing, billing.begin():
                yield billing
    except (AttributeError, SQLAlchemyError):
        raise BudgetExceededError("Spend authority is unavailable.") from None


def _cap(session: Session, *, lock: bool = False) -> int:
    settings = UserSettingsModel
    current = settings.id == "default"
    if lock and session.get_bind().dialect.name == "sqlite":
        # Acquire SQLite's writer lock before reading the total liability.
        stmt = (
            update(settings)
            .where(current)
            .values(ai_budget_limit_usd=settings.ai_budget_limit_usd, updated_at=settings.updated_at)
            .returning(settings.ai_budget_limit_usd)
        )
    else:
        stmt = select(settings.ai_budget_limit_usd).where(current)
        if lock:
            stmt = stmt.with_for_update()
    value = session.scalar(stmt)
    if value is None and lock:
        try:
            with session.begin_nested():
                get_or_create_settings_record(session)
        except IntegrityError:
            # Another transaction created the canonical settings row.
            pass
        value = session.scalar(stmt)
        if value is None:
            raise BudgetExceededError("Spend authority is unavailable.")
    return _micros(value if value is not None else UserSettings().ai_budget_limit_usd)


def _totals(session: Session) -> tuple[int, int]:
    held, settled = session.execute(
        select(
            func.coalesce(
                func.sum(case((AiSpendApproval.settled_micros.is_(None), AiSpendApproval.reserved_micros))),
                0,
            ),
            func.coalesce(func.sum(AiSpendApproval.settled_micros), 0),
        )
    ).one()
    return int(held), int(settled)


def get_summary(session: Session) -> BudgetSummary:
    cap = _cap(session)
    held, settled = _totals(session)
    remaining = max(0, cap - held - settled)
    return BudgetSummary(
        budget_cap_usd=cap / MICROS_PER_USD,
        committed_spend_usd=settled / MICROS_PER_USD,
        active_reservations_usd=held / MICROS_PER_USD,
        total_liability_usd=(held + settled) / MICROS_PER_USD,
        remaining_budget_usd=remaining / MICROS_PER_USD,
        is_exhausted=remaining == 0,
    )


def _require_headroom(session: Session, amount: int, *, paid: bool) -> None:
    cap = _cap(session, lock=True)
    held, settled = _totals(session)
    if (paid and cap == 0) or held + settled + amount > cap:
        raise BudgetExceededError("The configured budget has insufficient remaining headroom.")


def record_approval(
    session: Session, token: str, provider: str, task: str,
    estimated_cost_usd: float, approved_at: datetime, expires_at: datetime,
) -> None:
    amount = _micros(estimated_cost_usd)
    with _transaction(session) as billing:
        _require_headroom(billing, amount, paid=amount > 0 or provider not in {"offline_mock", "ollama"})
        billing.add(AiSpendApproval(
            token_digest=_digest(token),
            provider=provider,
            task=task,
            approved_micros=amount,
            approved_at=approved_at,
            expires_at=expires_at,
        ))


def reserve(
    session: Session, token: str | None, provider: str, task: str, estimated_cost_usd: float,
) -> bool:
    if not token:
        return False
    amount = _micros(estimated_cost_usd, round_up=True)
    with _transaction(session) as billing:
        _require_headroom(billing, amount, paid=True)
        reserved = billing.scalar(
            update(AiSpendApproval)
            .where(
                AiSpendApproval.token_digest == _digest(token),
                AiSpendApproval.provider == provider,
                AiSpendApproval.task == task,
                AiSpendApproval.expires_at > datetime.now(timezone.utc),
                AiSpendApproval.approved_micros >= amount,
                AiSpendApproval.reserved_micros.is_(None),
            )
            .values(reserved_micros=amount)
            .returning(AiSpendApproval.token_digest)
        )
    return reserved is not None


def reconcile(session: Session, token: str, actual_cost_usd: float) -> None:
    amount = _micros(actual_cost_usd, round_up=True)
    with _transaction(session) as billing:
        _cap(billing, lock=True)
        billing.execute(
            update(AiSpendApproval)
            .where(
                AiSpendApproval.token_digest == _digest(token),
                AiSpendApproval.reserved_micros.is_not(None),
                AiSpendApproval.settled_micros.is_(None),
            )
            .values(settled_micros=amount)
        )
