import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from chaldea_ai.application.accounts import AccountService
from chaldea_ai.application.contracts import ApplicationError, Conflict, NotFound
from chaldea_ai.domain.account import ClassScore, ClassScoreEffect
from chaldea_ai.domain.catalog import Region
from chaldea_ai.domain.evidence import Evidence
from chaldea_ai.infrastructure import database
from chaldea_ai.infrastructure.codec import decode_backup, encode_backup
from chaldea_ai.infrastructure.database import SCHEMA_VERSION, Database
from chaldea_ai.infrastructure.synthetic import (
    DEMO_ESSENCE_ID,
    DEMO_SERVANT_ID,
    DEMO_SNAPSHOT_ID,
    SyntheticCatalogProvider,
)


def test_migrations_are_idempotent_and_reject_foreign_database(
    db: Database, tmp_path: Path
) -> None:
    assert db.installed_version() == db.initialize() == SCHEMA_VERSION
    foreign = Database(tmp_path / "foreign.sqlite3")
    with closing(sqlite3.connect(foreign.path)) as connection, connection:
        connection.execute("CREATE TABLE unrelated (id INTEGER)")
    with pytest.raises(ApplicationError, match="Incompatible"):
        foreign.initialize()
    with closing(sqlite3.connect(foreign.path)) as connection:
        assert connection.execute("PRAGMA user_version").fetchone() == (0,)
        assert connection.execute("SELECT name FROM sqlite_schema").fetchall() == [("unrelated",)]


def test_failed_migration_does_not_leave_partial_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "migrations"
    directory.mkdir()
    (directory / "bad.sql").write_text("CREATE TABLE temporary_probe (id INTEGER);\nFAIL;\n")
    monkeypatch.setattr(database, "files", lambda _package: tmp_path)
    monkeypatch.setattr(database, "_MIGRATIONS", ("bad.sql",))
    db = Database(tmp_path / "failed.sqlite3")
    with pytest.raises(sqlite3.OperationalError):
        db.initialize()
    assert db.installed_version() == 0


