"""Pytest fixtures for isolated local contract test servers."""

from __future__ import annotations

from typing import Generator
import pytest

from backend.tests.contract.mock_server import ContractTestServer


@pytest.fixture(scope="session")
def contract_server() -> Generator[ContractTestServer, None, None]:
    """Spin up local loopback contract server once per test session."""
    server = ContractTestServer()
    server.start()
    try:
        yield server
    finally:
        server.stop()


@pytest.fixture(autouse=True)
def reset_contract_server(contract_server: ContractTestServer) -> Generator[None, None, None]:
    """Reset scenario state and recorded requests between individual tests."""
    contract_server.reset()
    yield
