"""Safe Alembic bootstrap for fresh and pre-Alembic SQLite catalogs."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect

from photo_archive.infrastructure.database.catalog import Base


def _alembic_config() -> Config:
    migrations = Path(__file__).with_name("migrations")
    config = Config()
    config.set_main_option("script_location", str(migrations))
    config.set_main_option("sqlalchemy.url", "sqlite:///unused")
    return config


def _validate_legacy_schema(engine: Engine) -> None:
    inspector = inspect(engine)
    existing = set(inspector.get_table_names()) - {"alembic_version"}
    expected = set(Base.metadata.tables)
    if existing != expected:
        missing = sorted(expected - existing)
        unexpected = sorted(existing - expected)
        raise RuntimeError(
            "Existing catalog schema is incomplete or unknown; refusing automatic migration "
            f"(missing tables: {missing}; unexpected tables: {unexpected})."
        )

    for table_name, table in Base.metadata.tables.items():
        actual_columns = {column["name"] for column in inspector.get_columns(table_name)}
        expected_columns = {column.name for column in table.columns}
        if actual_columns != expected_columns:
            raise RuntimeError(
                f"Existing catalog table {table_name!r} does not match the supported legacy "
                "schema; refusing automatic migration."
            )


def upgrade_schema(engine: Engine) -> None:
    """Upgrade a fresh or supported legacy catalog without replacing existing data."""
    config = _alembic_config()
    connection = engine.connect()
    config.attributes["connection"] = connection
    try:
        inspector = inspect(connection)
        tables = set(inspector.get_table_names()) - {"alembic_version"}
        if tables and "alembic_version" not in inspector.get_table_names():
            _validate_legacy_schema(connection)
            command.stamp(config, "head")
        else:
            command.upgrade(config, "head")
    finally:
        connection.close()
