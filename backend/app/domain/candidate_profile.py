"""Domain models, validation, and completeness scoring for Candidate Profile (Stage 2)."""

from __future__ import annotations

import re
from calendar import monthrange
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field


class ProfileSection(BaseModel):
    """Keep existing extension fields when users edit a structured section."""

    model_config = ConfigDict(extra="allow", strict=True, hide_input_in_errors=True)


class ContactInfo(ProfileSection):
    email: str = ""
    phone: str = ""
    location: str = ""
    linkedin: str = ""
    github: str = ""
    portfolio: str = ""
    languages: list[str] = Field(default_factory=list)


class EducationEntry(ProfileSection):
    institution: str
    degree: str
    field_of_study: str = ""
    start_date: str = ""
    end_date: str = ""
    start_year: str = ""
    end_year: str = ""
    gpa: str = ""
    highlights: list[str] = Field(default_factory=list)


class EmploymentEntry(ProfileSection):
    company: str
    role: str
    location: str = ""
    start_date: str = ""
    end_date: str = ""
    is_current: bool = False
    description: str = ""
    skills_used: list[str] = Field(default_factory=list)


class ProjectEntry(ProfileSection):
    title: str
    role: str = ""
    description: str = ""
    url: str = ""
    skills_used: list[str] = Field(default_factory=list)
    highlights: list[str] = Field(default_factory=list)


class SkillEntry(ProfileSection):
    name: str
    category: str = "General"  # e.g. "Programming Languages", "Frameworks", "Cloud"
    proficiency_level: str = "Intermediate"  # "Beginner", "Intermediate", "Advanced", "Expert"
    years_experience: float = Field(default=0.0, ge=0, allow_inf_nan=False)


class CertificationEntry(ProfileSection):
    name: str
    issuer: str
    issue_date: str = ""
    expiration_date: str = ""
    credential_id: str = ""
    credential_url: str = ""


class ProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(strict=True, hide_input_in_errors=True)

    name: str | None = Field(default=None, max_length=255)
    full_name: str | None = Field(default=None, max_length=255)
    headline: str | None = Field(default=None, max_length=500)
    summary: str | None = None
    contact_info: ContactInfo | None = None
    contact_email: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    linkedin_url: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = None
    languages: list[str] | None = None
    education: list[EducationEntry] | None = None
    educations: list[EducationEntry] | None = None
    employment: list[EmploymentEntry] | None = None
    experiences: list[EmploymentEntry] | None = None
    projects: list[ProjectEntry] | None = None
    skills: list[SkillEntry | str] | None = None
    certifications: list[CertificationEntry] | None = None


def normalized_profile_fields(payload: ProfileUpdateRequest, *, preserve_skill_strings: bool = False) -> dict[str, Any]:
    raw = payload.model_dump(exclude_unset=True)
    data: dict[str, Any] = {}

    name = raw.get("name") if raw.get("name") is not None else raw.get("full_name")
    if name is not None:
        data["name"] = name
    if raw.get("headline") is not None:
        data["headline"] = raw["headline"]
    if raw.get("summary") is not None:
        data["summary"] = raw["summary"]

    contact = dict(raw.get("contact_info") or {})
    if raw.get("contact_email") is not None:
        contact["email"] = raw["contact_email"]
    elif raw.get("email") is not None:
        contact["email"] = raw["email"]
    if raw.get("phone") is not None:
        contact["phone"] = raw["phone"]
    if raw.get("location") is not None:
        contact["location"] = raw["location"]
    if raw.get("linkedin_url") is not None:
        contact["linkedin"] = raw["linkedin_url"]
    if raw.get("github_url") is not None:
        contact["github"] = raw["github_url"]
    if raw.get("portfolio_url") is not None:
        contact["portfolio"] = raw["portfolio_url"]
    if raw.get("languages") is not None:
        contact["languages"] = raw["languages"]

    if contact or raw.get("contact_info") is not None:
        data["contact_info"] = contact

    edu = raw.get("education") if raw.get("education") is not None else raw.get("educations")
    if edu is not None:
        data["education"] = edu

    emp = raw.get("employment") if raw.get("employment") is not None else raw.get("experiences")
    if emp is not None:
        data["employment"] = emp

    if raw.get("projects") is not None:
        data["projects"] = raw["projects"]

    if raw.get("certifications") is not None:
        data["certifications"] = raw["certifications"]

    skills_raw = raw.get("skills")
    if skills_raw is not None:
        data["skills"] = [
            {"name": skill.strip()} if isinstance(skill, str) and not preserve_skill_strings else skill
            for skill in skills_raw
        ]

    return data


