"""Review and settle one browser delivery through the approved HTML form contract."""

from base64 import b64decode, b64encode
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import hmac
import json
import logging
import os
from pathlib import Path
from queue import Empty, Queue
import re
from secrets import token_bytes
import subprocess
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore, Thread
import time
from typing import BinaryIO, Literal
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.app.db.models import (
    AuditEvent, BackgroundTask, BrowserDispatch, BrowserQuestionReview, CandidateProfile, CompensationPreference, EmployerSubscription, GmailDispatch, JobPosting, JobSource,
    LeverDispatch, SubmissionPlanModel, TrackedApplication,
)
from backend.app.domain.application_tracking import SubmissionConfirmRequest
from backend.app.services.application_form_permissions import FormChannel, permitted_form
from backend.app.services.application_tracking import confirm_application_submission
from backend.app.services.audit import record_audit_event
from backend.app.services.background_worker import _get_db_wall_clock, _lease_is_current, enqueue_task
from backend.app.services.browser_process import fence_browser_process
from backend.app.services.form_intervention import ChromeFormAction, current_question, may_save_local_answer, record_form_intervention
from backend.app.services.job_discovery import get_recent_public_observation
from backend.app.services.packet_pdf import PacketPdfError, render_packet_pdf
from backend.app.services.preferences import get_minimum_compensation
from backend.app.services.simulation_service import SimulationError, SimulationNotFoundError, load_authorized_packet
from backend.app.services.submission_eligibility import evaluate_daily_application_cap
from backend.app.services.submission_orchestrator import (
    SubmissionLedgerError, close_unstarted_browser_claim, delivery_history, issue_permit, lock_submission_workspace,
    reserve_delivery, settle_delivery,
)


_EXECUTOR = Path(__file__).resolve().parents[3] / "frontend/server/browser-executor.mjs"
_REVIEW_KEY = token_bytes(32)
_REVIEW_TTL = 300
_DIGEST = re.compile(r"[a-f0-9]{64}")
_TARGET = re.compile(r"http://127\.0\.0\.1:([1-9][0-9]{3,4})(/[A-Za-z0-9/_-]{1,200})")
_EXECUTOR_ENV = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE", "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)"}
_BROWSER_SLOT = BoundedSemaphore(1)
_POST_BUDGET = 8
_TRACE_BYTES = 16_384
_TRACE_EVENT = re.compile(
    rb"HS_BROWSER_TRACE (chrome_launch|browser_session|chrome_close) "
    rb"(started|ready|executable_unavailable|shared_library_missing|sandbox_failed|launch_timeout|"
    rb"launch_failed|session_failed|close_failed) ([0-9]{1,6})"
)
_MODULE_FAILURE = re.compile(
    rb"^Error \[(?:ERR_MODULE_NOT_FOUND|ERR_PACKAGE_PATH_NOT_EXPORTED|ERR_UNKNOWN_FILE_EXTENSION|"
    rb"ERR_UNSUPPORTED_DIR_IMPORT|ERR_REQUIRE_ESM)\]:", re.MULTILINE,
)
_ASSISTANCE_REASONS = frozenset({
    "BROWSER_LOGIN_REQUIRED", "BROWSER_SESSION_EXPIRED", "BROWSER_MFA_REQUIRED", "BROWSER_OTP_REQUIRED", "BROWSER_CAPTCHA_REQUIRED",
})
_REVIEW_AGAIN_REASONS = _ASSISTANCE_REASONS | {
    "BROWSER_FORM_REVIEW_REQUIRED", "BROWSER_FORM_VALIDATION_FAILED", "BROWSER_FORM_UNAVAILABLE",
    "BROWSER_EXECUTOR_UNAVAILABLE", "BROWSER_FORM_TIMEOUT", "BROWSER_WORKER_INTERRUPTED_BEFORE_POST",
    "SUBMISSION_PERMIT_UNAVAILABLE", "BROWSER_SCREENING_ANSWER_REQUIRED", "BROWSER_CANDIDATE_PERMISSION_REQUIRED",
    "DAILY_APPLICATION_CAP_REACHED",
}
_CHROME_ANSWER_CATEGORIES = frozenset({"general", "situational", "behavioral", "technical", "experience", "skills", "projects", "project"})
_CHROME_SENSITIVE_QUESTION = re.compile(
    r"citizenship|work authori[sz]ation|authori[sz]ed to work|visa|sponsor|disabilit|gender|race|ethnic|veteran|"
    r"date of birth|\bage\b|criminal|conviction|background check|legal|terms|agreement|"
    r"salary history|social security|\bssn\b|national id|marital|medical|religion|"
    r"agree to|consent to|certify that|legally",
    re.IGNORECASE,
)
TASK_TYPE = "BROWSER_APPLICATION_DISPATCH"
INSPECT_TASK_TYPE = "CANDIDATE_FORM_INSPECTION"
INSPECT_TASK_PREFIX = "hire-steward:candidate-form:"
_SCREENING_CONTRACT = "hosted-screening-v1"
_CANDIDATE_PERMISSION_EVENT = "BROWSER_FORM_PERMISSION_CHANGED"
SiteAction = Literal["INSPECT", "SUBMIT", "REVOKE"]


class BrowserDispatchError(Exception):
    def __init__(self, code: str, http_status: int = 409) -> None:
        super().__init__(code)
        self.code = code
        self.http_status = http_status


