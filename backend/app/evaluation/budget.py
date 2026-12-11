"""Pre-dispatch Budget Reservation and Cost Tracking (Task 8.2 Checkpoint B Stage B1).

Enforces:
1. Pre-dispatch budget reservation against worst-case token liabilities.
2. Hard ceiling enforcement: dispatches exceeding remaining budget are rejected pre-socket.
3. Model-specific pricing structures with token overhead accounting.
4. Post-response reconciliation adjusting active reservations to actual measured spend.
5. Strict handling of unresolved/ambiguous calls (timeouts and 5xx errors retain liability).
"""

from __future__ import annotations

from decimal import ROUND_CEILING, Decimal
import threading
from typing import Mapping

from pydantic import BaseModel, ConfigDict, Field

MICROS_PER_USD = 1_000_000


class BudgetExceededError(Exception):
    """Raised when an evaluation attempt exceeds the authorized budget cap."""

    pass


class ModelPricing(BaseModel):
    """Pricing rates and overheads for a specific model candidate."""

    model_config = ConfigDict(frozen=True)

    model_alias: str
    input_rate_per_million: float
    output_rate_per_million: float
    injected_overhead_tokens: int = 0


DEFAULT_PRICING_TABLE: dict[str, ModelPricing] = {
    "openai/gpt-oss-20b": ModelPricing(
        model_alias="openai/gpt-oss-20b",
        input_rate_per_million=0.17,
        output_rate_per_million=0.36,
        injected_overhead_tokens=512,
    ),
    "claude-sonnet-5-5": ModelPricing(
        model_alias="claude-sonnet-5-5",
        input_rate_per_million=2.00,
        output_rate_per_million=10.00,
        injected_overhead_tokens=300,  # Structured output schema overhead injected by Anthropic
    ),
    "gpt-6.1-sol": ModelPricing(
        model_alias="gpt-6.1-sol",
        input_rate_per_million=2.00,
        output_rate_per_million=10.00,
        injected_overhead_tokens=0,
    ),
    "llama-3.3-70b-versatile": ModelPricing(
        model_alias="llama-3.3-70b-versatile",
        input_rate_per_million=0.59,
        output_rate_per_million=0.79,
        injected_overhead_tokens=0,
    ),
    "llama-3.1-8b-instant": ModelPricing(
        model_alias="llama-3.1-8b-instant",
        input_rate_per_million=0.05,
        output_rate_per_million=0.08,
        injected_overhead_tokens=0,
    ),
    "mixtral-8x7b-32768": ModelPricing(
        model_alias="mixtral-8x7b-32768",
        input_rate_per_million=0.24,
        output_rate_per_million=0.24,
        injected_overhead_tokens=0,
    ),
    "gemini-2.0-flash": ModelPricing(
        model_alias="gemini-2.0-flash",
        input_rate_per_million=0.10,
        output_rate_per_million=0.40,
        injected_overhead_tokens=0,
    ),
    "gemini-3.6-flash": ModelPricing(
        model_alias="gemini-3.6-flash",
        # Use the announced standard rate rather than assuming the December promotion.
        input_rate_per_million=1.50,
        output_rate_per_million=7.50,
    ),
    "gemini-1.5-pro": ModelPricing(
        model_alias="gemini-1.5-pro",
        input_rate_per_million=1.25,
        output_rate_per_million=5.00,
        injected_overhead_tokens=0,
    ),
    "ollama-local": ModelPricing(
        model_alias="ollama-local",
        input_rate_per_million=0.0,
        output_rate_per_million=0.0,
        injected_overhead_tokens=0,
    ),
}


class BudgetSummary(BaseModel):
    """Snapshot of budget tracker financial status."""

    model_config = ConfigDict(frozen=True)

    budget_cap_usd: float
    committed_spend_usd: float
    active_reservations_usd: float
    total_liability_usd: float
    remaining_budget_usd: float
    is_exhausted: bool


def _rounded_token_cost(pricing: ModelPricing, input_tokens: int, output_tokens: int) -> float:
    micros = (
        input_tokens * Decimal(str(pricing.input_rate_per_million))
        + output_tokens * Decimal(str(pricing.output_rate_per_million))
    )
    return float(micros.to_integral_value(rounding=ROUND_CEILING) / MICROS_PER_USD)


