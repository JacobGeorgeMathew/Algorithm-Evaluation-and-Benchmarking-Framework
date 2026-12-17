import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, MetaData, URL, create_engine, event

from ..errors import BenchmarkError


class Database:
    """Local SQLite transactions and programmatic Alembic migrations."""

    def __init__(self, path: Path, *, read_only: bool = False):
        self.path = path.resolve()
        self.read_only = read_only
        url = URL.create("sqlite+pysqlite", database=str(self.path))
        if read_only:
            url = URL.create(
                "sqlite+pysqlite", database=self.path.as_uri(), query={"mode": "ro", "uri": "true"},
            )
        self.engine = create_engine(
            url, connect_args={"autocommit": sqlite3.LEGACY_TRANSACTION_CONTROL},
        )

        @event.listens_for(self.engine, "connect")
        def enable_sqlite_integrity(dbapi_connection, _record) -> None:
            dbapi_connection.execute("PRAGMA foreign_keys = ON")
            dbapi_connection.execute("PRAGMA busy_timeout = 5000")
            dbapi_connection.execute("PRAGMA synchronous = FULL")

        self.metadata = MetaData()

    @staticmethod
    def _migration_config() -> Config:
        config = Config()
        config.set_main_option("script_location", str(Path(__file__).with_name("migrations")).replace("%", "%%"))
        return config

    def migrate(self) -> None:
        if self.read_only:
            raise BenchmarkError("A read-only database cannot be migrated")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        config = self._migration_config()
        with self.engine.connect() as connection:
            journal_mode = connection.exec_driver_sql("PRAGMA journal_mode = WAL").scalar_one()
            if journal_mode != "wal":
                raise BenchmarkError("SQLite could not enable WAL")
            connection.commit()
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            connection.commit()
        self.metadata.reflect(bind=self.engine)

    def open_existing(self) -> None:
        if not self.path.is_file():
            raise BenchmarkError(f"Database does not exist: {self.path}")
        expected = ScriptDirectory.from_config(self._migration_config()).get_current_head()
        with self.engine.connect() as connection:
            current = connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalars().all()
            if current != [expected]:
                raise BenchmarkError("Database schema version differs from the installed package")
        self.metadata.reflect(bind=self.engine)

    @contextmanager
    def transaction(self, *, write: bool = False) -> Iterator[Connection]:
        if write and self.read_only:
            raise BenchmarkError("Cannot write to a read-only database")
        with self.engine.begin() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection

    def check_integrity(self) -> None:
        with self.transaction() as connection:
            failures = connection.exec_driver_sql("PRAGMA integrity_check").scalars().all()
            foreign_key_failures = connection.exec_driver_sql("PRAGMA foreign_key_check").all()
        if failures != ["ok"] or foreign_key_failures:
            raise BenchmarkError(f"SQLite integrity check failed: {failures}, {foreign_key_failures}")

    def close(self) -> None:
        self.engine.dispose()
