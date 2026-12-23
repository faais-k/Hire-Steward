"""Persist identity evidence without merging observations, applications, or receipts."""

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
import re
import unicodedata
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID, uuid5

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.db.models import (
    CanonicalJob, EmployerSubscription, JobIdentityAlias, JobPosting, JobPostingSnapshot, WorkspaceIdentity,
)
from backend.app.domain.job_posting import ASHBY_HANDLE_PATTERN, EMPLOYER_HANDLE_PATTERN
from backend.app.domain.provider_capabilities import JobIdentityView


@dataclass(frozen=True, slots=True)
class PostingScope:
    provider: str
    region: str
    tenant: str
    native_id: str

    @property
    def key(self) -> str:
        return sha256(json.dumps([self.provider, self.region, self.tenant, self.native_id]).encode()).hexdigest()


_HOSTS = {
    "jobs.lever.co": ("lever", "global"),
    "jobs.eu.lever.co": ("lever", "eu"),
    "jobs.ashbyhq.com": ("ashby", "global"),
    "boards.greenhouse.io": ("greenhouse", "global"),
    "job-boards.greenhouse.io": ("greenhouse", "global"),
    "job-boards.eu.greenhouse.io": ("greenhouse", "eu"),
}
_TRACKING = frozenset({"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "gh_src"})
_ATS_PROVIDERS = frozenset(provider for provider, _ in _HOSTS.values())
_REPOST_SIMILARITY = 0.95
_REPOST_CANDIDATE_LIMIT = 200
_REPOST_RESULT_LIMIT = 5


def _normalized_words(value: str | None) -> tuple[str, ...]:
    return tuple(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value or "").casefold()))


_TITLE_EQUIVALENTS = {"developer": "engineer", "sr": "senior", "jr": "junior"}
_DESCRIPTION_EQUIVALENTS = {
    "develop": "build", "developing": "build", "implement": "build", "builds": "build",
    "maintaining": "maintain", "maintains": "maintain", "improving": "improve",
    "operate": "maintain", "operating": "maintain", "operates": "maintain",
}
_DESCRIPTION_GLUE = frozenset(
    "a an and are at be by for from in is of on or our that the this to using we with will you your".split()
)
_APPLICATION_COPY = re.compile(r"^(?:apply\b|read the careers? page\b|see this opportunity\b)", re.I)


def _repost_title(text: str | None) -> tuple[str, ...]:
    return tuple(sorted(_TITLE_EQUIVALENTS.get(word, word) for word in _normalized_words(text)))


def _repost_terms(text: str | None) -> set[str]:
    pieces = re.split(r"[.!?\n]+", (text or "")[:64_000])
    return {
        _DESCRIPTION_EQUIVALENTS.get(word, word)
        for piece in pieces if not _APPLICATION_COPY.match(piece.strip())
        for word in _normalized_words(piece) if word not in _DESCRIPTION_GLUE
    }


def _repost_similarity(reference: set[str], compared: set[str]) -> float:
    return len(reference & compared) / len(reference | compared) if reference or compared else 0.0


def _role_metadata_conflicts(reference: JobPostingSnapshot, candidate: JobPostingSnapshot) -> bool:
    for attribute in ("team", "department", "level", "commitment", "workplace_type"):
        left = _normalized_words(getattr(reference, attribute))
        right = _normalized_words(getattr(candidate, attribute))
        if left and right and left != right:
            return True
    return False


