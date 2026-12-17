"""SQLite configuration and session handling."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from backend.app.models import Base

LOG = logging.getLogger("samanvay.db")

# Additive columns introduced after the first database was created. SQLite has
# no migration tool in this project, so `initialize` adds only missing columns
# and never rewrites or drops existing data.
_ADDITIVE_COLUMNS: dict[str, dict[str, str]] = {
    "readings": {
        "raw_unit": "VARCHAR(16)",
        "calibrated": "BOOLEAN NOT NULL DEFAULT 0",
        "calibrated_value": "FLOAT",
        "calibrated_unit": "VARCHAR(16)",
        "calibration_id": "VARCHAR(64)",
        "calibration_version": "INTEGER",
        "quality_reason": "VARCHAR(64)",
    },
    "node_status": {
        "last_status_seen": "DATETIME",
        "last_telemetry_seen": "DATETIME",
    },
    "commands": {
        "allocation_plan_id": "VARCHAR(64)",
        "dispatch_mode": "VARCHAR(16) NOT NULL DEFAULT 'simulation'",
        "lifecycle_status": "VARCHAR(24) NOT NULL DEFAULT 'CREATED'",
        "dispatch_attempts": "INTEGER NOT NULL DEFAULT 0",
        "last_dispatch_at": "DATETIME",
        "started_at": "DATETIME",
        "completed_at": "DATETIME",
        "last_ack_state": "VARCHAR(16)",
        "last_ack_at": "DATETIME",
        "retry_count": "INTEGER NOT NULL DEFAULT 0",
        "failure_reason": "VARCHAR(120)",
        "completion_deadline": "DATETIME",
        "payload": "VARCHAR(500)",
        "provenance": "VARCHAR(16) NOT NULL DEFAULT 'simulation'",
        "safety_evaluation_id": "VARCHAR(64)",
        "safety_outcome": "VARCHAR(16)",
        "request_id": "VARCHAR(128)",
        "origin_trusted": "BOOLEAN NOT NULL DEFAULT 0",
    },
}


def _apply_sqlite_pragmas(dbapi_connection, connection_record) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
    finally:
        cursor.close()


class Database:
    """Owns the SQLAlchemy engine. One short-lived session per operation."""

    def __init__(self, path: Path | str, *, echo: bool = False) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.engine: Engine = create_engine(
            f"sqlite:///{self.path.as_posix()}",
            echo=echo,
            future=True,
            # MQTT callback threads and the FastAPI lifecycle use this engine.
            connect_args={"check_same_thread": False},
        )
        event.listen(self.engine, "connect", _apply_sqlite_pragmas)
        self._session_factory = sessionmaker(
            bind=self.engine, expire_on_commit=False, class_=Session
        )

    def initialize(self) -> None:
        Base.metadata.create_all(self.engine)
        _apply_additive_columns(self.engine)
        LOG.info("Database initialized at %s", self.path)

    @contextmanager
    def session(self) -> Iterator[Session]:
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def ping(self) -> bool:
        """Cheap availability probe. Never raises."""
        try:
            with self.engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            return True
        except Exception:  # noqa: BLE001 - health reporting must not crash
            LOG.warning("Database ping failed", exc_info=True)
            return False

    def dispose(self) -> None:
        self.engine.dispose()
        LOG.info("Database connection closed")


def _apply_additive_columns(engine: Engine) -> None:
    """Add known new columns to an existing database. Never destructive."""
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    for table, columns in _ADDITIVE_COLUMNS.items():
        if table not in existing_tables:
            continue
        present = {column["name"] for column in inspector.get_columns(table)}
        missing = [(name, ddl) for name, ddl in columns.items() if name not in present]
        if not missing:
            continue
        with engine.begin() as connection:
            for name, ddl in missing:
                connection.execute(text(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {ddl}'))
                LOG.info("Added column %s.%s", table, name)
