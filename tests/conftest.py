from datetime import UTC, datetime
from pathlib import Path

import pytest

from chaldea_ai.application.accounts import AccountService
from chaldea_ai.infrastructure.database import Database


@pytest.fixture
def instant() -> datetime:
    return datetime(2026, 1, 2, tzinfo=UTC)


@pytest.fixture
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "account.sqlite3")
    database.initialize()
    return database


@pytest.fixture
def accounts(db: Database, instant: datetime) -> AccountService:
    return AccountService(db.transaction, clock=lambda: instant)
