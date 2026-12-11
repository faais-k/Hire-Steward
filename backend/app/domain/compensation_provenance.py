"""Provenance for source-reported salary ranges from approved job boards."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit
from uuid import UUID

from backend.app.domain.compensation import CompensationEvidence, EvidenceVerificationState, PayPeriod, ReportedCompensationStatus, validate_money
from backend.app.domain.job_posting import EMPLOYER_HANDLE_PATTERN, SHA256_HEX_PATTERN
from backend.app.domain.local_campaign import has_unpaid_indicator

ASHBY_ORIGIN = "https://api.ashbyhq.com"
LEVER_ORIGIN = "https://api.lever.co"
_METHOD = "ashby-public-salary-v1"
_LEVER_METHOD = "lever-public-salary-v1"
_LEVER_INTERVALS = {"per-year-salary": PayPeriod.YEAR, "per-month-salary": PayPeriod.MONTH}
MAX_AGE = timedelta(hours=24)


def ashby_board_url(board: str) -> str:
    return f"{ASHBY_ORIGIN}/posting-api/job-board/{board}?includeCompensation=true"


def lever_board_url(board: str) -> str:
    return f"{LEVER_ORIGIN}/v0/postings/{board}"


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
    return _capture_compensation(
        method=_METHOD, source_url=ashby_board_url(board), board=board, posting_id=posting_id,
        job_url=job_url, raw_hash=raw_hash, title=title, description=description,
        compensation=compensation, observed_at=observed_at,
    )


def _capture_compensation(
    *, method: str, source_url: str, board: str, posting_id: str, job_url: str | None, raw_hash: str,
    title: str, description: str, compensation: object, observed_at: datetime,
) -> dict | None:
    try:
        evidence = _canonical(compensation)
    except (TypeError, ValueError, RecursionError):
        return None
    if len(evidence.encode("utf-8")) > 32768:
        return None
    return {
        "method": method,
        "source_url": source_url,
        "board": board,
        "posting_id": posting_id,
        "raw_hash": raw_hash,
        "snapshot_digest": snapshot_digest(title, description, job_url),
        "observed_at": observed_at.isoformat(),
        "evidence": evidence,
        "evidence_digest": _digest(evidence),
    }


def _is_exact_lever_posting(board: str, posting_id: str, job_url: str | None) -> bool:
    try:
        return (
            EMPLOYER_HANDLE_PATTERN.fullmatch(board) is not None
            and str(UUID(posting_id)) == posting_id
            and job_url == f"https://jobs.lever.co/{board}/{posting_id}"
        )
    except ValueError:
        return False


def _lever_salary(compensation: object) -> tuple[Decimal, Decimal, PayPeriod]:
    if not isinstance(compensation, dict) or compensation.get("currency") != "INR":
        raise ValueError("Missing INR salary range")
    period = _LEVER_INTERVALS.get(compensation.get("interval"))
    minimum, maximum = compensation.get("min"), compensation.get("max")
    if period is None or type(minimum) not in (int, float) or type(maximum) not in (int, float):
        raise ValueError("Missing recurring period or numeric salary bounds")
    low, high = validate_money(Decimal(str(minimum))), validate_money(Decimal(str(maximum)))
    if low <= 0 or high < low:
        raise ValueError("Nonpositive or contradictory salary range")
    return low, high, period


def capture_lever_compensation(
    *, board: str, posting_id: str, job_url: str | None, raw_hash: str,
    title: str, description: str, compensation: object, observed_at: datetime,
) -> dict | None:
    if (
        not _is_exact_lever_posting(board, posting_id, job_url)
        or not SHA256_HEX_PATTERN.fullmatch(raw_hash)
        or observed_at.tzinfo is None
        or has_unpaid_indicator(title, description)
    ):
        return None
    try:
        _lever_salary(compensation)
    except (ValueError, TypeError, InvalidOperation, OverflowError):
        return None
    return _capture_compensation(
        method=_LEVER_METHOD, source_url=lever_board_url(board), board=board, posting_id=posting_id,
        job_url=job_url, raw_hash=raw_hash, title=title, description=description,
        compensation=compensation, observed_at=observed_at,
    )


def verify_lever_compensation(
    record: object, *, board: str, posting_id: str, job_url: str | None, raw_hash: str,
    title: str, description: str, now: datetime,
) -> tuple[CompensationEvidence | None, str]:
    if (
        not isinstance(record, dict) or record.get("method") != _LEVER_METHOD
        or record.get("source_url") != lever_board_url(board)
        or record.get("board") != board or record.get("posting_id") != posting_id
        or not _is_exact_lever_posting(board, posting_id, job_url)
        or not SHA256_HEX_PATTERN.fullmatch(raw_hash) or record.get("raw_hash") != raw_hash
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
        minimum, maximum, period = _lever_salary(json.loads(evidence))
        if has_unpaid_indicator(title, description):
            return None, "COMPENSATION_EVIDENCE_AMBIGUOUS"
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