def configured_target(session: Session) -> str | None:
    """This release permits browser egress only from an isolated verification workspace."""
    if os.getenv("HIRE_STEWARD_BROWSER_STOP", "").lower() == "true":
        return None
    url = session.get_bind().url
    if not (url.database in {"jobpilot_test", "jobpilot_e2e"} or (url.get_backend_name() == "sqlite" and url.database in {None, ":memory:"})):
        return None
    target = os.getenv("HIRE_STEWARD_BROWSER_TEST_TARGET", "")
    match = _TARGET.fullmatch(target)
    return target if match and 1024 <= int(match[1]) <= 65535 else None


def controlled_posting_matches(posting: JobPosting) -> bool:
    return os.getenv("HIRE_STEWARD_BROWSER_TEST_POSTING") == f"{posting.posting_id}:{posting.current_raw_hash}"


@dataclass(frozen=True)
class BrowserPacket:
    posting_id: str
    application_id: str
    application_version: int
    target: str
    fingerprint: str
    resume: str = field(repr=False)
    cover_letter: str = field(repr=False)
    inputs: dict[str, object] = field(repr=False)
    permission_deadline_ms: int | None = None


def _prepare(
    session: Session, plan_id: str, *, claim_id: str | None = None, channel: FormChannel = "MANAGED_BROWSER",
    site_action: Literal["INSPECT", "SUBMIT"] | None = "INSPECT",
) -> BrowserPacket:
    target = configured_target(session) if channel == "MANAGED_BROWSER" else None
    if target is None and not os.getenv("HIRE_STEWARD_APPLICATION_FORM_PERMISSIONS"):
        raise BrowserDispatchError("BROWSER_SUBMISSION_DISABLED", 403)
    if claim_id:
        session.scalar(select(EmployerSubscription.id)
            .join(JobSource, JobSource.source_name == EmployerSubscription.source_name)
            .join(JobPosting, JobPosting.subscription_id == EmployerSubscription.id)
            .join(SubmissionPlanModel, SubmissionPlanModel.job_posting_id == JobPosting.id)
            .where(SubmissionPlanModel.id == plan_id)
            .with_for_update(read=True, of=(EmployerSubscription, JobSource)))
    try:
        plan, tracked, posting = load_authorized_packet(session, plan_id, exclude_browser_dispatch_id=claim_id)
    except SimulationNotFoundError as exc:
        raise BrowserDispatchError(exc.code, 404) from None
    except SimulationError as exc:
        raise BrowserDispatchError(exc.code) from None
    if target is not None and not controlled_posting_matches(posting):
        raise BrowserDispatchError("BROWSER_POSTING_NOT_AUTHORIZED", 403)
    observation = get_recent_public_observation(session, posting, lock_witness=claim_id is not None)
    if observation is None:
        raise BrowserDispatchError("BROWSER_POSTING_NOT_VERIFIED")
    snapshot, subscription, witness = observation
    contract = None
    if target is None:
        contract = permitted_form(channel, posting, snapshot, subscription)
        if contract is None or contract.expires_at.timestamp() <= time.time() + _POST_BUDGET:
            raise BrowserDispatchError("BROWSER_POSTING_NOT_AUTHORIZED", 403)
        target = contract.url
    screening = contract is not None and channel == "MANAGED_BROWSER" and contract.contract == _SCREENING_CONTRACT
    if plan.answers_json and channel != "CHROME_ASSISTED" and not screening:
        raise BrowserDispatchError("BROWSER_QUESTIONS_REQUIRE_HANDOFF")
    for model in (GmailDispatch, LeverDispatch):
        if session.scalar(select(model.id).where(model.posting_id == posting.id, model.status != "REJECTED")):
            raise BrowserDispatchError("APPLICATION_ALREADY_CLAIMED_BY_ANOTHER_CHANNEL")
    profile = session.get(CandidateProfile, "default", populate_existing=True, with_for_update={"read": True})
    email = (profile.contact_info or {}).get("email") if profile else None
    if not profile or not profile.name.strip() or not isinstance(email, str) or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise BrowserDispatchError("BROWSER_APPLICANT_CONTACT_REQUIRED", 422)
    assert plan.resume_markdown is not None and plan.cover_letter_markdown is not None
    try:
        resume, cover = render_packet_pdf(plan.resume_markdown), render_packet_pdf(plan.cover_letter_markdown)
    except PacketPdfError:
        raise BrowserDispatchError("BROWSER_ATTACHMENT_INVALID", 422) from None
    binding = [
        plan.id, plan.packet_sha256, tracked.id, tracked.version, witness, subscription.id, subscription.employer_handle,
        posting.posting_id, target, profile.revision, profile.name, email, sha256(resume).hexdigest(), sha256(cover).hexdigest(),
    ]
    transport: dict[str, object] = {}
    if contract is not None:
        binding.append(contract.model_dump(mode="json", exclude_defaults=True))
        if channel == "MANAGED_BROWSER":
            transport["contract"] = contract.contract
        if screening:
            transport["screening_answers"] = _chrome_approved_answers(plan.answers_json, include=True)
    fingerprint = sha256(json.dumps(binding).encode()).hexdigest()
    deadline = int(contract.expires_at.timestamp() * 1000) if contract else None
    if screening and site_action is not None:
        grant = _current_site_permission(session, plan_id, fingerprint)
        if grant is None or (site_action == "SUBMIT" and grant.payload_json["action"] != "SUBMIT"):
            raise BrowserDispatchError("BROWSER_CANDIDATE_PERMISSION_REQUIRED", 403)
        if site_action == "SUBMIT" and not evaluate_daily_application_cap(
            session, exclude_browser_dispatch_id=claim_id, default_limit=5,
        ):
            raise BrowserDispatchError("DAILY_APPLICATION_CAP_REACHED")
        assert deadline is not None
        deadline = min(deadline, grant.payload_json["expires_at_ms"])
        fingerprint = sha256(f"{fingerprint}:{grant.id}".encode()).hexdigest()
    return BrowserPacket(
        posting.id, tracked.id, tracked.version, target, fingerprint, plan.resume_markdown, plan.cover_letter_markdown,
        {"url": target, "employer": subscription.employer_handle, "posting": posting.posting_id, "name": profile.name,
         "email": email, "resume": b64encode(resume).decode(), "cover_letter": b64encode(cover).decode(), **transport},
        deadline,
    )


