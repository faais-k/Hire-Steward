"""Typed provider operations and read scopes. Catalogue entries never grant authority."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel


class Operation(StrEnum):
    DISCOVER_LIST = "DISCOVER_LIST"
    DISCOVER_HIRING_POST = "DISCOVER_HIRING_POST"
    CHECK_LIVENESS = "CHECK_LIVENESS"
    INSPECT_FORM = "INSPECT_FORM"
    READ_QUESTIONS = "READ_QUESTIONS"
    UPLOAD = "UPLOAD"
    API_SUBMIT = "API_SUBMIT"
    EXTENSION_SUBMIT = "EXTENSION_SUBMIT"
    MANAGED_BROWSER_SUBMIT = "MANAGED_BROWSER_SUBMIT"
    EMAIL_SUBMIT = "EMAIL_SUBMIT"
    LOOKUP_RECEIPT = "LOOKUP_RECEIPT"
    HUMAN_ASSIST = "HUMAN_ASSIST"
    MANUAL_HANDOFF = "MANUAL_HANDOFF"
    PLATFORM_NATIVE = "PLATFORM_NATIVE"


class Principal(StrEnum):
    LOCAL_OPERATOR = "LOCAL_OPERATOR"
    CANDIDATE = "CANDIDATE"
    EMPLOYER = "EMPLOYER"
    PARTNER = "PARTNER"
    PLATFORM = "PLATFORM"


@dataclass(frozen=True, slots=True)
class ReadScope:
    provider: str
    tenant: str
    operation: Operation
    endpoint: str
    region: str = "global"
    channel: str = "PUBLIC_API"
    contract_version: str = "public-v1"


@dataclass(frozen=True, slots=True)
class ReadPermissionStamp:
    scope: ReadScope
    subscription_id: str
    revision: int


class CapabilityView(BaseModel):
    operation: Operation
    principal: Principal
    tier: Literal[1, 2, 3, 4, 5]
    channel: str
    state: Literal["AVAILABLE", "DISABLED", "REQUIRES_EXTERNAL_AUTHORITY", "UNSUPPORTED", "MANUAL_ONLY", "REVIEW_REQUIRED"]
    reason: str
    region: str | None = None
    tenant: str | None = None
    contract_version: str | None = None
    endpoint: str | None = None
    method: Literal["GET"] | None = None
    approved_at: datetime | None = None
    expires_at: datetime | None = None


class JobIdentityView(BaseModel):
    canonical_job_id: str | None
    state: Literal["UNRESOLVED", "POSSIBLE", "VERIFIED", "REJECTED"]
    verified_match_id: str | None = None
    related_posting_id: str | None = None
    provider: str | None = None
    region: str | None = None
    tenant: str | None = None
    native_posting_id: str | None = None
    reason: str