def possible_cross_source_reposts(
    session: Session, posting: JobPosting, snapshot: JobPostingSnapshot, subscription: EmployerSubscription,
) -> list[dict[str, str | float]]:
    """Return advisory links without changing any identities or delivery records."""
    if subscription.source_name not in _ATS_PROVIDERS or posting.lifecycle_status != "ACTIVE":
        return []
    company = _normalized_words(subscription.display_name or subscription.employer_handle)
    title = _repost_title(snapshot.title)
    location = _normalized_words(snapshot.location)
    reference = _repost_terms(snapshot.description_plain)
    if not company or not title or not location or len(reference) < 10:
        return []
    other_boards = {
        board.id: board.source_name for board in session.scalars(select(EmployerSubscription).where(
            EmployerSubscription.source_name.in_(_ATS_PROVIDERS - {subscription.source_name}),
        )) if _normalized_words(board.display_name or board.employer_handle) == company
    }
    if not other_boards:
        return []
    candidates = session.execute(
        select(JobPosting, JobPostingSnapshot).join(
            JobPostingSnapshot, (JobPostingSnapshot.posting_id == JobPosting.id)
            & (JobPostingSnapshot.source_raw_hash == JobPosting.current_raw_hash),
        ).where(
            JobPosting.subscription_id.in_(other_boards),
            JobPosting.lifecycle_status == "ACTIVE",
        ).order_by(JobPosting.last_observed_at.desc(), JobPosting.id).limit(_REPOST_CANDIDATE_LIMIT)
    )
    clues = []
    for candidate, detail in candidates:
        if (_repost_title(detail.title) != title or _normalized_words(detail.location) != location
                or _role_metadata_conflicts(snapshot, detail)):
            continue
        compared = _repost_terms(detail.description_plain)
        similarity = _repost_similarity(reference, compared)
        if similarity >= _REPOST_SIMILARITY:
            clues.append((similarity, candidate.id, other_boards[candidate.subscription_id]))
    return [
        {"posting_id": identifier, "source_name": source, "description_similarity": round(score, 3)}
        for score, identifier, source in sorted(clues, key=lambda clue: (-clue[0], clue[1]))[:_REPOST_RESULT_LIMIT]
    ]


def identity_from_reference(value: str | None) -> PostingScope | None:
    """Recognize only documented direct posting paths. A supplied link is a possible alias."""
    if not value or any(ord(character) < 32 for character in value):
        return None
    try:
        url = urlsplit(value)
        host = _HOSTS.get(url.hostname or "")
        if not host or url.scheme != "https" or url.port not in (None, 443) or url.username or url.password or url.fragment:
            return None
        query = parse_qsl(url.query, keep_blank_values=True, max_num_fields=12)
    except ValueError:
        return None
    if any(key not in _TRACKING for key, _ in query):
        return None
    provider, region = host
    if provider == "greenhouse":
        match = re.fullmatch(r"/([^/]+)/jobs/([0-9]{1,32})/?", url.path)
    else:
        ending = "application" if provider == "ashby" else "apply"
        match = re.fullmatch(rf"/([^/]+)/([a-z0-9-]+)(?:/{ending})?/?", url.path)
    if match is None:
        return None
    tenant, native_id = match.groups()
    pattern = ASHBY_HANDLE_PATTERN if provider == "ashby" else EMPLOYER_HANDLE_PATTERN
    if not pattern.fullmatch(tenant):
        return None
    if provider != "greenhouse":
        try:
            if str(UUID(native_id)) != native_id:
                return None
        except ValueError:
            return None
    return PostingScope(provider, region, tenant, native_id)


def _verified_identity(session: Session, workspace_id: str, scope: PostingScope, witness: str) -> str:
    identity_id = str(uuid5(UUID(workspace_id), scope.key))
    existing = session.get(CanonicalJob, identity_id)
    if existing is None:
        try:
            with session.begin_nested():
                session.add(CanonicalJob(
                    id=identity_id, workspace_id=workspace_id, provider=scope.provider, region=scope.region,
                    tenant_key=scope.tenant, native_posting_id=scope.native_id, identity_key=scope.key,
                    provenance_hash=witness,
                ))
                session.flush()
        except IntegrityError:
            # An observation in another transaction may have recorded the same scoped identity.
            existing = session.get(CanonicalJob, identity_id)
            if existing is None:
                raise
    if existing is not None and (
        existing.workspace_id, existing.provider, existing.region, existing.tenant_key,
        existing.native_posting_id, existing.identity_key,
    ) != (workspace_id, scope.provider, scope.region, scope.tenant, scope.native_id, scope.key):
        raise RuntimeError("Canonical posting scope conflicts with its stored identity")
    return identity_id