def _latest_site_permission(session: Session, plan_id: str) -> AuditEvent | None:
    return session.scalar(select(AuditEvent).where(
        AuditEvent.entity_type == "SUBMISSION_PLAN", AuditEvent.entity_id == plan_id,
        AuditEvent.event_type == _CANDIDATE_PERMISSION_EVENT,
    ).order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(1))


def _current_site_permission(session: Session, plan_id: str, scope: str) -> AuditEvent | None:
    grant = _latest_site_permission(session, plan_id)
    details = grant.payload_json if grant else {}
    expiry = details.get("expires_at_ms")
    if (details.get("scope") == scope and details.get("action") in {"INSPECT", "SUBMIT"}
            and type(expiry) is int and expiry > int((time.time() + _POST_BUDGET) * 1000)):
        return grant
    return None


def site_permission_status(session: Session, plan_id: str) -> dict:
    latest = _latest_site_permission(session, plan_id)
    existing = find_dispatch(session, plan_id)
    own_claim = existing.id if existing and existing.plan_id == plan_id and existing.status in {"QUEUED", "CLAIMED"} else None
    # A queued claim can block a new review. Still expose the stop control.
    try:
        packet = _prepare(session, plan_id, claim_id=own_claim, site_action=None)
    except BrowserDispatchError:
        return {"available": latest is not None, "action": None, "destination": None, "expires_at_ms": None}
    if packet.inputs.get("contract") != _SCREENING_CONTRACT:
        return {"available": False, "action": None, "destination": None, "expires_at_ms": None}
    grant = _current_site_permission(session, plan_id, packet.fingerprint)
    return {"available": True, "destination": packet.target,
            "action": grant.payload_json["action"] if grant else None,
            "expires_at_ms": grant.payload_json["expires_at_ms"] if grant else None}


def change_site_permission(session: Session, plan_id: str, action: SiteAction, minutes: int) -> dict:
    try:
        lock_submission_workspace(session)
    except SubmissionLedgerError as error:
        raise BrowserDispatchError(error.code) from None
    if action == "REVOKE":
        if _latest_site_permission(session, plan_id) is not None:
            record_audit_event(session, _CANDIDATE_PERMISSION_EVENT, "SUBMISSION_PLAN", plan_id, {"action": "REVOKE"})
        session.commit()
        return site_permission_status(session, plan_id)
    packet = _prepare(session, plan_id, site_action=None)
    if packet.inputs.get("contract") != _SCREENING_CONTRACT or packet.permission_deadline_ms is None:
        raise BrowserDispatchError("BROWSER_SITE_PERMISSION_UNAVAILABLE", 403)
    expires_at_ms = min(packet.permission_deadline_ms, int((time.time() + minutes * 60) * 1000))
    event = record_audit_event(session, _CANDIDATE_PERMISSION_EVENT, "SUBMISSION_PLAN", plan_id, {
        "action": action, "scope": packet.fingerprint, "expires_at_ms": expires_at_ms,
    })
    if event is None:
        raise BrowserDispatchError("BROWSER_SITE_PERMISSION_UNAVAILABLE", 503)
    session.flush()
    plan = session.get(SubmissionPlanModel, plan_id)
    posting = session.get(JobPosting, packet.posting_id)
    assert plan is not None and posting is not None
    schedule_candidate_inspection(session, plan, posting)
    session.commit()
    return {"available": True, "destination": packet.target, "action": action, "expires_at_ms": expires_at_ms}


def _drain_test_stderr(stream: BinaryIO, captured: bytearray) -> None:
    # Keep a small prefix in memory and drain the rest so the child cannot
    # block on a full pipe. The prefix is never returned or logged.
    try:
        while block := os.read(stream.fileno(), 4096):
            captured.extend(block[:_TRACE_BYTES - len(captured)])
    except (OSError, ValueError):
        pass


def _append_executor_trace(diagnostics: list[str], captured: bytearray) -> None:
    events = 0
    for line in captured.splitlines():
        match = _TRACE_EVENT.fullmatch(line)
        if match:
            stage, category, elapsed = (value.decode("ascii") for value in match.groups())
            diagnostics.append(f"stage={stage} category={category} elapsed_ms={elapsed}")
            events += 1
            if events == 8:
                break
    # Node's static module loader can exit before the executor emits a marker.
    if events == 0 and (_MODULE_FAILURE.search(captured) or
                        (b"\nSyntaxError:" in captured and b"node:internal/modules/esm/" in captured)):
        diagnostics.append("stage=node_module category=module_load_failed")


@contextmanager
def _executor_scratch() -> Iterator[str]:
    directory = TemporaryDirectory(prefix="hire-steward-browser-")
    try:
        yield directory.name
    finally:
        try:
            directory.cleanup()
        except OSError as exc:
            logging.getLogger(__name__).warning(
                "Browser cleanup failed: exception=%s errno=%s winerror=%s path_category=executor_scratch",
                type(exc).__name__, exc.errno, getattr(exc, "winerror", None),
            )


