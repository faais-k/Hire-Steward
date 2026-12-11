from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import CompensationPreference, CompensationPreferenceAudit
from backend.app.domain.compensation import validate_money


def get_minimum_compensation(
    session: Session, *, lock: bool = False
) -> CompensationPreference:
    statement = select(CompensationPreference).where(CompensationPreference.id == 1)
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    preference = session.scalar(statement)
    if preference is None:
        raise RuntimeError("compensation preference is missing; apply database migrations")
    return preference


def set_minimum_compensation(
    session: Session, amount: Decimal
) -> CompensationPreference:
    amount = validate_money(amount, field_name="minimum compensation")
    ctx = session.begin_nested() if session.in_transaction() else session.begin()
    with ctx:
        preference = get_minimum_compensation(session, lock=True)
        previous_remote = preference.remote_compensation_floor_inr_monthly
        previous_onsite = preference.onsite_hybrid_compensation_floor_inr_monthly
        if preference.amount != amount or previous_remote is not None or previous_onsite is not None:
            previous_amount = preference.amount
            preference.amount = amount
            preference.remote_compensation_floor_inr_monthly = None
            preference.onsite_hybrid_compensation_floor_inr_monthly = None
            preference.version += 1
            session.add(
                CompensationPreferenceAudit(
                    preference_id=preference.id,
                    previous_amount=previous_amount,
                    new_amount=amount,
                    currency="INR",
                    period="YEAR",
                    settings_version=preference.version,
                    actor_type="local_api",
                    actor_id="local",
                )
            )
            from backend.app.services.audit import record_audit_event

            record_audit_event(
                session,
                event_type="COMPENSATION_PREFERENCE_UPDATED",
                entity_type="COMPENSATION_PREFERENCE",
                entity_id="1",
                payload_json={
                    "previous_amount": str(previous_amount),
                    "new_amount": str(amount),
                    "currency": "INR",
                    "period": "YEAR",
                    "version": preference.version,
                    **({"previous_workplace_floors_inr_monthly": {
                        "remote": str(previous_remote), "onsite_hybrid": str(previous_onsite),
                    }} if previous_remote is not None and previous_onsite is not None else {}),
                },
            )
            session.flush()
    return preference


def set_workplace_compensation_floors(
    session: Session, *, remote: Decimal | None = None, onsite_hybrid: Decimal | None = None,
) -> CompensationPreference:
    preference = get_minimum_compensation(session, lock=True)
    previous = (preference.remote_compensation_floor_inr_monthly, preference.onsite_hybrid_compensation_floor_inr_monthly)
    remote = remote if remote is not None else previous[0]
    onsite_hybrid = onsite_hybrid if onsite_hybrid is not None else previous[1]
    if remote is None or onsite_hybrid is None:
        raise ValueError("Both workplace compensation floors are required to replace a universal minimum")
    remote = validate_money(remote, field_name="remote monthly compensation floor")
    onsite_hybrid = validate_money(onsite_hybrid, field_name="onsite/hybrid monthly compensation floor")
    validate_money(remote * 12, field_name="annualized remote compensation floor")
    validate_money(onsite_hybrid * 12, field_name="annualized onsite/hybrid compensation floor")
    if (remote, onsite_hybrid) == previous:
        return preference

    preference.remote_compensation_floor_inr_monthly = remote
    preference.onsite_hybrid_compensation_floor_inr_monthly = onsite_hybrid
    preference.version += 1
    from backend.app.services.audit import record_audit_event

    record_audit_event(
        session, event_type="WORKPLACE_COMPENSATION_FLOORS_UPDATED", entity_type="COMPENSATION_PREFERENCE",
        entity_id="1", payload_json={"remote_amount": str(remote), "onsite_hybrid_amount": str(onsite_hybrid),
                                     "currency": "INR", "period": "MONTH", "version": preference.version},
    )
    return preference