def estimate_call_cost(
    model_alias: str,
    estimated_input_tokens: int = 1800,
    max_output_tokens: int = 1000,
    pricing_table: Mapping[str, ModelPricing] | None = None,
) -> float:
    """Calculate worst-case dispatch cost, rounding up to whole micro-USD."""
    table = pricing_table or DEFAULT_PRICING_TABLE
    pricing = table.get(model_alias)
    if pricing is None:
        # Conservative fallback pricing
        pricing = ModelPricing(
            model_alias=model_alias,
            input_rate_per_million=3.00,
            output_rate_per_million=15.00,
            injected_overhead_tokens=300,
        )

    effective_input_tokens = estimated_input_tokens + pricing.injected_overhead_tokens
    return _rounded_token_cost(pricing, effective_input_tokens, max_output_tokens)


def calculate_actual_cost(
    model_alias: str,
    reported_input_tokens: int,
    reported_output_tokens: int,
    pricing_table: Mapping[str, ModelPricing] | None = None,
) -> float:
    """Calculate reported usage cost, rounding up to whole micro-USD."""
    table = pricing_table or DEFAULT_PRICING_TABLE
    pricing = table.get(model_alias)
    if pricing is None:
        pricing = ModelPricing(
            model_alias=model_alias,
            input_rate_per_million=3.00,
            output_rate_per_million=15.00,
            injected_overhead_tokens=0,
        )

    return _rounded_token_cost(pricing, reported_input_tokens, reported_output_tokens)


class BudgetTracker:
    """Thread-safe budget reservation and expenditure tracker."""

    def __init__(
        self,
        budget_cap_usd: float = 5.0,
        pricing_table: Mapping[str, ModelPricing] | None = None,
    ) -> None:
        self.budget_cap_usd = float(budget_cap_usd)
        self.pricing_table = dict(pricing_table or DEFAULT_PRICING_TABLE)
        self._committed_spend_usd: float = 0.0
        self._active_reservations: dict[str, float] = {}
        self._lock = threading.Lock()

    def can_reserve(self, amount_usd: float) -> bool:
        """Check if an additional reservation fits within the budget cap."""
        with self._lock:
            total_active = sum(self._active_reservations.values())
            projected = self._committed_spend_usd + total_active + amount_usd
            return projected <= (self.budget_cap_usd + 1e-9)

    def reserve(self, reservation_id: str, amount_usd: float) -> float:
        """Reserve funds prior to dispatching an API call. Raises BudgetExceededError if limit breached."""
        with self._lock:
            if reservation_id in self._active_reservations:
                return self._active_reservations[reservation_id]

            total_active = sum(self._active_reservations.values())
            projected = self._committed_spend_usd + total_active + amount_usd
            if projected > (self.budget_cap_usd + 1e-9):
                remaining = max(0.0, self.budget_cap_usd - (self._committed_spend_usd + total_active))
                raise BudgetExceededError(
                    f"Budget cap exceeded. Required: ${amount_usd:.4f}, "
                    f"Remaining: ${remaining:.4f}, Cap: ${self.budget_cap_usd:.2f}"
                )

            self._active_reservations[reservation_id] = amount_usd
            return amount_usd

    def reconcile(self, reservation_id: str, actual_spend_usd: float) -> None:
        """Settle an active reservation with actual reported spend."""
        with self._lock:
            self._active_reservations.pop(reservation_id, None)
            self._committed_spend_usd += actual_spend_usd

    def record_unresolved_liability(self, reservation_id: str) -> None:
        """Handle timeouts and ambiguous failures: convert active reservation to committed liability."""
        with self._lock:
            reserved = self._active_reservations.pop(reservation_id, None)
            if reserved is not None:
                self._committed_spend_usd += reserved

    def release(self, reservation_id: str) -> None:
        """Release reservation without charging committed spend (e.g., pre-socket abort)."""
        with self._lock:
            self._active_reservations.pop(reservation_id, None)

    def get_summary(self) -> BudgetSummary:
        """Return snapshot summary of the budget tracker state."""
        with self._lock:
            total_active = sum(self._active_reservations.values())
            total_liability = self._committed_spend_usd + total_active
            remaining = max(0.0, self.budget_cap_usd - total_liability)
            return BudgetSummary(
                budget_cap_usd=self.budget_cap_usd,
                committed_spend_usd=round(self._committed_spend_usd, 6),
                active_reservations_usd=round(total_active, 6),
                total_liability_usd=round(total_liability, 6),
                remaining_budget_usd=round(remaining, 6),
                is_exhausted=remaining <= 1e-6,
            )
