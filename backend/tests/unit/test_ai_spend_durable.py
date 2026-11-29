"""Durable gateway behavior with a no-network provider stand-in."""

from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from backend.app.db.models import UserSettingsModel
from backend.app.domain.ai_gateway import TaskPayload
from backend.app.evaluation.budget import BudgetExceededError, calculate_actual_cost, estimate_call_cost
from backend.app.evaluation.groq_adapter import GroqAdapterConfig, GroqProviderAdapter
from backend.app.services.ai_service import AIGatewayService


@pytest.fixture
def spend_engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_engine(f"sqlite:///{(tmp_path / 'spend.db').as_posix()}")
    with engine.begin() as connection:
        config = Config("backend/alembic.ini")
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    yield engine
    engine.dispose()


def test_ai_approval_and_unknown_liability_survive_gateway_restart(spend_engine: Engine) -> None:
    engine = spend_engine
    attempts: list[str] = []

    def synthetic_provider(**_kwargs):
        attempts.append("dispatched")
        raise TimeoutError

    billing = SimpleNamespace(
        config=SimpleNamespace(resolved_checkpoint_id="llama-3.3-70b-versatile", max_tokens=128),
        generate_structured=synthetic_provider,
    )
    payload = TaskPayload(task_name="job_normalize", prompt="Public job title")

    with Session(engine) as session:
        token = AIGatewayService().approve_spend(session, "job_normalize", "groq", 0.1)["reservation_token"]
        other_token = AIGatewayService().approve_spend(session, "job_normalize", "groq", 0.1)["reservation_token"]

    gateway = AIGatewayService()
    gateway.set_adapter("groq", billing)
    with Session(engine) as session:
        result = gateway.execute_task(session, payload, "groq", token, allow_fallback=False)
        assert result.error_type == "EXECUTION_ERROR"

    restarted = AIGatewayService()
    restarted.set_adapter("groq", billing)
    with Session(engine) as session:
        summary = restarted.get_status(session)
        assert summary["active_reservations_usd"] > 0
        assert summary["remaining_budget_usd"] < summary["budget_cap_usd"]
        digests = set(session.scalars(text("SELECT token_digest FROM ai_spend_approvals")))
        assert digests == {sha256(item.encode()).hexdigest() for item in [token, other_token]}
        result = restarted.execute_task(session, payload, "groq", token, allow_fallback=False)
        assert result.error_type == "NOT_AUTHORIZED"
        assert len(attempts) == 1

    with Session(engine) as session:
        settings = session.get(UserSettingsModel, "default")
        settings.ai_budget_limit_usd = 0.0
        session.commit()
        assert restarted.get_status(session)["remaining_budget_usd"] == 0
        denied = restarted.execute_task(session, payload, "groq", other_token, allow_fallback=False)
        assert denied.error_type == "BUDGET_EXCEEDED"
        assert len(attempts) == 1
        with pytest.raises(BudgetExceededError):
            restarted.approve_spend(session, "job_normalize", "groq", 0.1)


def test_fractional_micro_dollar_usage_and_estimate_round_up() -> None:
    model = "llama-3.1-8b-instant"
    assert estimate_call_cost(model, 8, 1) == 0.000001
    assert calculate_actual_cost(model, 8, 1) == 0.000001


@pytest.mark.parametrize(
    ("content", "refusal", "finish_reason", "success"),
    [
        ('{"title":"Engineer"}', None, "stop", True),
        ("not valid JSON", None, "stop", False),
        ("{}", None, "stop", False),
        ('{"title":NaN}', None, "stop", False),
        (None, None, "stop", False),
        ({"title": "Unexpected non-text content"}, None, "stop", False),
        ('{"title":"Engineer"}', "refused", "stop", False),
        ('{"title":"Engineer"}', None, "length", False),
    ],
)
def test_gateway_settles_known_usage_even_for_unusable_output(
    spend_engine: Engine, content: str | dict[str, str] | None, refusal: str | None, finish_reason: str, success: bool,
) -> None:
    def reply(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "choices": [{"message": {"content": content, "refusal": refusal}, "finish_reason": finish_reason}],
            "usage": {"prompt_tokens": 8, "completion_tokens": 1},
        })

    gateway = AIGatewayService()
    gateway.set_adapter("groq", GroqProviderAdapter(
        config=GroqAdapterConfig(resolved_checkpoint_id="llama-3.1-8b-instant", max_tokens=1),
        api_key=SecretStr("local-fixture"),
        transport=httpx.MockTransport(reply),
    ))
    payload = TaskPayload(task_name="job_normalize", prompt="Public job title")

    with Session(spend_engine) as session:
        token = gateway.approve_spend(session, "job_normalize", "groq", 0.01)["reservation_token"]
        result = gateway.execute_task(session, payload, "groq", token, allow_fallback=False)
        assert result.success is success
        if not success:
            assert result.error_type == "EXECUTION_ERROR"
            assert result.structured_output is None

    with Session(spend_engine) as session:
        summary = gateway.get_status(session)
        assert summary["active_reservations_usd"] == 0
        assert summary["committed_spend_usd"] == 0.000001