def observe_identity(
    session: Session, posting: JobPosting, subscription: EmployerSubscription,
    canonical_url: str | None, apply_url: str | None, now: datetime, *,
    authoritative_witness: str | None = None,
) -> None:
    workspace = session.get(WorkspaceIdentity, 1)
    if workspace is None:
        raise RuntimeError("Canonical workspace identity has not been migrated")
    alias = session.get(JobIdentityAlias, posting.id, with_for_update=True)
    references = {scope for url in (canonical_url, apply_url) if (scope := identity_from_reference(url))}
    authoritative = PostingScope(subscription.source_name, "global", subscription.employer_handle, posting.posting_id)
    previous = session.get(CanonicalJob, alias.canonical_job_id) if alias is not None and authoritative_witness else None
    conflict = (
        len(references) > 1 or bool(authoritative_witness and references and authoritative not in references)
        or bool(previous and previous.identity_key and previous.identity_key != authoritative.key)
    )
    key = None
    witness = authoritative_witness or posting.current_raw_hash
    if conflict:
        state = "REJECTED"
    elif authoritative_witness:
        state = "VERIFIED"
    elif references:
        state = "POSSIBLE"
        key = next(iter(references)).key
    else:
        state = "UNRESOLVED"

    if state == "VERIFIED":
        canonical_id = _verified_identity(session, workspace.id, authoritative, witness)
    elif alias is not None:
        canonical_id = alias.canonical_job_id
    else:
        canonical_id = posting.id
        session.add(CanonicalJob(id=canonical_id, workspace_id=workspace.id))
        session.flush()

    if alias is None:
        session.add(JobIdentityAlias(posting_id=posting.id, workspace_id=workspace.id, canonical_job_id=canonical_id,
                                     state=state, possible_key=key, witness_hash=witness, checked_at=now))
    else:
        if (alias.canonical_job_id, alias.state, alias.possible_key, alias.witness_hash) != (canonical_id, state, key, witness):
            alias.version += 1
        alias.canonical_job_id = canonical_id
        alias.state = state
        alias.possible_key = key
        alias.witness_hash = witness
        alias.checked_at = now


def identity_view(session: Session, posting_id: str) -> JobIdentityView:
    alias = session.get(JobIdentityAlias, posting_id)
    if alias is None:
        return JobIdentityView(canonical_job_id=None, state="UNRESOLVED", reason="NO_OBSERVATION")
    if alias.state == "VERIFIED":
        canonical = session.get(CanonicalJob, alias.canonical_job_id)
        if canonical is not None and canonical.workspace_id == alias.workspace_id:
            return JobIdentityView(
                canonical_job_id=canonical.id, state="VERIFIED", provider=canonical.provider, region=canonical.region,
                tenant=canonical.tenant_key, native_posting_id=canonical.native_posting_id, reason="AUTHORITATIVE_POSTING_ID",
            )
    if alias.state == "POSSIBLE" and alias.possible_key is not None:
        match = session.scalar(select(CanonicalJob).where(
            CanonicalJob.workspace_id == alias.workspace_id, CanonicalJob.identity_key == alias.possible_key,
        ))
        related = None if match is None else session.scalar(select(JobIdentityAlias.posting_id).join(JobPosting).where(
            JobIdentityAlias.workspace_id == alias.workspace_id, JobIdentityAlias.canonical_job_id == match.id,
            JobIdentityAlias.posting_id != posting_id, JobIdentityAlias.state == "VERIFIED", JobPosting.lifecycle_status == "ACTIVE",
        ).order_by(JobIdentityAlias.posting_id).limit(1))
        return JobIdentityView(canonical_job_id=alias.canonical_job_id, state="POSSIBLE",
                               verified_match_id=match.id if related and match else None, related_posting_id=related,
                               reason="REVIEW_ORIGINAL_POSTING")
    if alias.state == "REJECTED":
        return JobIdentityView(canonical_job_id=alias.canonical_job_id, state="REJECTED", reason="CONFLICTING_IDENTITY_EVIDENCE")
    return JobIdentityView(canonical_job_id=alias.canonical_job_id, state="UNRESOLVED", reason="NO_AUTHORITATIVE_IDENTITY")