def test_upgrade_applies_pending_migration_and_preserves_existing_account(
    db: Database, accounts: AccountService, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = accounts.create("Synthetic Master", Region.JP)
    directory = tmp_path / "migrations"
    directory.mkdir()
    (directory / "next.sql").write_text("CREATE TABLE new_context (id INTEGER PRIMARY KEY);\n")
    monkeypatch.setattr(database, "files", lambda _package: tmp_path)
    monkeypatch.setattr(database, "_MIGRATIONS", (*database._MIGRATIONS, "next.sql"))
    monkeypatch.setattr(database, "SCHEMA_VERSION", SCHEMA_VERSION + 1)
    assert db.initialize() == SCHEMA_VERSION + 1
    assert accounts.get(profile.id).profile == profile
    with closing(sqlite3.connect(db.path)) as connection:
        assert connection.execute("SELECT * FROM new_context").fetchall() == []


def test_phase_zero_database_upgrades_without_losing_owned_items(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = Database(tmp_path / "phase-zero.sqlite3")
    service = AccountService(db.transaction)
    with monkeypatch.context() as phase_zero:
        phase_zero.setattr(database, "_MIGRATIONS", ("0001_initial.sql",))
        phase_zero.setattr(database, "SCHEMA_VERSION", 1)
        db.initialize()
        service.load_catalog(SyntheticCatalogProvider(), Region.NA)
        profile = service.create("Synthetic Museum", Region.NA)
        owned = service.add_servant(profile.id, DEMO_SERVANT_ID, DEMO_SNAPSHOT_ID)

    assert db.initialize() == SCHEMA_VERSION
    assert service.get(profile.id).servants == (owned,)
    with closing(sqlite3.connect(db.path)) as connection:
        assert connection.execute("SELECT count(*) FROM scan_sessions").fetchone() == (0,)


def test_write_rolls_back_and_owned_items_cannot_cross_accounts(
    accounts: AccountService, db: Database
) -> None:
    accounts.load_catalog(SyntheticCatalogProvider(), Region.NA)
    na = accounts.create("Synthetic NA Master", Region.NA)
    jp = accounts.create("Synthetic JP Master", Region.JP)
    servant = accounts.add_servant(na.id, DEMO_SERVANT_ID, DEMO_SNAPSHOT_ID)
    with pytest.raises(Conflict), db.transaction(True) as repos:
        repos.accounts.put_class_score(jp.id, ClassScore("synthetic"))
        repos.accounts.add_owned(jp.id, replace(servant, id=jp.id))
    with pytest.raises(NotFound):
        accounts.set_servant_level(jp.id, servant.id, 20)
    assert accounts.get(jp.id).class_scores == ()
    assert accounts.get(na.id).servants == (servant,)


def test_backup_round_trip_preserves_duplicates_scores_and_provenance(
    accounts: AccountService, instant: datetime, tmp_path: Path
) -> None:
    accounts.load_catalog(SyntheticCatalogProvider(), Region.NA)
    profile = accounts.create("Synthetic Master", Region.NA)
    first = accounts.add_servant(
        profile.id, DEMO_SERVANT_ID, DEMO_SNAPSHOT_ID, level=10, unknown_append_ids=("append-demo",)
    )
    second = accounts.add_servant(profile.id, DEMO_SERVANT_ID, DEMO_SNAPSHOT_ID, level=5)
    for _ in range(2):
        accounts.add_craft_essence(profile.id, DEMO_ESSENCE_ID, DEMO_SNAPSHOT_ID, level=2)
    score = ClassScore(
        "synthetic-a",
        (
            ClassScoreEffect("known", "percent", Evidence.confirmed(Decimal("0.0"), instant)),
            ClassScoreEffect("unknown", "percent"),
        ),
    )
    accounts.register_class_score(profile.id, ClassScore("synthetic-a"))
    accounts.register_class_score(profile.id, ClassScore("synthetic-b"))
    accounts.register_class_score(profile.id, score)
    updated = accounts.set_servant_level(profile.id, first.id, 20)
    original = accounts.export(profile.id)
    assert original.account.servants == (updated, second)
    assert original.account.class_scores == (score, ClassScore("synthetic-b"))
    assert len({ce.id for ce in original.account.craft_essences}) == 2

    content = encode_backup(original)
    assert decode_backup(content) == original
    target = Database(tmp_path / "restored.sqlite3")
    target.initialize()
    restored = AccountService(target.transaction)
    assert restored.restore(decode_backup(content)) == profile
    assert restored.restore(original) == profile
    assert restored.export(profile.id) == original
    with pytest.raises(Conflict, match="different data"):
        restored.restore(
            replace(
                original,
                account=replace(
                    original.account,
                    profile=replace(profile, display_name="Changed"),
                ),
            )
        )
    assert restored.export(profile.id) == original


def test_restore_rolls_back_catalog_writes_when_owned_id_conflicts(
    accounts: AccountService,
) -> None:
    release = accounts.load_catalog(SyntheticCatalogProvider(), Region.NA)
    first = accounts.create("Synthetic First", Region.NA)
    second = accounts.create("Synthetic Second", Region.NA)
    accounts.add_servant(first.id, DEMO_SERVANT_ID, DEMO_SNAPSHOT_ID)
    backup = accounts.export(first.id)
    revision = replace(release.snapshot, snapshot_id="synthetic-new")
    source_entry = backup.catalog[0].entries[0]
    entry = replace(
        source_entry, reference=replace(source_entry.reference, snapshot_id="synthetic-new")
    )
    servant = replace(backup.account.servants[0], reference=entry.reference)
    # Use a new account ID and an existing owned ID to fail after the catalog insert.
    imported = replace(
        backup,
        account=replace(backup.account, profile=replace(second, id=uuid4()), servants=(servant,)),
        catalog=(replace(backup.catalog[0], snapshot=revision, entries=(entry,)),),
    )
    with pytest.raises(Conflict, match="constraint"):
        accounts.restore(imported)
    with pytest.raises(NotFound, match="was not found"):
        accounts.get(imported.account.profile.id)
    with pytest.raises(NotFound, match="synthetic-new"):
        accounts.add_servant(second.id, DEMO_SERVANT_ID, revision.snapshot_id)
    assert accounts.export(first.id) == backup


@pytest.mark.parametrize("version", [None, True, 2, "1"])
def test_backup_rejects_invalid_or_unsupported_version(version: object) -> None:
    with pytest.raises(ApplicationError, match="schema version"):
        decode_backup(json.dumps({"schema_version": version}).encode())
