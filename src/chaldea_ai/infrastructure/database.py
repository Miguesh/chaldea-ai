import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from importlib.resources import files
from pathlib import Path

from pydantic import ValidationError

from chaldea_ai.application.contracts import ApplicationError, Conflict
from chaldea_ai.application.ports import Repositories
from chaldea_ai.infrastructure.sqlite_repositories import (
    SQLiteAccountRepository,
    SQLiteCatalogRepository,
    SQLiteScanRepository,
)

_MIGRATIONS = ("0001_initial.sql", "0002_scan_sessions.sql")
SCHEMA_VERSION = len(_MIGRATIONS)
_APPLICATION_ID = 0x4348414C


def _version(connection: sqlite3.Connection) -> int:
    app_id = int(connection.execute("PRAGMA application_id").fetchone()[0])
    version = int(connection.execute("PRAGMA user_version").fetchone()[0])
    if app_id == _APPLICATION_ID and 1 <= version <= SCHEMA_VERSION:
        return version
    if app_id == 0 and version == 0:
        has_tables = connection.execute(
            "SELECT 1 FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' LIMIT 1"
        ).fetchone()
        if not has_tables:
            return 0
    raise ApplicationError("Incompatible SQLite database or schema version.")


def _apply_sql(connection: sqlite3.Connection, script: str) -> None:
    # Connection.executescript would commit before running the migration.
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            connection.execute(statement)
            statement = ""
    if statement.strip():
        raise ApplicationError("Incomplete SQL migration.")


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

    def initialize(self) -> int:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect("rwc")) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            version = _version(connection)
            for next_version, filename in enumerate(_MIGRATIONS[version:], start=version + 1):
                script = files(__package__).joinpath("migrations", filename).read_text("utf-8")
                _apply_sql(connection, script)
                connection.execute(f"PRAGMA application_id = {_APPLICATION_ID}")
                connection.execute(f"PRAGMA user_version = {next_version}")
        return SCHEMA_VERSION

    def installed_version(self) -> int | None:
        if not self.path.exists():
            return None
        with closing(self._connect("ro")) as connection:
            return _version(connection)

    @contextmanager
    def transaction(self, write: bool) -> Iterator[Repositories]:
        if not self.path.exists():
            raise ApplicationError("Initialize the database with 'chaldea db init' first.")
        with closing(self._connect("rw" if write else "ro")) as connection, connection:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if _version(connection) != SCHEMA_VERSION:
                raise ApplicationError("Update the database with 'chaldea db init' first.")
            try:
                yield Repositories(
                    SQLiteAccountRepository(connection),
                    SQLiteCatalogRepository(connection),
                    SQLiteScanRepository(connection),
                )
            except sqlite3.IntegrityError as exc:
                raise Conflict("The write violates a database integrity constraint.") from exc
            except ValidationError as exc:
                raise ApplicationError("Stored data failed validation.") from exc

    def _connect(self, mode: str) -> sqlite3.Connection:
        connection = sqlite3.connect(
            f"{self.path.resolve().as_uri()}?mode={mode}",
            uri=True,
            timeout=5.0,
            isolation_level=None,
        )
        connection.execute("PRAGMA foreign_keys = ON")
        return connection
