"""Concurrent spend reservations against the dedicated PostgreSQL test schema."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from backend.app.db.models import UserSettingsModel
from backend.app.evaluation.budget import BudgetExceededError
from backend.app.services import ai_spend
from backend.app.services.ai_service import AIGatewayService
from backend.tests.integration.conftest import PostgresDatabase, upgrade


@pytest.mark.postgres
@pytest.mark.parametrize("caller_isolation", ["READ COMMITTED", "REPEATABLE READ"])
def test_parallel_ai_reservations_share_one_budget(
    postgres_database: PostgresDatabase, caller_isolation: str
) -> None:
    upgrade(postgres_database)
    session_factory = sessionmaker(postgres_database.engine.execution_options(isolation_level=caller_isolation))
    task = "job_normalize"
    provider = "groq"
    with session_factory.begin() as session:
        session.add(UserSettingsModel(id="default", ai_budget_limit_usd=0.015))
    gateway = AIGatewayService()
    with session_factory() as session:
        assert session.scalar(text("SHOW transaction_isolation")) == caller_isolation.lower()
        with ai_spend._transaction(session) as billing:
            assert billing.scalar(text("SHOW transaction_isolation")) == "read committed"
        tokens = [gateway.approve_spend(session, task, provider, 0.01)["reservation_token"] for _ in range(2)]
        expired = gateway.approve_spend(session, task, provider, 0.01, ttl_minutes=0)["reservation_token"]
        assert not ai_spend.reserve(session, expired, provider, task, 0.01)
        assert not ai_spend.reserve(session, tokens[0], "openai", task, 0.01)
        assert not ai_spend.reserve(session, tokens[0], provider, "application_draft", 0.01)
        assert not ai_spend.reserve(session, tokens[0], provider, task, 0.011)

    barrier = Barrier(2, timeout=5)

    def reserve(token: str) -> bool:
        with session_factory() as session:
            barrier.wait()
            try:
                return ai_spend.reserve(session, token, provider, task, 0.01)
            except BudgetExceededError as exc:
                assert str(exc) == "The configured budget has insufficient remaining headroom."
                return False

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(reserve, tokens))

    assert results.count(True) == 1
    winner = results.index(True)
    with session_factory() as session:
        assert ai_spend.get_summary(session).active_reservations_usd == 0.01
        ai_spend.reconcile(session, tokens[winner], 0.004)
        ai_spend.reconcile(session, tokens[winner], 0.003)
        assert not ai_spend.reserve(session, tokens[winner], provider, task, 0.01)
        assert ai_spend.reserve(session, tokens[1 - winner], provider, task, 0.01)

    with session_factory() as session:
        summary = ai_spend.get_summary(session)
        assert summary.committed_spend_usd == 0.004
        assert summary.active_reservations_usd == 0.01
        assert summary.remaining_budget_usd == 0.001
