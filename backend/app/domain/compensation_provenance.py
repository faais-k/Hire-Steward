"""Provenance for a source-reported salary range from an approved Ashby board."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit
from uuid import UUID

from backend.app.domain.compensation import CompensationEvidence, EvidenceVerificationState, PayPeriod, ReportedCompensationStatus, validate_money

ASHBY_ORIGIN = "https://api.ashbyhq.com"
_METHOD = "ashby-public-salary-v1"
MAX_AGE = timedelta(hours=24)


def ashby_board_url(board: str) -> str:
    return f"{ASHBY_ORIGIN}/posting-api/job-board/{board}?includeCompensation=true"


def hosted_posting_id(board: str, url: object) -> str | None:
    if not isinstance(url, str):
        return None
    try:
        parsed = urlsplit(url)
        parts = parsed.path.strip("/").split("/")
        if (
            parsed.scheme != "https" or parsed.netloc != "jobs.ashbyhq.com"
            or parsed.query or parsed.fragment or len(parts) != 2 or parts[0] != board
        ):
            return None
        identifier = str(UUID(parts[1]))
        return identifier if identifier == parts[1] else None
    except ValueError:
        return None


def _canonical(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(serialized: str) -> str:
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def snapshot_digest(title: str, description: str, job_url: str | None) -> str:
    return _digest(_canonical([title, description, job_url]))


def capture_ashby_compensation(
    *, board: str, posting_id: str, job_url: str | None, raw_hash: str,
    title: str, description: str, compensation: object, observed_at: datetime,
) -> dict | None:
    if hosted_posting_id(board, job_url) != posting_id or not isinstance(compensation, dict):
        return None
    try:
        evidence = _canonical(compensation)
    except (TypeError, ValueError, RecursionError):
        return None
    if len(evidence.encode("utf-8")) > 32768:
        return None
    return {
        "method": _METHOD,
        "source_url": ashby_board_url(board),
        "board": board,
        "posting_id": posting_id,
        "raw_hash": raw_hash,
        "snapshot_digest": snapshot_digest(title, description, job_url),
        "observed_at": observed_at.isoformat(),
        "evidence": evidence,
        "evidence_digest": _digest(evidence),
    }


def _parse_salary_components(items: object) -> set[tuple[Decimal, Decimal, PayPeriod]]:
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise ValueError("Invalid salary components")
    result: set[tuple[Decimal, Decimal, PayPeriod]] = set()
    for item in items:
        if item.get("compensationType") != "Salary":
            continue
        period = {"1 YEAR": PayPeriod.YEAR, "1 MONTH": PayPeriod.MONTH}.get(item.get("interval"))
        if period is None or item.get("currencyCode") != "INR":
            raise ValueError("Unsupported salary period or currency")
        minimum, maximum = item.get("minValue"), item.get("maxValue")
        if type(minimum) not in (int, float) or type(maximum) not in (int, float):
            raise ValueError("Missing salary bounds")
        low, high = validate_money(Decimal(str(minimum))), validate_money(Decimal(str(maximum)))
        if low <= 0 or high < low:
            raise ValueError("Nonpositive or contradictory salary range")
        result.add((low, high, period))
    return result


def verify_ashby_compensation(
    record: object, *, board: str, posting_id: str, job_url: str | None, raw_hash: str,
    title: str, description: str, now: datetime,
) -> tuple[CompensationEvidence | None, str]:
    if (
        not isinstance(record, dict) or record.get("method") != _METHOD
        or record.get("source_url") != ashby_board_url(board)
        or record.get("board") != board or record.get("posting_id") != posting_id
        or hosted_posting_id(board, job_url) != posting_id or record.get("raw_hash") != raw_hash
        or record.get("snapshot_digest") != snapshot_digest(title, description, job_url)
    ):
        return None, "COMPENSATION_PROVENANCE_REQUIRED"
    try:
        observed_at = datetime.fromisoformat(record["observed_at"])
        if observed_at.tzinfo is None or now - observed_at > MAX_AGE or observed_at > now:
            return None, "COMPENSATION_PROVENANCE_STALE"
        evidence = record["evidence"]
        if not isinstance(evidence, str) or len(evidence.encode("utf-8")) > 32768 or _digest(evidence) != record.get("evidence_digest"):
            return None, "COMPENSATION_PROVENANCE_REQUIRED"
        body = json.loads(evidence)
        if not isinstance(body, dict):
            return None, "COMPENSATION_EVIDENCE_AMBIGUOUS"
        ranges = _parse_salary_components(body.get("summaryComponents", []))
        tiers = body.get("compensationTiers", [])
        if not isinstance(tiers, list):
            return None, "COMPENSATION_EVIDENCE_AMBIGUOUS"
        for tier in tiers:
            tier_ranges = _parse_salary_components(tier.get("components")) if isinstance(tier, dict) else set()
            if not tier_ranges:
                return None, "COMPENSATION_EVIDENCE_AMBIGUOUS"
            ranges |= tier_ranges
        unpaid = re.search(
            r"\bunpaid\b|\bvolunteer position\b|\bno salary\b|\bcollege credit only\b|\b0 stipend\b",
            f"{title}\n{description}", re.I,
        )
        if len(ranges) != 1 or unpaid:
            return None, "COMPENSATION_EVIDENCE_AMBIGUOUS"
        minimum, maximum, period = ranges.pop()
    except (ValueError, TypeError, KeyError, InvalidOperation, OverflowError, RecursionError):
        return None, "COMPENSATION_EVIDENCE_AMBIGUOUS"
    return CompensationEvidence(
        reported_status=ReportedCompensationStatus.PAID,
        verification_state=EvidenceVerificationState.VERIFIED,
        currency="INR",
        period=period,
        minimum_amount=minimum,
        maximum_amount=maximum,
        recurring=True,
    ), "VERIFIED"