class ProfileEditError(ValueError):
    """Redacted validation error for an interactive profile edit."""


_PROFILE_DATE = re.compile(r"([0-9]{4})(?:-([0-9]{2})(?:-([0-9]{2}))?)?")
_DATE_PAIRS = (
    ("employment", "start_date", "end_date"),
    ("education", "start_date", "end_date"),
    ("education", "start_year", "end_year"),
    ("certifications", "issue_date", "expiration_date"),
)


def _added_field_values(
    saved: list[Any], edited: list[dict[str, Any]], *fields: str,
) -> Iterator[tuple[str, ...]]:
    # Rows have no stable IDs. Compare counts so removal and reordering preserve legacy values.
    previous: Counter[tuple[str, ...]] = Counter()
    for row in saved:
        if isinstance(row, dict):
            values = tuple(row.get(field, "") for field in fields)
            if all(isinstance(value, str) for value in values):
                previous[values] += 1
    for row in edited:
        values = tuple(row.get(field, "") for field in fields)
        if previous[values]:
            previous[values] -= 1
        else:
            yield values


def _date_bounds(value: str, *, year_only: bool = False, present_allowed: bool = False) -> tuple[date, date] | None:
    value = value.strip()
    if not value or (present_allowed and value.casefold() == "present"):
        return None
    match = _PROFILE_DATE.fullmatch(value)
    if match is None or (year_only and match[2]):
        raise ValueError("Invalid profile date")
    year = int(match[1])
    if match[2] is None:
        return date(year, 1, 1), date(year, 12, 31)
    month = int(match[2])
    if match[3] is None:
        return date(year, month, 1), date(year, month, monthrange(year, month)[1])
    day = date(year, month, int(match[3]))
    return day, day


def _validate_profile_link(value: str) -> None:
    if not value.strip():
        return
    try:
        if len(value) > 2048 or any(char.isspace() or ord(char) < 32 or char == "\\" for char in value):
            raise ValueError
        link = urlsplit(value)
        if link.scheme not in {"http", "https"} or not link.hostname or link.username is not None:
            raise ValueError
        if link.port == 0:
            raise ValueError
    except ValueError:
        raise ProfileEditError("INVALID_PROFILE_LINK") from None


def validate_profile_edits(saved: dict[str, Any], edited: dict[str, Any]) -> None:
    """Validate newly entered dates and links while preserving unchanged legacy data."""
    for section, start_field, end_field in _DATE_PAIRS:
        old_rows = saved.get(section) or []
        new_rows = edited.get(section) or []
        year_only = start_field.endswith("_year")
        for field in (start_field, end_field):
            for (value,) in _added_field_values(old_rows, new_rows, field):
                try:
                    _date_bounds(value, year_only=year_only, present_allowed=section == "employment" and field == end_field)
                except ValueError:
                    raise ProfileEditError("INVALID_PROFILE_DATE") from None
        for start, end in _added_field_values(old_rows, new_rows, start_field, end_field):
            try:
                first = _date_bounds(start, year_only=year_only)
                last = _date_bounds(end, year_only=year_only, present_allowed=section == "employment")
            except ValueError:
                # An unchanged legacy date may have unknown precision.
                continue
            if first and last and first[0] > last[1]:
                raise ProfileEditError("PROFILE_DATE_RANGE_INVALID")

    contact = edited.get("contact_info") or {}
    old_contact = saved.get("contact_info") or {}
    for link in ("linkedin", "github", "portfolio"):
        if link in contact and contact[link] != old_contact.get(link):
            _validate_profile_link(contact[link])
    for section, field in (("projects", "url"), ("certifications", "credential_url")):
        for (value,) in _added_field_values(saved.get(section) or [], edited.get(section) or [], field):
            _validate_profile_link(value)


