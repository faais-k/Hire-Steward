"""Fail-closed connection checks shared by the PostgreSQL test and drill entry points."""

from __future__ import annotations

import os
import re

from sqlalchemy.engine import Connection, URL, make_url
from sqlalchemy.exc import ArgumentError

POSTGRES_TEST_DATABASE = "jobpilot_test"
POSTGRES_E2E_DATABASE = "jobpilot_e2e"
TEST_DATABASE_ENV = {
    POSTGRES_TEST_DATABASE: "JOBPILOT_TEST_DATABASE_URL",
    POSTGRES_E2E_DATABASE: "JOBPILOT_E2E_DATABASE_URL",
}
LOOPBACK_HOSTS = {"127.0.0.1": "127.0.0.1", "localhost": "127.0.0.1", "::1": "::1"}


def parse_local_postgres_url(raw_url: str | None, *, database: str, label: str) -> URL:
    """Accept one explicit loopback target. libpq options must come from trusted code."""
    error = ValueError(f"{label} requires an unambiguous local postgresql+psycopg URL for {database}.")
    if not raw_url or any(character in raw_url for character in "\r\n\t\x00"):
        raise error
    try:
        url = make_url(raw_url)
        valid = (
            url.drivername == "postgresql+psycopg"
            and url.database == database
            and url.host in LOOPBACK_HOSTS
            and bool(url.username)
            and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", url.username or "") is not None
            and not url.query
            and 1 <= (url.port if url.port is not None else 5432) <= 65535
        )
    except (ArgumentError, ValueError):
        raise error from None
    if not valid:
        raise error
    # An explicit numeric address and port also keep libpq environment defaults
    # from choosing the endpoint when this URL reaches a driver or child process.
    return url.set(host=LOOPBACK_HOSTS[url.host], port=url.port or 5432)


def load_test_database_url(database: str = POSTGRES_TEST_DATABASE) -> URL:
    variable = TEST_DATABASE_ENV.get(database)
    if variable is None:
        raise ValueError("PostgreSQL test database target is outside the allowlist.")
    if database == POSTGRES_TEST_DATABASE and os.getenv("JOBPILOT_TEST_DATABASE_NAME", database) != database:
        raise ValueError("JOBPILOT_TEST_DATABASE_NAME must identify the dedicated test database.")
    return parse_local_postgres_url(os.getenv(variable), database=database, label=f"{variable} test database")


def postgres_connect_args(url: URL, *, options: str = "") -> dict[str, str | int]:
    if url.host not in LOOPBACK_HOSTS:
        raise ValueError("PostgreSQL connections require a validated loopback host.")
    return {"hostaddr": LOOPBACK_HOSTS[url.host], "options": options, "connect_timeout": 10}


def confirm_postgres_database(connection: Connection, expected: str) -> None:
    if connection.exec_driver_sql("SELECT pg_catalog.current_database()").scalar_one() != expected:
        raise RuntimeError("PostgreSQL identity check failed for the configured database.")
