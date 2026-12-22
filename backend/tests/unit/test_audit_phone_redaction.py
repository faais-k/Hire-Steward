"""Synthetic phone and non-phone cases. No contact or provider requests are made."""

import json
from pathlib import Path

import pytest
from phonenumbers import PhoneNumberFormat, PhoneNumberType, example_number_for_type, format_number

from backend.app.domain.ai_gateway import ClassificationLevel, TaskPayload, validate_privacy_and_sanitize
from backend.app.evaluation.pii_mapper import PIICoordinateMapper


FIXTURES = json.loads(
    (Path(__file__).parents[1] / "fixtures" / "phone_redaction.json").read_text(encoding="utf-8")
)


def cases(group):
    for family, variants in FIXTURES[group].items():
        for index, text in enumerate(variants, 1):
            yield pytest.param(text, id=f"{family}-{index:02}")


@pytest.mark.parametrize("number", cases("phones"))
def test_redacts_full_phone_in_prose(number):
    mapper = PIICoordinateMapper()
    result = mapper.mask_text(f"Reach the candidate at {number}.")
    assert result.sanitized_text == "Reach the candidate at [PHONE_REDACTED]."
    assert result.segments[0].orig_text == number
    assert mapper.mask_text(result.sanitized_text).sanitized_text == result.sanitized_text


@pytest.mark.parametrize("text", cases("numeric_text"))
def test_preserves_non_phone_numbers(text):
    assert PIICoordinateMapper().mask_text(text).sanitized_text == text


def test_external_prompt_masks_contact_fields_together():
    original = TaskPayload(
        task_name="offline_redaction_test",
        privacy_level=ClassificationLevel.CANDIDATE_SENSITIVE,
        prompt="Avery Example | avery@example.invalid | 98450 12345 | https://example.invalid/avery",
    )
    result = validate_privacy_and_sanitize(original, is_external=True, candidate_name="Avery Example")
    assert result.prompt == "[CANDIDATE_NAME] | [EMAIL_REDACTED] | [PHONE_REDACTED] | [URL_REDACTED]"


def example_formats():
    for region in FIXTURES["phones"]:
        for kind in (PhoneNumberType.FIXED_LINE, PhoneNumberType.MOBILE):
            example = example_number_for_type(region, kind)
            international = format_number(example, PhoneNumberFormat.INTERNATIONAL)
            national = format_number(example, PhoneNumberFormat.NATIONAL)
            for index, number in enumerate((
                international.replace(" ", "\u202f"),
                international + " ext. 27",
                national,
                national.replace(" ", "\u00a0"),
            )):
                yield pytest.param(number, id=f"{region}-{kind}-{index}")


@pytest.mark.parametrize("number", example_formats())
def test_heldout_numbering_plan_examples(number):
    result = PIICoordinateMapper().mask_text(f"Office: {number}; backup unavailable.")
    assert result.sanitized_text == "Office: [PHONE_REDACTED]; backup unavailable."
    assert result.segments[0].orig_text == number
