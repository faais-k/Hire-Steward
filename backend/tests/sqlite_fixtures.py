"""Create independent in-memory databases for tests that need a migrated schema."""

from contextlib import closing
from functools import cache
from pathlib import Path
import sqlite3

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import URL
from sqlalchemy.pool import StaticPool


def _new_engine() -> Engine:
    return create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False, "autocommit": False},
        poolclass=StaticPool,
    )


def _upgrade_to_head(engine: Engine) -> None:
    config = Config("backend/alembic.ini")
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


@cache
def _migrated_image() -> bytes:
    engine = _new_engine()
    try:
        _upgrade_to_head(engine)
        with engine.connect() as connection:
            return connection.connection.driver_connection.serialize()
    finally:
        engine.dispose()


def load_migrated_sqlite_schema(engine: Engine) -> None:
    """Populate a fresh in-memory engine without changing its transaction mode or pool."""
    # Python may be built with an SQLite library that omits serialization.
    if hasattr(sqlite3.Connection, "serialize"):
        image = _migrated_image()
        with engine.connect() as connection:
            connection.connection.driver_connection.deserialize(image)
    else:
        _upgrade_to_head(engine)


def create_migrated_sqlite_engine() -> Engine:
    """Copy the migration-built schema and seeds into a new database per caller."""
    engine = _new_engine()
    try:
        load_migrated_sqlite_schema(engine)
    except BaseException:
        engine.dispose()
        raise
    return engine


def create_migrated_sqlite_file_engine(path: Path) -> Engine:
    """Give concurrent sessions separate connections to the same migrated database."""
    path.touch(exist_ok=False)
    source = create_migrated_sqlite_engine()
    try:
        with source.connect() as connection, closing(sqlite3.connect(path)) as destination:
            connection.connection.driver_connection.backup(destination)
    finally:
        source.dispose()
    return create_engine(
        URL.create("sqlite+pysqlite", database=str(path)),
        connect_args={"autocommit": False},
    )
