import sqlite3
from dataclasses import replace
from uuid import UUID

from pydantic import TypeAdapter

from chaldea_ai.application.contracts import Conflict, NotFound
from chaldea_ai.domain.account import (
    Account,
    ClassScore,
    MasterProfile,
    OwnedCraftEssence,
    OwnedServant,
)
from chaldea_ai.domain.catalog import (
    CatalogEntry,
    CatalogKind,
    CatalogReference,
    CatalogSnapshot,
    Region,
)
from chaldea_ai.domain.scanner import LevelScan

_profile = TypeAdapter(MasterProfile)
_servant = TypeAdapter(OwnedServant)
_essence = TypeAdapter(OwnedCraftEssence)
_class_score = TypeAdapter(ClassScore)
_snapshot = TypeAdapter(CatalogSnapshot)
_entry = TypeAdapter(CatalogEntry)
_scan = TypeAdapter(LevelScan)


def _catalog_key(reference: CatalogReference) -> tuple[str, str, str, str]:
    return reference.region, reference.snapshot_id, reference.kind, reference.catalog_id


class SQLiteCatalogRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._db = connection

    def put_snapshot(self, snapshot: CatalogSnapshot) -> None:
        key = (snapshot.region, snapshot.snapshot_id)
        inserted = self._db.execute(
            """INSERT INTO catalog_snapshots (region, snapshot_id, metadata) VALUES (?, ?, ?)
               ON CONFLICT (region, snapshot_id) DO NOTHING""",
            (*key, _snapshot.dump_json(snapshot).decode()),
        )
        if not inserted.rowcount:
            stored = self.get_snapshot(*key)
            if stored != replace(snapshot, retrieved_at=stored.retrieved_at):
                raise Conflict(
                    f"Snapshot {key[0]}/{key[1]} already exists with different metadata."
                )

    def put_entry(self, entry: CatalogEntry) -> None:
        inserted = self._db.execute(
            """INSERT INTO catalog_entries (region, snapshot_id, kind, catalog_id, definition)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT (region, snapshot_id, kind, catalog_id) DO NOTHING""",
            (*_catalog_key(entry.reference), _entry.dump_json(entry).decode()),
        )
        if not inserted.rowcount and self.get_entry(entry.reference) != entry:
            raise Conflict(f"Catalog entry {entry.reference} already exists with different data.")

    def get_snapshot(self, region: Region, snapshot_id: str) -> CatalogSnapshot:
        row = self._db.execute(
            "SELECT metadata FROM catalog_snapshots WHERE region = ? AND snapshot_id = ?",
            (region, snapshot_id),
        ).fetchone()
        if row is None:
            raise NotFound(f"Catalog snapshot {region}/{snapshot_id} was not found.")
        return _snapshot.validate_json(row[0], strict=True)

    def get_entry(self, reference: CatalogReference) -> CatalogEntry:
        row = self._db.execute(
            """SELECT definition FROM catalog_entries
               WHERE region = ? AND snapshot_id = ? AND kind = ? AND catalog_id = ?""",
            _catalog_key(reference),
        ).fetchone()
        if row is None:
            raise NotFound(
                f"{reference.kind} {reference.catalog_id} was not found in "
                f"{reference.region}/{reference.snapshot_id}."
            )
        return _entry.validate_json(row[0], strict=True)

    def list_snapshots(self, region: Region) -> tuple[CatalogSnapshot, ...]:
        return tuple(
            _snapshot.validate_json(payload, strict=True)
            for (payload,) in self._db.execute(
                "SELECT metadata FROM catalog_snapshots WHERE region = ? ORDER BY rowid",
                (region,),
            )
        )

    def list_entries(self, region: Region, snapshot_id: str) -> tuple[CatalogEntry, ...]:
        return tuple(
            _entry.validate_json(payload, strict=True)
            for (payload,) in self._db.execute(
                """SELECT definition FROM catalog_entries WHERE region = ? AND snapshot_id = ?
                   ORDER BY kind, catalog_id""",
                (region, snapshot_id),
            )
        )


class SQLiteAccountRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._db = connection

    def add(self, account: Account) -> None:
        profile = account.profile
        self._db.execute(
            "INSERT INTO accounts (id, region, profile) VALUES (?, ?, ?)",
            (str(profile.id), profile.region, _profile.dump_json(profile).decode()),
        )
        for item in account.owned:
            self.add_owned(profile.id, item)
        for score in account.class_scores:
            self.put_class_score(profile.id, score)

    def get(self, account_id: UUID) -> Account:
        profile = self._get_profile(account_id)
        servants: list[OwnedServant] = []
        essences: list[OwnedCraftEssence] = []
        for kind, progress in self._db.execute(
            "SELECT kind, progress FROM owned_items WHERE account_id = ? ORDER BY rowid",
            (str(account_id),),
        ):
            if kind == "servant":
                servants.append(_servant.validate_json(progress, strict=True))
            else:
                essences.append(_essence.validate_json(progress, strict=True))
        scores = tuple(
            _class_score.validate_json(payload, strict=True)
            for (payload,) in self._db.execute(
                "SELECT effects FROM class_scores WHERE account_id = ? ORDER BY rowid",
                (str(account_id),),
            )
        )
        return Account(profile, tuple(servants), tuple(essences), scores)

    def _get_profile(self, account_id: UUID) -> MasterProfile:
        row = self._db.execute(
            "SELECT profile FROM accounts WHERE id = ?", (str(account_id),)
        ).fetchone()
        if row is None:
            raise NotFound(f"Account {account_id} was not found.")
        return _profile.validate_json(row[0], strict=True)

    def list_profiles(self) -> tuple[MasterProfile, ...]:
        return tuple(
            _profile.validate_json(payload, strict=True)
            for (payload,) in self._db.execute("SELECT profile FROM accounts ORDER BY rowid")
        )

    def add_owned(self, account_id: UUID, item: OwnedServant | OwnedCraftEssence) -> None:
        if isinstance(item, OwnedServant):
            progress = _servant.dump_json(item).decode()
        else:
            progress = _essence.dump_json(item).decode()
        self._db.execute(
            """INSERT INTO owned_items (id, account_id, region, snapshot_id, kind, catalog_id,
                                        progress) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (str(item.id), str(account_id), *_catalog_key(item.reference), progress),
        )

    def update_servant(self, account_id: UUID, servant: OwnedServant) -> None:
        self._update_owned(account_id, servant, _servant.dump_json(servant))

    def update_essence(self, account_id: UUID, essence: OwnedCraftEssence) -> None:
        self._update_owned(account_id, essence, _essence.dump_json(essence))

    def remove_owned(self, account_id: UUID, owned_id: UUID, kind: CatalogKind) -> None:
        changed = self._db.execute(
            "DELETE FROM owned_items WHERE account_id = ? AND id = ? AND kind = ?",
            (str(account_id), str(owned_id), kind),
        )
        if changed.rowcount != 1:
            raise NotFound("Owned copy not found in this account.")

    def _update_owned(
        self, account_id: UUID, item: OwnedServant | OwnedCraftEssence, progress: bytes
    ) -> None:
        updated = self._db.execute(
            """UPDATE owned_items SET progress = ?
               WHERE id = ? AND account_id = ? AND region = ? AND snapshot_id = ?
                 AND kind = ? AND catalog_id = ?""",
            (
                progress.decode(),
                str(item.id),
                str(account_id),
                *_catalog_key(item.reference),
            ),
        )
        if not updated.rowcount:
            raise NotFound(f"Owned item {item.id} was not found in this account.")

    def update_profile(self, profile: MasterProfile) -> None:
        updated = self._db.execute(
            "UPDATE accounts SET profile = ? WHERE id = ? AND region = ?",
            (_profile.dump_json(profile).decode(), str(profile.id), profile.region),
        )
        if not updated.rowcount:
            raise NotFound(f"Account {profile.id} was not found in region {profile.region}.")

    def put_class_score(self, account_id: UUID, score: ClassScore) -> None:
        self._get_profile(account_id)
        self._db.execute(
            """INSERT INTO class_scores (account_id, class_id, effects) VALUES (?, ?, ?)
               ON CONFLICT (account_id, class_id) DO UPDATE SET effects = excluded.effects""",
            (str(account_id), score.class_id, _class_score.dump_json(score).decode()),
        )


class SQLiteScanRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._db = connection

    def add(self, scan: LevelScan) -> None:
        self._db.execute(
            "INSERT INTO scan_sessions (id, account_id, servant_id, payload) VALUES (?, ?, ?, ?)",
            (
                str(scan.id),
                str(scan.account_id),
                str(scan.servant_id),
                _scan.dump_json(scan).decode(),
            ),
        )

    def get(self, account_id: UUID, scan_id: UUID) -> LevelScan:
        row = self._db.execute(
            "SELECT payload FROM scan_sessions WHERE id = ? AND account_id = ?",
            (str(scan_id), str(account_id)),
        ).fetchone()
        if row is None:
            raise NotFound(f"Scan {scan_id} was not found in this account.")
        return _scan.validate_json(row[0], strict=True)

    def pending_count(self, account_id: UUID) -> int:
        row = self._db.execute(
            """SELECT count(*) FROM scan_sessions
               WHERE account_id = ? AND json_extract(payload, '$.state') = 'pending'""",
            (str(account_id),),
        ).fetchone()
        return int(row[0])

    def update_review(self, scan: LevelScan) -> None:
        updated = self._db.execute(
            """UPDATE scan_sessions SET payload = ?
               WHERE id = ? AND account_id = ? AND servant_id = ?""",
            (
                _scan.dump_json(scan).decode(),
                str(scan.id),
                str(scan.account_id),
                str(scan.servant_id),
            ),
        )
        if not updated.rowcount:
            raise NotFound(f"Scan {scan.id} was not found in this account.")