@dataclass
class CompletenessReport:
    score: float  # 0.0 to 1.0
    percentage: int  # 0 to 100
    missing_elements: list[str]
    strengths: list[str]


def _has_text(value: Any) -> bool:
    """Only recognized text contributes to the score of a legacy free-form section."""
    return isinstance(value, str) and bool(value.strip())


def calculate_profile_completeness(profile_dict: dict[str, Any]) -> CompletenessReport:
    """Score field presence and suggest missing fields without assessing factual verification."""
    score = 0.0
    missing: list[str] = []
    strengths: list[str] = []

    # 1. Full name (10%)
    name = (profile_dict.get("name") or profile_dict.get("full_name") or "").strip()
    if name:
        score += 0.10
        strengths.append("Full name provided")
    else:
        missing.append("Candidate full name is missing")

    # 2. Contact info (20%)
    contact = profile_dict.get("contact_info") or {}
    email = _has_text(contact.get("email") or profile_dict.get("contact_email") or profile_dict.get("email"))
    phone = _has_text(contact.get("phone") or profile_dict.get("phone"))
    location = _has_text(contact.get("location") or profile_dict.get("location"))
    if email and (phone or location):
        score += 0.20
        strengths.append("Contact information provided")
    elif email:
        score += 0.10
        missing.append("Add phone number or location to complete contact info")
    else:
        missing.append("Contact email is missing")

    # 3. Headline & Summary (10%)
    headline = (profile_dict.get("headline") or "").strip()
    summary = (profile_dict.get("summary") or "").strip()
    if headline and summary:
        score += 0.10
        strengths.append("Professional headline and summary present")
    elif headline or summary:
        score += 0.05
        missing.append("Add both a headline and summary")
    else:
        missing.append("Professional summary and headline are missing")

    # 4. Employment Experience (25%)
    employment = profile_dict.get("employment") or profile_dict.get("experiences") or []
    valid_jobs = {
        (
            j["company"].strip().casefold(),
            j["role"].strip().casefold(),
            j["start_date"].strip().casefold() if _has_text(j.get("start_date")) else "",
        ) for j in employment
        if isinstance(j, dict) and _has_text(j.get("company")) and _has_text(j.get("role"))
    }
    if len(valid_jobs) >= 2:
        score += 0.25
        strengths.append(f"{len(valid_jobs)} work experiences recorded")
    elif len(valid_jobs) == 1:
        score += 0.18
        strengths.append("1 work experience recorded")
        missing.append("A second distinct employment entry earns full employment points if applicable")
    else:
        missing.append("At least one employment history entry required")

    # 5. Education (15%)
    education = profile_dict.get("education") or profile_dict.get("educations") or []
    valid_edu = [
        e for e in education
        if isinstance(e, dict) and _has_text(e.get("institution")) and _has_text(e.get("degree"))
    ]
    if valid_edu:
        score += 0.15
        strengths.append("Educational background provided")
    else:
        missing.append("At least one education entry required")

    # 6. Skills (20%)
    skills = profile_dict.get("skills") or []
    skill_names = (s.get("name") if isinstance(s, dict) else s for s in skills)
    valid_skills = {name.strip().casefold() for name in skill_names if _has_text(name)}
    if len(valid_skills) >= 5:
        score += 0.20
        strengths.append(f"{len(valid_skills)} skills listed")
    elif len(valid_skills) >= 2:
        score += 0.12
        missing.append("Add up to 5 distinct relevant skills to complete this section")
    else:
        missing.append("Add distinct relevant technical or professional skills")

    # Additional profile enhancements (strengths)
    projects = profile_dict.get("projects") or []
    if projects:
        strengths.append(f"{len(projects)} project(s) recorded")
    certs = profile_dict.get("certifications") or []
    if certs:
        strengths.append(f"{len(certs)} certification(s) listed")
    langs = contact.get("languages") or profile_dict.get("languages") or []
    if isinstance(langs, list) and langs:
        strengths.append(f"{len(langs)} language(s) recorded")

    normalized_score = round(min(score, 1.0), 2)
    percentage = round(normalized_score * 100)

    return CompletenessReport(
        score=normalized_score,
        percentage=percentage,
        missing_elements=missing,
        strengths=strengths,
    )
