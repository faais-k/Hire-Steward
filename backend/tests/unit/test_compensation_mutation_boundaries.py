"""Contract coverage for risk-bearing compensation mutation survivors."""

from decimal import Decimal

import pytest

from backend.app.domain.compensation import (
    CompensationEvidence,
    EvidenceVerificationState,
    PayPeriod,
    ReportedCompensationStatus,
    assess_compensation,
    validate_money,
)


def test_money_rejects_sub_cent_values_even_when_rounding_would_preserve_value():
    with pytest.raises(ValueError, match="at most two decimal places"):
        validate_money(Decimal("20.001"))


@pytest.mark.parametrize("amount", [Decimal("NaN"), Decimal("Infinity"), 20])
def test_money_requires_a_finite_decimal(amount):
    with pytest.raises(ValueError, match="finite decimal"):
        validate_money(amount)


@pytest.mark.parametrize(
    ("low", "high", "error"),
    [
        (None, Decimal("200"), "both ends"),
        (Decimal("100"), None, "both ends"),
        (Decimal("200"), Decimal("100"), "minimum exceeds"),
    ],
)
def test_paid_ranges_require_both_bounds_in_order(low, high, error):
    evidence = CompensationEvidence(
        ReportedCompensationStatus.PAID, EvidenceVerificationState.VERIFIED,
        "INR", PayPeriod.YEAR, minimum_amount=low, maximum_amount=high,
    )
    with pytest.raises(ValueError, match=error):
        assess_compensation(evidence, Decimal("100"))


@pytest.mark.parametrize("period", [PayPeriod.HOUR, PayPeriod.DAY, PayPeriod.CONTRACT])
def test_recurrence_alone_does_not_annualize_other_pay_periods(period):
    evidence = CompensationEvidence(
        ReportedCompensationStatus.PAID, EvidenceVerificationState.VERIFIED,
        "INR", period, amount=Decimal("100"), recurring=True,
    )
    decision = assess_compensation(evidence, Decimal("100"))
    assert decision.reason_code == "INSUFFICIENT_CONVERSION_BASIS"
    assert decision.normalized_minimum_annual is None


def test_recurring_monthly_range_normalizes_each_endpoint_exactly():
    evidence = CompensationEvidence(
        ReportedCompensationStatus.PAID, EvidenceVerificationState.VERIFIED,
        "".join(("I", "NR")), PayPeriod.MONTH,
        minimum_amount=Decimal("1000.01"), maximum_amount=Decimal("2000.02"), recurring=True,
    )
    decision = assess_compensation(evidence, Decimal("15000"))
    assert decision.reason_code == "RANGE_CROSSES_MINIMUM"
    assert decision.normalized_minimum_annual == Decimal("12000.12")
    assert decision.normalized_maximum_annual == Decimal("24000.24")


def test_money_rejects_a_negative_cent():
    with pytest.raises(ValueError, match="must be non-negative"):
        validate_money(Decimal("-0.01"))


@pytest.mark.parametrize(
    ("low", "high", "reason"),
    [
        ("70", "100", "RANGE_CROSSES_MINIMUM"),
        ("100", "100", "RANGE_MEETS_MINIMUM"),
        ("100.01", "120", "RANGE_MEETS_MINIMUM"),
    ],
)
def test_range_boundaries_preserve_exact_floor_semantics(low, high, reason):
    evidence = CompensationEvidence(
        ReportedCompensationStatus.PAID, EvidenceVerificationState.VERIFIED,
        "INR", PayPeriod.YEAR, minimum_amount=Decimal(low), maximum_amount=Decimal(high),
    )
    decision = assess_compensation(evidence, Decimal("100"))
    assert decision.reason_code == reason


def test_recurring_range_overflow_remains_unresolved():
    evidence = CompensationEvidence(
        ReportedCompensationStatus.PAID, EvidenceVerificationState.VERIFIED,
        "INR", PayPeriod.MONTH, minimum_amount=Decimal("100000"),
        maximum_amount=Decimal("9999999999999999.99"), recurring=True,
    )
    decision = assess_compensation(evidence, Decimal("100"))
    assert decision.reason_code == "NORMALIZED_AMOUNT_OUT_OF_RANGE"
    assert decision.normalized_maximum_annual is None
