import os
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


from backend.app.db.test_target import (
    POSTGRES_TEST_DATABASE,
    confirm_postgres_database,
    load_test_database_url,
    postgres_connect_args,
)


@pytest.fixture(autouse=True, scope="session")
def enforce_test_database_isolation():
    """Remove ambient application/libpq settings from integration test processes."""
    with pytest.MonkeyPatch.context() as environment:
        environment.delenv("DATABASE_URL", raising=False)
        environment.delenv("HIRE_STEWARD_BACKUP_PASSPHRASE", raising=False)
        for variable in tuple(os.environ):
            if variable.upper().startswith("PG"):
                environment.delenv(variable)
        if os.getenv("JOBPILOT_TEST_DATABASE_URL"):
            try:
                load_test_database_url()
            except ValueError as error:
                pytest.fail(str(error), pytrace=False)
        yield


@pytest.fixture(scope="session")
def verified_postgres_test_url(enforce_test_database_isolation):
    if not os.getenv("JOBPILOT_TEST_DATABASE_URL"):
        pytest.skip("JOBPILOT_TEST_DATABASE_URL is not configured")
    url = load_test_database_url()
    engine = create_engine(url, connect_args=postgres_connect_args(url), hide_parameters=True)
    try:
        with engine.connect() as connection:
            confirm_postgres_database(connection, POSTGRES_TEST_DATABASE)
    finally:
        engine.dispose()
    return url


@pytest.fixture(autouse=True)
def require_positive_postgres_identity(request: pytest.FixtureRequest) -> None:
    if request.node.get_closest_marker("postgres") is not None:
        request.getfixturevalue("verified_postgres_test_url")


@dataclass(frozen=True)
class PostgresDatabase:
    engine: Engine
    session_factory: sessionmaker[Session]
    schema: str


@pytest.fixture
def postgres_database(verified_postgres_test_url):
    """Dedicated jobpilot_test database with one disposable schema per test."""
    with isolated_postgres_schema(verified_postgres_test_url) as database:
        yield database


@contextmanager
def isolated_postgres_schema(url):
    """Open an additional disposable schema on the already verified test database."""
    schema = f"jobpilot_test_{uuid4().hex}"
    admin_engine = create_engine(url, connect_args=postgres_connect_args(url), hide_parameters=True)
    engine: Engine | None = None
    created = False
    try:
        with admin_engine.begin() as connection:
            confirm_postgres_database(connection, POSTGRES_TEST_DATABASE)
            connection.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
        created = True
        engine = create_engine(
            url,
            connect_args=postgres_connect_args(url, options=f"-csearch_path={schema}"),
            hide_parameters=True,
            pool_pre_ping=True,
        )
        yield PostgresDatabase(
            engine=engine,
            session_factory=sessionmaker(bind=engine, expire_on_commit=False),
            schema=schema,
        )
    finally:
        if engine is not None:
            engine.dispose()
        if created:
            with admin_engine.begin() as connection:
                confirm_postgres_database(connection, POSTGRES_TEST_DATABASE)
                connection.exec_driver_sql(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        admin_engine.dispose()


def upgrade(database: PostgresDatabase, revision: str = "head") -> None:
    config = Config("backend/alembic.ini")
    with database.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, revision)


def local_headers() -> dict[str, str]:
    return {"host": "localhost", "origin": "http://localhost"}
