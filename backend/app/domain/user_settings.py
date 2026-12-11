"""Domain model and validation for user settings and search policies (Stage 3)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import re
from typing import Any, Sequence

VALID_WORKPLACE_ARRANGEMENTS = {"remote", "hybrid", "onsite"}
VALID_SPONSORSHIP_REQUIREMENTS = {"not_required", "required", "will_sponsor_only"}
VALID_AI_MODES = {"OFFLINE_MOCK", "OLLAMA", "ANTHROPIC", "OPENAI", "DISABLED"}

CANONICAL_TARGET_ROLES = (
    "AI Engineer",
    "AI Developer",
    "AI/backend",
    "Forward Deployed Engineer",
)

DEFAULT_EXCLUDED_ROLES = (
    "ML Engineer",
    "Data Scientist",
    "Data Analyst",
)

DEFAULT_EXCLUDED_PATTERNS = tuple(
    re.compile(rf"\b{re.escape(' '.join(re.sub(r'[^a-z0-9]+', ' ', r.lower()).split()))}\b")
    for r in DEFAULT_EXCLUDED_ROLES
)


def is_role_excluded(
    role: str,
    excluded_roles: Sequence[str] | list[str] | tuple[str, ...] | None = None,
) -> bool:
    """Evaluate whether a role title falls under excluded taxonomy categories.

    Normalizes punctuation, whitespace, and casing, and checks for word-boundary
    matches and token containment of any excluded category (e.g. 'Senior ML Engineer',
    'ML Engineer II', 'ml-engineer', 'Data Scientist Senior' all match 'ML Engineer'
    or 'Data Scientist').
    """
    if not role or not str(role).strip():
        return False
    clean_role = str(role).strip().lower()
    norm_role = " ".join(re.sub(r"[^a-z0-9]+", " ", clean_role).split())
    if not norm_role:
        return False
    role_tokens = set(norm_role.split())

    if excluded_roles is None:
        if any(pattern.search(norm_role) is not None for pattern in DEFAULT_EXCLUDED_PATTERNS):
            return True
        for ex in DEFAULT_EXCLUDED_ROLES:
            clean_ex = str(ex).strip().lower()
            norm_ex = " ".join(re.sub(r"[^a-z0-9]+", " ", clean_ex).split())
            ex_tokens = set(norm_ex.split())
            if ex_tokens and ex_tokens.issubset(role_tokens):
                return True
        return False

    for ex in excluded_roles:
        clean_ex = str(ex).strip().lower()
        norm_ex = " ".join(re.sub(r"[^a-z0-9]+", " ", clean_ex).split())
        if not norm_ex:
            continue
        if norm_ex == norm_role:
            return True
        if re.search(rf"\b{re.escape(norm_ex)}\b", norm_role):
            return True
        ex_tokens = set(norm_ex.split())
        if ex_tokens and ex_tokens.issubset(role_tokens):
            return True

    return False


def is_role_taxonomy_compliant(title: str, target_roles: list[str] | None = None) -> bool:
    """Evaluate whether a job title is compliant with target-role taxonomy.

    Normalizes punctuation, slashes, and whitespace (e.g. 'AI/backend' -> 'ai backend',
    'AI-Developer' -> 'ai developer') and performs case-insensitive token sequence,
    substring, and token-subset matching against target roles.
    """
    if not title:
        return False
    roles = target_roles if target_roles is not None else list(CANONICAL_TARGET_ROLES)
    if not roles:
        return False

    clean_title = title.strip().lower()
    norm_title = " ".join(re.sub(r"[^a-z0-9]+", " ", clean_title).split())
    title_tokens = set(norm_title.split())

    for role in roles:
        clean_role = role.strip().lower()
        if not clean_role:
            continue
        if clean_role == clean_title:
            return True
        norm_role = " ".join(re.sub(r"[^a-z0-9]+", " ", clean_role).split())
        if norm_role == norm_title:
            return True
        if norm_role and norm_role in norm_title:
            return True
        if clean_role in clean_title:
            return True
        role_tokens = set(norm_role.split())
        if role_tokens and role_tokens.issubset(title_tokens):
            return True

    return False


@dataclass
class UserSettings:
    target_roles: list[str] = field(default_factory=lambda: [
        "AI Engineer",
        "AI Developer",
        "AI/backend",
        "Forward Deployed Engineer",
    ])
    target_locations: list[str] = field(default_factory=lambda: [
        "Remote",
        "Bengaluru",
        "India",
    ])
    workplace_arrangements: list[str] = field(default_factory=lambda: ["remote", "hybrid"])
    sponsorship_requirement: str = "not_required"
    same_company_cooldown_days: int = 14
    daily_application_cap: int | None = None
    auto_tailor_resume: bool = True
    dry_run_simulation_mode: bool = True
    ai_provider_mode: str = "OFFLINE_MOCK"
    ai_budget_limit_usd: float = 5.0
    allow_broadened_roles: bool = False

    def validate(self) -> None:
        if self.same_company_cooldown_days < 0 or self.same_company_cooldown_days > 730:
            raise ValueError("same_company_cooldown_days must be between 0 and 730")
        if self.daily_application_cap is not None and not 1 <= self.daily_application_cap <= 100:
            raise ValueError("daily_application_cap must be between 1 and 100, or null for unlimited")
        if self.sponsorship_requirement not in VALID_SPONSORSHIP_REQUIREMENTS:
            raise ValueError(f"Invalid sponsorship_requirement. Must be one of: {sorted(VALID_SPONSORSHIP_REQUIREMENTS)}")
        if self.ai_provider_mode not in VALID_AI_MODES:
            raise ValueError(f"Invalid ai_provider_mode. Must be one of: {sorted(VALID_AI_MODES)}")
        if self.ai_budget_limit_usd < 0.0 or self.ai_budget_limit_usd > 1000.0:
            raise ValueError("ai_budget_limit_usd must be between 0.0 and 1000.0")

        for wa in self.workplace_arrangements:
            if wa not in VALID_WORKPLACE_ARRANGEMENTS:
                raise ValueError(
                    f"Invalid workplace_arrangement '{wa}'. Must be one of: {sorted(VALID_WORKPLACE_ARRANGEMENTS)}"
                )

        if not self.allow_broadened_roles:
            for role in self.target_roles:
                if is_role_excluded(role):
                    raise ValueError(
                        f"Excluded role '{role}' is not allowed in target_roles without allow_broadened_roles=True"
                    )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class UserSettingsError(Exception):
    """Raised when user settings cannot be reliably read or persisted."""

    def __init__(self, message: str, code: str = "SETTINGS_ERROR") -> None:
        super().__init__(message)
        self.message = message
        self.code = code

