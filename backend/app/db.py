"""Database construction and test-target safety checks."""

from __future__ import annotations

from collections.abc import Generator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.orm import Session as OrmSession

from app.config import Settings


class Base(DeclarativeBase):
    """Base class for Fieldwork relational models."""


def create_database_engine(settings: Settings) -> Engine:
    """Create an engine lazily; importing config or models never connects to PostgreSQL."""

    engine = create_engine(settings.database_url, pool_pre_ping=True)

    @event.listens_for(engine, "connect")
    def set_connection_timezone(dbapi_connection, _connection_record) -> None:
        """Keep ORM timestamp values as UTC instants without rewriting URL options.

        PostgreSQL's session time zone controls how ``timestamptz`` values are
        materialized by psycopg.  A non-UTC ZoneInfo object can make Python
        subtraction use wall-clock arithmetic over a DST boundary.  This runs
        after the URL's driver options have selected the connection and leaves
        settings such as a test schema's ``search_path`` intact.
        """

        with dbapi_connection.cursor() as cursor:
            cursor.execute("SET TIME ZONE 'UTC'")
        dbapi_connection.commit()

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[OrmSession]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db(request: Request) -> Generator[OrmSession, None, None]:
    """Yield a transaction and roll it back on any failed path operation."""

    session: OrmSession = request.app.state.session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# FastAPI 0.116+ closes function-scoped yield dependencies before response transmission.
DatabaseSession = Annotated[OrmSession, Depends(get_db, scope="function")]


def assert_safe_test_database_url(database_url: str) -> None:
    """Refuse tests unless their URL names a deliberately dedicated PostgreSQL database."""

    url = make_url(database_url)
    database_name = (url.database or "").lower()
    if not url.drivername.startswith("postgresql"):
        raise RuntimeError("TEST_DATABASE_URL must use PostgreSQL.")
    if not database_name.startswith("fitbit_test_"):
        raise RuntimeError(
            "TEST_DATABASE_URL database name must begin with 'fitbit_test_' to protect app data."
        )