def _run(
    packet: BrowserPacket,
    form_sha256: str | None = None,
    authorize: Callable[[], int] | None = None,
    *,
    diagnostics: list[str] | None = None,
) -> dict:
    if not _BROWSER_SLOT.acquire(blocking=False):
        return {"status": "ACTION_NEEDED", "reason": "BROWSER_EXECUTOR_BUSY"}
    inputs = {**packet.inputs, "form_sha256": form_sha256}
    may_have_posted = False
    started = time.monotonic() if diagnostics is not None else 0.0
    captured = bytearray() if diagnostics is not None else None
    phase = "scratch"
    category = "protocol_unavailable"
    process: subprocess.Popen[bytes] | None = None
    try:
        with _executor_scratch() as scratch, ExitStack() as resources:
            env = {name: value for name, value in os.environ.items() if name.upper() in _EXECUTOR_ENV}
            env.update(TMPDIR=scratch, TEMP=scratch, TMP=scratch)
            if captured is not None:
                env["HIRE_STEWARD_TEST_BROWSER_TRACE"] = "1"
            phase = "spawn"
            process = resources.enter_context(subprocess.Popen(
                ["node", str(_EXECUTOR)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE if captured is not None else subprocess.DEVNULL, env=env,
            ))
            phase = "process_setup"
            resources.enter_context(fence_browser_process(process.pid))
            assert process.stdin is not None and process.stdout is not None
            stdout = process.stdout
            messages: Queue[bytes | str] = Queue()

            def read_executor() -> None:
                try:
                    while line := stdout.readline(65_537):
                        if len(line) > 65_536:
                            messages.put("malformed_protocol_response")
                            return
                        messages.put(line)
                except (OSError, ValueError):
                    messages.put("process_io_failed")
                    return
                messages.put("no_protocol_response")

            deadline = time.monotonic() + 32

            def read_response():
                nonlocal category
                line = messages.get(timeout=max(0, deadline - time.monotonic()))
                if isinstance(line, str):
                    category = line
                    return None
                category = "malformed_protocol_response"
                return json.loads(line)

            reader = Thread(target=read_executor, daemon=True)
            readers = [reader]
            if captured is not None:
                assert process.stderr is not None
                readers.append(Thread(target=_drain_test_stderr, args=(process.stderr, captured), daemon=True))
            for thread in readers:
                thread.start()
            try:
                phase = "write_input"
                process.stdin.write(json.dumps(inputs).encode() + b"\n")
                process.stdin.flush()
                phase = "read_preview" if form_sha256 is None else "read_ready"
                data = read_response()
                if isinstance(data, dict) and data.get("status") == "READY_TO_POST" and authorize:
                    try:
                        until = authorize()
                    except BrowserDispatchError as exc:
                        category = "authorization_denied"
                        return {"status": "ACTION_NEEDED", "reason": exc.code}
                    may_have_posted = True
                    phase = "write_permit"
                    process.stdin.write(f"{until}\n".encode())
                    process.stdin.flush()
                    phase = "read_receipt"
                    data = read_response()
                if isinstance(data, dict) and data.get("status") in {"PREVIEW", "ACTION_NEEDED", "CONFIRMED", "CONFIRMATION_UNKNOWN"}:
                    if data["status"] != "CONFIRMED" or may_have_posted:
                        category = "response_received"
                        return data
            finally:
                try:
                    process.stdin.close()
                except OSError:
                    pass
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                join_until = time.monotonic() + 1
                for thread in readers:
                    thread.join(timeout=max(0, join_until - time.monotonic()))
    except Empty:
        category = "protocol_timeout"
    except (OSError, subprocess.SubprocessError):
        category = "node_spawn_failed" if phase == "spawn" else "process_io_failed"
    except ValueError:
        if phase.startswith("read_"):
            category = "malformed_protocol_response"
        else:
            category = "process_io_failed"
    finally:
        _BROWSER_SLOT.release()
        if diagnostics is not None and captured is not None:
            _append_executor_trace(diagnostics, captured)
            exit_code = process.returncode if process is not None else None
            if category == "no_protocol_response" and exit_code not in (None, 0):
                category = "process_exit_before_response"
            elapsed = round((time.monotonic() - started) * 1000)
            diagnostics.append(f"stage={phase} category={category} elapsed_ms={elapsed} exit_code={exit_code}")
    return {"status": "CONFIRMATION_UNKNOWN" if may_have_posted else "ACTION_NEEDED", "reason": "BROWSER_EXECUTOR_UNAVAILABLE"}


def find_dispatch(session: Session, plan_id: str) -> BrowserDispatch | None:
    return session.scalar(select(BrowserDispatch).join(
        SubmissionPlanModel, SubmissionPlanModel.job_posting_id == BrowserDispatch.posting_id,
    ).where(SubmissionPlanModel.id == plan_id))


def can_reinspect(record: BrowserDispatch, plan_id: str) -> bool:
    return record.plan_id == plan_id and record.status == "REJECTED" and record.error_code in _REVIEW_AGAIN_REASONS


def _delivery_ref(dispatch_id: str, approval_sha256: str) -> str:
    return f"browser:{dispatch_id}:{approval_sha256}"


def stop_unstarted_browser_task(session: Session, task: BackgroundTask, now: datetime) -> None:
    if task.task_type != TASK_TYPE:
        return
    record = session.scalar(select(BrowserDispatch).where(BrowserDispatch.task_id == task.id).with_for_update())
    if record is not None and record.status == "QUEUED":
        close_unstarted_browser_claim(session, _delivery_ref(record.id, record.approval_sha256), record.id)
        record.status = "REJECTED"
        record.completed_at = now
        record.error_code = "BROWSER_WORKER_INTERRUPTED_BEFORE_POST"
        record_audit_event(session, "BROWSER_APPLICATION_OUTCOME", "BROWSER_DISPATCH", record.id,
                           {"status": record.status, "reason": record.error_code})


def _token(fingerprint: str, form: str, expiry: str) -> str:
    digest = hmac.digest(_REVIEW_KEY, f"{fingerprint}:{form}:{expiry}".encode(), "sha256").hex()
    return f"{expiry}.{form}.{digest}"


def review(session: Session, plan_id: str) -> dict:
    existing = find_dispatch(session, plan_id)
    if existing is not None and not can_reinspect(existing, plan_id):
        raise BrowserDispatchError("BROWSER_POSTING_ALREADY_CLAIMED")
    packet = _prepare(session, plan_id)
    binding = packet.fingerprint if existing is None else f"{packet.fingerprint}:{existing.approval_sha256}"
    session.rollback()
    result = _run(packet)
    form = result.get("form_sha256")
    ready = result.get("status") == "PREVIEW" and isinstance(form, str) and _DIGEST.fullmatch(form)
    reason = result.get("reason")
    if not isinstance(reason, str) or reason not in _REVIEW_AGAIN_REASONS:
        reason = "BROWSER_FORM_REVIEW_REQUIRED"
    try:
        lock_submission_workspace(session)
        if _prepare(session, plan_id).fingerprint != packet.fingerprint:
            raise BrowserDispatchError("BROWSER_REVIEW_INVALID_OR_EXPIRED")
        current = find_dispatch(session, plan_id)
        current_binding = packet.fingerprint if current is None else f"{packet.fingerprint}:{current.approval_sha256}"
        if current_binding != binding or (current is not None and not can_reinspect(current, plan_id)):
            raise BrowserDispatchError("BROWSER_POSTING_ALREADY_CLAIMED")
        record_form_intervention(session, plan_id, "MANAGED_BROWSER", None if ready else reason,
                                 packet_fingerprint=packet.fingerprint, form_sha256=form, question=result.get("question"))
        session.commit()
    except SubmissionLedgerError as error:
        session.rollback()
        raise BrowserDispatchError(error.code) from None
    if not ready:
        response = {"status": "ACTION_NEEDED", "reason": reason}
        question = result.get("question")
        if reason == "BROWSER_SCREENING_ANSWER_REQUIRED" and isinstance(question, str) and 0 < len(question) <= 250 and question.isprintable():
            response["question"] = question
        if reason in _ASSISTANCE_REASONS and result.get("action_url") == f"{packet.target}?step=assistance":
            response["action_url"] = result["action_url"]
        return response
    return {**result, "destination": packet.target, "employer": packet.inputs["employer"], "posting_id": packet.inputs["posting"],
            "name": packet.inputs["name"], "email": packet.inputs["email"],
            "resume_sha256": sha256(b64decode(packet.inputs["resume"])).hexdigest(),
            "cover_letter_sha256": sha256(b64decode(packet.inputs["cover_letter"])).hexdigest(),
            "review_token": _token(binding, form, str(int(time.time()) + _REVIEW_TTL))}


def _chrome_approved_answers(answers: object, *, include: bool) -> list[dict[str, str]]:
    """Select only exact-packet, consented, non-sensitive answers for an explicit form review."""
    if not include or not isinstance(answers, list):
        return []
    selected: list[dict[str, str]] = []
    for item in answers:
        if not isinstance(item, dict) or item.get("reuse_consent") is not True:
            continue
        question, answer = item.get("question"), item.get("answer")
        category = item.get("category")
        if (not isinstance(question, str) or not question.strip() or len(question) > 500
                or not isinstance(answer, str) or not answer.strip() or len(answer) > 4000
                or not isinstance(category, str) or category.casefold() not in _CHROME_ANSWER_CATEGORIES
                or _CHROME_SENSITIVE_QUESTION.search(question) or not may_save_local_answer(question)):
            continue
        selected.append({"question": question, "answer": answer, "category": category.casefold()})
        if len(selected) >= 20 or sum(len(row["question"]) + len(row["answer"]) for row in selected) > 12_000:
            selected.pop()
            break
    return selected


def review_chrome_assistance(
    session: Session, plan_id: str, *, confirm_disclosure: bool, include_approved_answers: bool = False,
) -> dict[str, object]:
    """Release reviewed contact and optionally consented answers to a one-use extension preview."""
    if confirm_disclosure is not True:
        raise BrowserDispatchError("CHROME_CONTACT_DISCLOSURE_REQUIRED", 422)
    if type(include_approved_answers) is not bool:
        raise BrowserDispatchError("CHROME_ANSWER_DISCLOSURE_INVALID", 422)
    try:
        lock_submission_workspace(session)
    except SubmissionLedgerError as error:
        raise BrowserDispatchError(error.code) from None
    packet = _prepare(session, plan_id, channel="CHROME_ASSISTED")
    approved_answers = _chrome_approved_answers(
        session.get(SubmissionPlanModel, plan_id).answers_json, include=include_approved_answers,
    )
    application = session.get(TrackedApplication, packet.application_id)
    assert application is not None
    delivery = delivery_history(session, application)
    if delivery.related_hold or any(row.channel != "SIMULATION" and row.state != "PROVEN_NOT_SENT" for row in delivery.attempts):
        raise BrowserDispatchError("SUBMISSION_ALREADY_RESERVED")
    assert packet.permission_deadline_ms is not None
    record_audit_event(session, "CHROME_CONTACT_REVIEWED", "SUBMISSION_PLAN", plan_id, {
        "posting_id": packet.posting_id,
        "released_fields": ["name", "email", *( ["approved_answers"] if approved_answers else [])],
        "approved_answer_count": len(approved_answers),
        "destination": packet.target, "expires_at_ms": packet.permission_deadline_ms,
    })
    session.commit()
    return {
        "status": "CHROME_PREVIEW", "destination": packet.target,
        "employer": packet.inputs["employer"], "posting_id": packet.inputs["posting"],
        "name": packet.inputs["name"], "email": packet.inputs["email"],
        "packet_fingerprint": packet.fingerprint,
        "expires_at_ms": min(packet.permission_deadline_ms, int(time.time() * 1000) + 120_000),
        "resume_sha256": sha256(b64decode(packet.inputs["resume"])).hexdigest(),
        "cover_letter_sha256": sha256(b64decode(packet.inputs["cover_letter"])).hexdigest(),
        "approved_answers": approved_answers,
    }


def save_chrome_form_progress(session: Session, plan_id: str, fingerprint: str, action: ChromeFormAction, *,
                              form_sha256: str | None = None, question: str | None = None) -> None:
    """Record a candidate handoff update. A report grants no delivery authority."""
    try:
        lock_submission_workspace(session)
    except SubmissionLedgerError as error:
        raise BrowserDispatchError(error.code) from None
    packet = _prepare(session, plan_id, channel="CHROME_ASSISTED")
    if not hmac.compare_digest(packet.fingerprint, fingerprint):
        raise BrowserDispatchError("CHROME_PREVIEW_CHANGED")
    application = session.get(TrackedApplication, packet.application_id)
    assert application is not None
    delivery = delivery_history(session, application)
    if delivery.related_hold or any(row.channel != "SIMULATION" and row.state != "PROVEN_NOT_SENT" for row in delivery.attempts):
        raise BrowserDispatchError("SUBMISSION_ALREADY_RESERVED")
    record_form_intervention(session, plan_id, "CHROME_ASSISTED", action,
                             packet_fingerprint=packet.fingerprint, form_sha256=form_sha256, question=question)
    session.commit()


def save_question_answer(session: Session, plan_id: str, channel: FormChannel, form_sha256: str,
                         revision: int, answer: str) -> BrowserQuestionReview:
    try:
        lock_submission_workspace(session)
    except SubmissionLedgerError as error:
        raise BrowserDispatchError(error.code) from None
    packet = _prepare(session, plan_id, channel=channel)
    review = current_question(session, plan_id, channel)
    if (review is None or review.packet_fingerprint != packet.fingerprint
            or review.form_sha256 != form_sha256 or review.revision != revision):
        raise BrowserDispatchError("BROWSER_QUESTION_REVIEW_CHANGED")
    if not may_save_local_answer(review.question) or any(not char.isprintable() and char != "\n" for char in answer):
        raise BrowserDispatchError("BROWSER_QUESTION_REQUIRES_MANUAL_HANDOFF", 422)
    review.answer = answer.strip() or None
    review.revision += 1
    session.commit()
    return review


def schedule_candidate_inspection(session: Session, plan: SubmissionPlanModel, posting: JobPosting) -> bool:
    if (not os.getenv("HIRE_STEWARD_APPLICATION_FORM_PERMISSIONS")
            or (plan.review_evidence or {}).get("prepared_by_campaign") is not True):
        return False
    observation = get_recent_public_observation(session, posting)
    permission = permitted_form("MANAGED_BROWSER", posting, observation[0], observation[1]) if observation else None
    if permission is None or (plan.answers_json and permission.contract != _SCREENING_CONTRACT):
        return False
    if permission.contract == _SCREENING_CONTRACT:
        try:
            _prepare(session, plan.id)
        except BrowserDispatchError:
            return False
    enqueue_task(session, INSPECT_TASK_TYPE, {"plan_id": plan.id, "packet_sha256": plan.packet_sha256},
                 idempotency_key=f"{INSPECT_TASK_PREFIX}{plan.id}", priority=105, max_attempts=1, revive_existing=False)
    return True


def run_candidate_inspection(payload: dict, session: Session) -> dict[str, str]:
    plan_id = payload.get("plan_id")
    plan = session.get(SubmissionPlanModel, plan_id) if isinstance(plan_id, str) else None
    if (plan is None or plan.packet_sha256 != payload.get("packet_sha256")
            or (plan.review_evidence or {}).get("prepared_by_campaign") is not True):
        return {"status": "ACTION_NEEDED", "reason": "CAMPAIGN_DRAFT_STALE"}
    try:
        packet = _prepare(session, plan.id)
    except BrowserDispatchError as error:
        session.rollback()
        return {"status": "ACTION_NEEDED", "reason": error.code}
    if packet.inputs.get("contract") not in {"hosted-static-v1", _SCREENING_CONTRACT}:
        return {"status": "ACTION_NEEDED", "reason": "BROWSER_POSTING_NOT_AUTHORIZED"}
    session.rollback()
    # Never supply a send digest or a write permit to the executor for an inspection.
    result = _run(packet)
    form = result.get("form_sha256")
    ready = result.get("status") == "PREVIEW" and isinstance(form, str) and _DIGEST.fullmatch(form)
    reason = result.get("reason")
    if not isinstance(reason, str) or reason not in _REVIEW_AGAIN_REASONS:
        reason = "BROWSER_FORM_REVIEW_REQUIRED"
    try:
        lock_submission_workspace(session)
        if _prepare(session, plan_id).fingerprint != packet.fingerprint:
            raise BrowserDispatchError("BROWSER_REVIEW_INVALID_OR_EXPIRED")
        record_form_intervention(session, plan_id, "MANAGED_BROWSER", None if ready else reason,
                                 packet_fingerprint=packet.fingerprint, form_sha256=form, question=result.get("question"))
        session.commit()
    except (BrowserDispatchError, SubmissionLedgerError) as error:
        session.rollback()
        return {"status": "ACTION_NEEDED", "reason": error.code}
    return ({"status": "PREVIEW_READY", "reason": "CANDIDATE_FORM_REVIEW_REQUIRED"} if ready
            else {"status": "ACTION_NEEDED", "reason": reason})


def _lock_dispatch_policy(session: Session) -> None:
    if session.get_bind().dialect.name == "sqlite":
        session.execute(update(CompensationPreference).where(CompensationPreference.id == 1).values(version=CompensationPreference.version))
    get_minimum_compensation(session, lock=True)


def send(session: Session, plan_id: str, token: str, *, background: bool = False) -> BrowserDispatch:
    if not re.fullmatch(r"[0-9]{1,12}\.[a-f0-9]{64}\.[a-f0-9]{64}", token):
        raise BrowserDispatchError("BROWSER_REVIEW_INVALID_OR_EXPIRED")
    approval_hash = sha256(token.encode()).hexdigest()
    try:
        lock_submission_workspace(session)
    except SubmissionLedgerError as exc:
        raise BrowserDispatchError(exc.code) from None
    _lock_dispatch_policy(session)
    existing = find_dispatch(session, plan_id)
    if existing is not None:
        if existing.plan_id == plan_id and hmac.compare_digest(existing.approval_sha256, approval_hash):
            return existing
        if not can_reinspect(existing, plan_id):
            raise BrowserDispatchError("BROWSER_POSTING_ALREADY_CLAIMED")
    packet = _prepare(session, plan_id, site_action="SUBMIT")
    if packet.permission_deadline_ms is not None and not background:
        raise BrowserDispatchError("BROWSER_HOSTED_WORKER_REQUIRED", 403)
    expiry, form, _ = token.split(".")
    binding = packet.fingerprint if existing is None else f"{packet.fingerprint}:{existing.approval_sha256}"
    if int(expiry) <= time.time() or not hmac.compare_digest(_token(binding, form, expiry), token):
        raise BrowserDispatchError("BROWSER_REVIEW_INVALID_OR_EXPIRED")
    record = existing if existing is not None else BrowserDispatch(id=uuid4().hex, posting_id=packet.posting_id, plan_id=plan_id)
    attachment_hash = sha256((sha256(b64decode(packet.inputs["resume"])).hexdigest()
                              + sha256(b64decode(packet.inputs["cover_letter"])).hexdigest()).encode()).hexdigest()
    try:
        reserve_delivery(session, plan_id, channel="BROWSER", source_ref=_delivery_ref(record.id, approval_hash),
                         reviewed_sha256=approval_hash, destination=packet.target, attachment_sha256=attachment_hash,
                         expires_at=datetime.fromtimestamp(int(expiry), timezone.utc))
    except SubmissionLedgerError as exc:
        raise BrowserDispatchError(exc.code) from None
    task_id = None
    if background:
        task, _ = enqueue_task(session, TASK_TYPE, {"dispatch_id": record.id}, idempotency_key=f"browser:{record.id}:{approval_hash}",
                               max_attempts=1, revive_existing=False)
        task_id = task.id
    record.destination = packet.target
    record.approval_sha256 = approval_hash
    record.form_sha256 = form
    record.packet_fingerprint = packet.fingerprint
    record.approval_expires_at = datetime.fromtimestamp(int(expiry), timezone.utc)
    record.task_id = task_id
    record.status = "QUEUED" if background else "CLAIMED"
    record.completed_at = None
    record.error_code = None
    session.add(record)
    event = "BROWSER_APPLICATION_QUEUED" if background else "BROWSER_APPLICATION_CLAIMED"
    record_audit_event(session, event, "BROWSER_DISPATCH", record.id, {"plan_id": plan_id, "task_id": task_id})
    session.commit()
    return record if background else _execute_claim(session, record.id)


def run_browser_task(payload: dict, session: Session) -> dict:
    dispatch_id = payload.get("dispatch_id")
    lease = session.info.get("background_task_lease")
    if not isinstance(dispatch_id, str) or not lease:
        return {"status": "REJECTED", "reason": "BROWSER_WORKER_LEASE_REQUIRED"}
    _lock_dispatch_policy(session)
    task = session.get(BackgroundTask, lease[0], with_for_update=True, populate_existing=True)
    record = session.get(BrowserDispatch, dispatch_id, with_for_update=True, populate_existing=True)
    if task is None or record is None or record.task_id != task.id or not _lease_is_current(task, lease[1], _get_db_wall_clock(session)):
        return {"status": "REJECTED", "reason": "BROWSER_WORKER_LEASE_REQUIRED"}
    if record.status != "QUEUED":
        return {"status": "CONFIRMATION_UNKNOWN" if record.status == "CLAIMED" else record.status}
    session.rollback()
    return {"status": _execute_claim(session, dispatch_id, lease=lease).status}


def _execute_claim(session: Session, claim_id: str, *, lease: tuple[str, str] | None = None) -> BrowserDispatch:
    record = session.get(BrowserDispatch, claim_id)
    assert record is not None
    if record.status not in {"QUEUED", "CLAIMED"} or (lease and record.task_id != lease[0]):
        return record
    plan_id, form_sha256, approval_sha256 = record.plan_id, record.form_sha256, record.approval_sha256
    reference = _delivery_ref(claim_id, approval_sha256)

    def revalidate(locked: BrowserDispatch) -> BrowserPacket:
        packet = _prepare(session, plan_id, claim_id=claim_id, site_action="SUBMIT")
        if locked.packet_fingerprint != packet.fingerprint:
            raise BrowserDispatchError("BROWSER_REVIEW_INVALID_OR_EXPIRED")
        return packet

    def gate(expected_status: str) -> BrowserDispatch:
        _lock_dispatch_policy(session)
        if lease:
            task = session.get(BackgroundTask, lease[0], with_for_update=True, populate_existing=True)
            if task is None or not _lease_is_current(task, lease[1], _get_db_wall_clock(session) + timedelta(seconds=_POST_BUDGET)):
                raise BrowserDispatchError("BROWSER_WORKER_LEASE_EXPIRED")
        locked = session.get(BrowserDispatch, claim_id, with_for_update=True, populate_existing=True)
        if locked is None or locked.status != expected_status or locked.approval_sha256 != approval_sha256:
            raise BrowserDispatchError("BROWSER_DISPATCH_CANCELLED")
        return locked

    current: BrowserPacket | None = None
    owns_intent = lease is None

    def permit() -> int:
        nonlocal current, owns_intent
        try:
            lock_submission_workspace(session)
        except SubmissionLedgerError as exc:
            raise BrowserDispatchError(exc.code) from None
        locked = gate("QUEUED" if lease else "CLAIMED")
        if locked.status == "QUEUED":
            revalidate(locked)
            locked.status = "CLAIMED"
            record_audit_event(session, "BROWSER_APPLICATION_CLAIMED", "BROWSER_DISPATCH", claim_id, {"plan_id": plan_id})
            session.commit()
            owns_intent = True
            # Recover the policy and lease locks after the durable intent commit.
            lock_submission_workspace(session)
            locked = gate("CLAIMED")
        current = revalidate(locked)
        session.get(TrackedApplication, current.application_id, with_for_update=True, populate_existing=True)
        expires = locked.approval_expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        remaining = expires.timestamp() - time.time()
        if remaining < _POST_BUDGET:
            raise BrowserDispatchError("BROWSER_REVIEW_INVALID_OR_EXPIRED")
        try:
            deadline = issue_permit(session, reference, reviewed_sha256=approval_sha256, seconds=_POST_BUDGET)
        except SubmissionLedgerError as exc:
            raise BrowserDispatchError(exc.code) from None
        locked = gate("CLAIMED")
        current = revalidate(locked)
        return int(deadline.timestamp() * 1000)

    try:
        prepared = revalidate(record)
        expires = record.approval_expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires.timestamp() - time.time() < _POST_BUDGET:
            raise BrowserDispatchError("BROWSER_REVIEW_INVALID_OR_EXPIRED")
    except BrowserDispatchError as exc:
        result = {"status": "ACTION_NEEDED", "reason": exc.code}
        session.rollback()
    else:
        session.rollback()
        result = _run(prepared, form_sha256, permit)
        if result.get("status") == "ACTION_NEEDED":
            session.rollback()

    stale_worker = False
    if lease and not owns_intent:
        task = session.get(BackgroundTask, lease[0], with_for_update=True, populate_existing=True)
        stale_worker = task is None or task.lease_token != lease[1]
    record = session.get(BrowserDispatch, claim_id, with_for_update=True, populate_existing=True)
    assert record is not None
    if (stale_worker or record.approval_sha256 != approval_sha256
            or record.status not in ({"CLAIMED", "QUEUED"} if owns_intent else {"QUEUED"})):
        return record
    receipt, receipt_sha = result.get("receipt"), result.get("receipt_sha256")
    confirmed = (current is not None and result.get("status") == "CONFIRMED" and isinstance(receipt, str)
                 and re.fullmatch(r"[A-Za-z0-9_-]{8,128}", receipt) and isinstance(receipt_sha, str) and _DIGEST.fullmatch(receipt_sha)
                 and session.scalar(select(BrowserDispatch.id).where(
                     BrowserDispatch.destination == record.destination, BrowserDispatch.provider_application_id == receipt,
                 )) is None)
    record.status = "CONFIRMED" if confirmed else "REJECTED" if result.get("status") == "ACTION_NEEDED" else "CONFIRMATION_UNKNOWN"
    if result.get("reason") == "SUBMISSION_PERMIT_UNAVAILABLE" and record.status == "REJECTED":
        close_unstarted_browser_claim(session, reference, record.id)
    else:
        settled = settle_delivery(session, reference, {
            "CONFIRMED": "CONFIRMED", "REJECTED": "PROVEN_NOT_SENT", "CONFIRMATION_UNKNOWN": "CONFIRMATION_UNKNOWN",
        }[record.status], scope=f"BROWSER:{record.destination}", external=receipt if confirmed else None,
            proof=receipt_sha if confirmed else None)
        if confirmed and settled != "CONFIRMED":
            confirmed = False
            record.status = "CONFIRMATION_UNKNOWN"
    record.completed_at = datetime.now(timezone.utc)
    record.error_code = None if confirmed else result.get("reason", "BROWSER_RECEIPT_UNVERIFIED")
    if record.status == "REJECTED" and record.error_code in _REVIEW_AGAIN_REASONS:
        record_form_intervention(session, plan_id, "MANAGED_BROWSER", record.error_code)
    record_audit_event(session, "BROWSER_APPLICATION_OUTCOME", "BROWSER_DISPATCH", claim_id, {"status": record.status})
    if confirmed:
        assert current is not None
        record.provider_application_id, record.receipt_sha256 = receipt, receipt_sha
        confirm_application_submission(session, current.application_id, SubmissionConfirmRequest(
            expected_version=current.application_version, resume_markdown=current.resume, cover_letter_markdown=current.cover_letter,
        ), provider_confirmed=True)
    else:
        session.commit()
    return record
