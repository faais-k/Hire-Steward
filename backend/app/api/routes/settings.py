"""Unified user settings and search policy API routes (Stage 3 & Stage 7 Screen 7)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StrictInt, StrictStr
from sqlalchemy.orm import Session

from backend.app.api.dependencies import get_session, require_local_same_origin
from backend.app.api.schemas import (
    CompensationPreferenceView,
    DATABASE_UNAVAILABLE_RESPONSE,
    StrictRequest,
    error_response,
    parse_money_string,
)
from backend.app.domain.user_settings import UserSettingsError
from backend.app.services import user_settings as service

router = APIRouter(
    prefix="/api/v1/settings", tags=["Settings"], responses={503: DATABASE_UNAVAILABLE_RESPONSE}
)


class SettingsCompensationUpdate(StrictRequest):
    amount: StrictStr
    currency: Literal["INR"] = "INR"
    period: Literal["YEAR"] = "YEAR"
    version: int | None = None  # The read response may be sent back unchanged by a legacy client.


class UserSettingsUpdateRequest(BaseModel):
    target_roles: list[str] | None = None
    target_locations: list[str] | None = None
    workplace_arrangements: list[str] | None = None
    sponsorship_requirement: str | None = None
    visa_sponsorship_required: str | bool | None = None
    same_company_cooldown_days: int | None = None
    daily_application_cap: StrictInt | None = None
    auto_tailor_resume: bool | None = None
    auto_tailor_enabled: bool | None = None
    dry_run_simulation_mode: bool | None = None
    simulation_mode: bool | None = None
    ai_provider_mode: str | None = None
    ai_operation_mode: str | None = None
    ai_budget_limit_usd: float | None = None
    ai_budget_cap_usd: float | None = None
    allow_broadened_roles: bool | None = None
    minimum_compensation: SettingsCompensationUpdate | None = None
    remote_compensation_floor_inr_monthly: StrictStr | None = None
    onsite_hybrid_compensation_floor_inr_monthly: StrictStr | None = None


class UserSettingsResponse(BaseModel):
    target_roles: list[str]
    target_locations: list[str]
    workplace_arrangements: list[str]
    sponsorship_requirement: str
    same_company_cooldown_days: int
    daily_application_cap: int | None
    auto_tailor_resume: bool
    dry_run_simulation_mode: bool
    ai_provider_mode: str
    ai_budget_limit_usd: float
    allow_broadened_roles: bool
    minimum_compensation: CompensationPreferenceView
    remote_compensation_floor_inr_monthly: str | None
    onsite_hybrid_compensation_floor_inr_monthly: str | None
    visa_sponsorship_required: str
    auto_tailor_enabled: bool
    simulation_mode: bool
    ai_operation_mode: str
    ai_budget_cap_usd: float


def _enrich_settings_response(settings_dict: dict[str, Any]) -> dict[str, Any]:
    """Ensure both canonical keys and frontend aliases are present in responses."""
    enriched = dict(settings_dict)
    enriched["visa_sponsorship_required"] = settings_dict.get("sponsorship_requirement")
    enriched["auto_tailor_enabled"] = settings_dict.get("auto_tailor_resume")
    enriched["simulation_mode"] = settings_dict.get("dry_run_simulation_mode")
    enriched["ai_operation_mode"] = settings_dict.get("ai_provider_mode")
    enriched["ai_budget_cap_usd"] = settings_dict.get("ai_budget_limit_usd")
    return enriched


def _normalize_settings_payload(payload: UserSettingsUpdateRequest) -> dict[str, Any]:
    """Map alias field names to canonical domain settings keys."""
    raw = {k: v for k, v in payload.model_dump().items() if v is not None}
    if "daily_application_cap" in payload.model_fields_set:
        raw["daily_application_cap"] = payload.daily_application_cap
    updates: dict[str, Any] = {}

    # Map aliases
    if "visa_sponsorship_required" in raw and "sponsorship_requirement" not in raw:
        val = raw.pop("visa_sponsorship_required")
        if isinstance(val, bool):
            updates["sponsorship_requirement"] = "required" if val else "not_required"
        elif isinstance(val, str):
            updates["sponsorship_requirement"] = val
    elif "visa_sponsorship_required" in raw:
        raw.pop("visa_sponsorship_required")

    if "auto_tailor_enabled" in raw and "auto_tailor_resume" not in raw:
        updates["auto_tailor_resume"] = raw.pop("auto_tailor_enabled")
    elif "auto_tailor_enabled" in raw:
        raw.pop("auto_tailor_enabled")

    if "simulation_mode" in raw and "dry_run_simulation_mode" not in raw:
        updates["dry_run_simulation_mode"] = raw.pop("simulation_mode")
    elif "simulation_mode" in raw:
        raw.pop("simulation_mode")

    if "ai_operation_mode" in raw and "ai_provider_mode" not in raw:
        updates["ai_provider_mode"] = raw.pop("ai_operation_mode")
    elif "ai_operation_mode" in raw:
        raw.pop("ai_operation_mode")

    if "ai_budget_cap_usd" in raw and "ai_budget_limit_usd" not in raw:
        updates["ai_budget_limit_usd"] = raw.pop("ai_budget_cap_usd")
    elif "ai_budget_cap_usd" in raw:
        raw.pop("ai_budget_cap_usd")

    # Add remaining direct fields
    updates.update(raw)
    for name in ("remote_compensation_floor_inr_monthly", "onsite_hybrid_compensation_floor_inr_monthly"):
        if name in raw:
            updates[name] = parse_money_string(raw[name])
    if payload.minimum_compensation is not None:
        amount = payload.minimum_compensation.amount
        if amount.startswith("-"):
            raise ValueError("minimum compensation must be non-negative")
        updates["minimum_compensation"] = {"amount": parse_money_string(amount)}
    return updates


def _settings_unavailable(exc: UserSettingsError) -> HTTPException:
    code = exc.message.partition(":")[0]
    if code not in {"FAILED_TO_LOAD_SETTINGS", "FAILED_TO_LOAD_COMPENSATION_PREFERENCE", "FAILED_TO_PERSIST_SETTINGS"}:
        code = "SETTINGS_ERROR"
    return HTTPException(status_code=503, detail=code)


@router.get("", response_model=UserSettingsResponse)
def read_settings(
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        data = service.get_user_settings(session)
        return _enrich_settings_response(data)
    except UserSettingsError as exc:
        raise _settings_unavailable(exc) from exc


SETTINGS_UPDATE_ERRORS = {422: error_response("Invalid request shape or combined settings values.")}


@router.put("", response_model=UserSettingsResponse, responses=SETTINGS_UPDATE_ERRORS)
@router.patch("", response_model=UserSettingsResponse, responses=SETTINGS_UPDATE_ERRORS)
def update_settings(
    payload: UserSettingsUpdateRequest,
    session: Session = Depends(get_session),
    _guard: None = Depends(require_local_same_origin),
) -> dict[str, Any]:
    try:
        updates = _normalize_settings_payload(payload)
        updated = service.update_user_settings(session, updates)
        return _enrich_settings_response(updated)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except UserSettingsError as exc:
        raise _settings_unavailable(exc) from exc
