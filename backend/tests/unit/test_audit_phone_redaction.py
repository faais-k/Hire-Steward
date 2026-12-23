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


@pytest.mark.parametrize("region", ["GB", "US", "IN"])
def test_bare_number_requires_contact_context_in_prose(region):
    from phonenumbers import national_significant_number

    number = national_significant_number(example_number_for_type(region, PhoneNumberType.MOBILE))
    mapper = PIICoordinateMapper(default_region=region)
    narrative = f"The export recorded {number} in yesterday's tally."
    assert mapper.mask_text(narrative).sanitized_text == narrative
    assert mapper.mask_text(f"Call the candidate at {number}.").sanitized_text == (
        "Call the candidate at [PHONE_REDACTED]."
    )


@pytest.mark.parametrize("prefix", "6789")
@pytest.mark.parametrize("style", ("bare", "separators", "country_code", "pipe_fields"))
def test_unlabeled_indian_mobile_in_resume_header(prefix, style):
    # Synthetic parser inputs. The test never dials or transmits them.
    digits = prefix + "123450123"
    number = {
        "bare": digits,
        "separators": f"{digits[:5]}-{digits[5:]}",
        "country_code": f"+91 {digits}",
        "pipe_fields": digits,
    }[style]
    header = (f"Example Candidate | {number} | applicant@example.test"
              if style == "pipe_fields" else f"Example Candidate\n{number}")
    result = PIICoordinateMapper(default_region="IN").mask_text(f"{header}\n\nExperience")
    phones = [segment for segment in result.segments if segment.entity_type == "PHONE"]
    assert [segment.orig_text for segment in phones] == [number]
    assert number not in result.sanitized_text


def test_numeric_string_negative_set_in_prose():
    mapper = PIICoordinateMapper(default_region="IN")
    contexts = (
        "The ledger shows {} at closing.", "Order ID: {}", "The batch produced {} units.",
        "Yesterday's total was {}.", "Revenue: {}", "Spreadsheet row {} is complete.",
        "Inventory report included {} pieces.", "Internal reference {}", "Dataset key {}", "Batch result {}",
    )
    cases = [template.format(str(600_000_000 + index * 10_000_000 + 467))
             for index, template in enumerate(contexts)]
    cases += [template.format(prefix + "123450123") for template in contexts for prefix in "6789"]
    assert len(cases) == 50
    assert sum(any(s.entity_type == "PHONE" for s in mapper.mask_text(text).segments) for text in cases) == 0
