"""Bounded, read-only view of Greenhouse's application-question metadata."""

from hashlib import sha256
import json
import re
from typing import Literal, cast

from pydantic import BaseModel

from backend.app.adapters.lever import html_to_plain_text
from backend.app.domain.job_posting import InvalidPostingPayloadError


GREENHOUSE_FORM_JOB_ID = re.compile(r"[1-9][0-9]{0,19}")
GREENHOUSE_FORM_INVALID = "GREENHOUSE_FORM_INVALID"
FieldKind = Literal[
    "input_file", "input_text", "input_hidden", "textarea",
    "multi_value_single_select", "multi_value_multi_select", "unknown",
]
QuestionCategory = Literal["STANDARD", "CUSTOM", "LOCATION", "COMPLIANCE", "DEMOGRAPHIC"]
_FIELD_KINDS = frozenset({
    "input_file", "input_text", "input_hidden", "textarea", "multi_value_single_select", "multi_value_multi_select",
})
_STANDARD_FIELDS = frozenset({
    "first_name", "last_name", "email", "phone", "resume", "resume_text", "cover_letter", "cover_letter_text",
})
_MAX_QUESTIONS = 100


class GreenhouseFormField(BaseModel):
    name: str
    kind: FieldKind
    options: list[str]


class GreenhouseFormQuestion(BaseModel):
    label: str
    required: bool
    category: QuestionCategory
    review_required: bool
    fields: list[GreenhouseFormField]


class GreenhouseForm(BaseModel):
    review_required: bool
    data_consent_review_required: bool
    questions: list[GreenhouseFormQuestion]
    source_schema_sha256: str | None = None


def invalid_greenhouse_form() -> InvalidPostingPayloadError:
    return InvalidPostingPayloadError("Greenhouse returned unusable application-question metadata", GREENHOUSE_FORM_INVALID)


def _bounded_list(value: object, maximum: int) -> list[object]:
    if not isinstance(value, list) or len(value) > maximum:
        raise invalid_greenhouse_form()
    return value


def _plain_text(value: object, maximum: int) -> str:
    if not isinstance(value, str) or len(value) > maximum:
        raise invalid_greenhouse_form()
    value = html_to_plain_text(value).strip()
    if not value:
        raise invalid_greenhouse_form()
    return value


def _field(name: object, field_type: object, options: object) -> GreenhouseFormField:
    kind = cast(FieldKind, field_type) if isinstance(field_type, str) and field_type in _FIELD_KINDS else "unknown"
    if not isinstance(name, str) or len(name) > 128:
        raise invalid_greenhouse_form()
    base = name.removesuffix("[]") if kind == "multi_value_multi_select" else name
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", base):
        raise invalid_greenhouse_form()
    labels: list[str] = []
    for option in _bounded_list(options, 100):
        if not isinstance(option, dict):
            raise invalid_greenhouse_form()
        labels.append(_plain_text(option.get("label"), 500))
    return GreenhouseFormField(name=name, kind=kind, options=labels)


def _question(raw: object, category: QuestionCategory) -> GreenhouseFormQuestion:
    if not isinstance(raw, dict) or type(raw.get("required")) is not bool:
        raise invalid_greenhouse_form()
    if category == "DEMOGRAPHIC":
        question_id = raw.get("id")
        if type(question_id) is not int or not GREENHOUSE_FORM_JOB_ID.fullmatch(str(question_id)):
            raise invalid_greenhouse_form()
        fields = [_field(str(question_id), raw.get("type"), raw.get("answer_options"))]
    else:
        fields = []
        for item in _bounded_list(raw.get("fields"), 8):
            if not isinstance(item, dict):
                raise invalid_greenhouse_form()
            fields.append(_field(item.get("name"), item.get("type"), item.get("values", [])))
    if not fields:
        raise invalid_greenhouse_form()
    if category == "CUSTOM" and all(field.name in _STANDARD_FIELDS for field in fields):
        category = "STANDARD"
    required = raw["required"]
    return GreenhouseFormQuestion(
        label=_plain_text(raw.get("label"), 2000),
        required=required,
        category=category,
        review_required=required or category != "STANDARD" or any(
            field.kind in {"unknown", "input_hidden"} for field in fields
        ),
        fields=fields,
    )


def parse_greenhouse_form(payload: object, expected_job_id: str) -> GreenhouseForm:
    if not isinstance(payload, dict) or type(payload.get("id")) is not int or str(payload["id"]) != expected_job_id:
        raise invalid_greenhouse_form()
    demographics = payload.get("demographic_questions")
    if demographics is None:
        demographics = {"questions": []}
    if not isinstance(demographics, dict):
        raise invalid_greenhouse_form()
    groups: tuple[tuple[QuestionCategory, object], ...] = (
        ("CUSTOM", payload.get("questions")),
        ("LOCATION", payload.get("location_questions")),
        ("COMPLIANCE", payload.get("compliance")),
        ("DEMOGRAPHIC", demographics.get("questions")),
    )
    questions: list[GreenhouseFormQuestion] = []
    for category, raw_questions in groups:
        if raw_questions is None and category in {"LOCATION", "COMPLIANCE"}:
            continue
        questions.extend(_question(raw, category) for raw in _bounded_list(raw_questions, _MAX_QUESTIONS - len(questions)))
    notices = _bounded_list(payload.get("data_compliance", []), 20)
    if any(not isinstance(notice, dict) for notice in notices):
        raise invalid_greenhouse_form()
    return GreenhouseForm(
        review_required=bool(notices) or any(question.review_required for question in questions),
        data_consent_review_required=bool(notices),
        questions=questions,
        source_schema_sha256=sha256(json.dumps([groups, notices], sort_keys=True, ensure_ascii=True).encode()).hexdigest(),
    )
