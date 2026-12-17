import hashlib
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from chaldea_ai.application.contracts import ApplicationError, Conflict, NotFound
from chaldea_ai.domain.catalog import Region

_APPLICATION_ID = 0x43484141
_VERSION = 1
_DDL = (
    """CREATE TABLE archive_manifest (
        region TEXT NOT NULL CHECK (region IN ('NA', 'JP')),
        batch_key TEXT NOT NULL,
        body BLOB NOT NULL,
        digest TEXT NOT NULL,
        PRIMARY KEY (region, batch_key)
    )""",
    """CREATE TABLE archive_payload (
        digest TEXT PRIMARY KEY NOT NULL,
        body BLOB NOT NULL
    )""",
    """CREATE TABLE archive_link (
        region TEXT NOT NULL,
        batch_key TEXT NOT NULL,
        family TEXT NOT NULL,
        digest TEXT NOT NULL REFERENCES archive_payload(digest),
        PRIMARY KEY (region, batch_key, family),
        FOREIGN KEY (region, batch_key) REFERENCES archive_manifest(region, batch_key)
    )""",
)


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


@dataclass(frozen=True, slots=True)
class ArchivedSource:
    family: str
    url: str
    sha256: str
    source_id: str | None


@dataclass(frozen=True, slots=True)
class ArchiveManifest:
    region: Region
    key: str
    revision: str
    provider_timestamp: int
    retrieved_at: datetime
    sources: tuple[ArchivedSource, ...]
    schema_version: int = 1
    normalization_version: int = 1


_manifest = TypeAdapter(ArchiveManifest)


@dataclass(frozen=True, slots=True)
class ArchiveBatch:
    manifest: ArchiveManifest
    responses: Mapping[str, bytes]

    def payload(self, family: str, url: str) -> bytes:
        source = next((item for item in self.manifest.sources if item.family == family), None)
        if source is None or source.url != url:
            raise ApplicationError(f"The archive is missing the expected {family} source.")
        return self.responses[family]


@dataclass(frozen=True, slots=True)
class ArchiveCheck:
    manifests: int
    responses: int
    unique_payloads: int
    payload_bytes: int


def build_batch(
    region: Region,
    key: str,
    revision: str,
    provider_timestamp: int,
    retrieved_at: datetime,
    responses: Mapping[str, tuple[str, str | None, bytes]],
) -> ArchiveBatch:
    sources = tuple(
        ArchivedSource(family, url, _digest(body), source_id)
        for family, (url, source_id, body) in sorted(responses.items())
    )
    return ArchiveBatch(
        ArchiveManifest(region, key, revision, provider_timestamp, retrieved_at, sources),
        {family: body for family, (_, _, body) in responses.items()},
    )


class AtlasArchive:
    """Local content-addressed storage for complete Atlas retrieval batches."""

    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def _open(self, write: bool) -> Iterator[sqlite3.Connection]:
        if write:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        elif not self.path.is_file():
            raise NotFound("No Atlas archive exists for this database.")
        mode = "rwc" if write else "ro"
        try:
            with (
                closing(
                    sqlite3.connect(
                        f"{self.path.resolve().as_uri()}?mode={mode}",
                        uri=True,
                        isolation_level=None,
                        timeout=5,
                    )
                ) as db,
                db,
            ):
                db.execute("PRAGMA foreign_keys = ON")
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                application_id = db.execute("PRAGMA application_id").fetchone()[0]
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if (
                    write
                    and application_id == version == 0
                    and not db.execute(
                        "SELECT 1 FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' LIMIT 1"
                    ).fetchone()
                ):
                    for statement in _DDL:
                        db.execute(statement)
                    db.execute(f"PRAGMA application_id = {_APPLICATION_ID}")
                    db.execute(f"PRAGMA user_version = {_VERSION}")
                elif (application_id, version) != (_APPLICATION_ID, _VERSION):
                    raise ApplicationError("Incompatible Atlas archive database.")
                yield db
        except (sqlite3.Error, ValidationError) as exc:
            raise ApplicationError("Atlas archive could not be read or written safely.") from exc

    def save(
        self,
        region: Region,
        key: str,
        revision: str,
        provider_timestamp: int,
        retrieved_at: datetime,
        responses: Mapping[str, tuple[str, str | None, bytes]],
    ) -> ArchiveManifest:
        manifest = build_batch(
            region, key, revision, provider_timestamp, retrieved_at, responses
        ).manifest
        content = _manifest.dump_json(manifest)
        with self._open(True) as db:
            if db.execute(
                "SELECT 1 FROM archive_manifest WHERE region = ? AND batch_key = ?", (region, key)
            ).fetchone():
                previous = self._get(db, region, key).manifest
                if previous != replace(manifest, retrieved_at=previous.retrieved_at):
                    raise Conflict(f"Atlas archive key {key} already refers to different evidence.")
                return previous
            db.execute(
                "INSERT INTO archive_manifest VALUES (?, ?, ?, ?)",
                (region, key, content, _digest(content)),
            )
            for source in manifest.sources:
                body = responses[source.family][2]
                db.execute(
                    "INSERT OR IGNORE INTO archive_payload VALUES (?, ?)", (source.sha256, body)
                )
                stored = db.execute(
                    "SELECT body FROM archive_payload WHERE digest = ?", (source.sha256,)
                ).fetchone()[0]
                if stored != body:
                    raise ApplicationError("Atlas archive payload integrity check failed.")
                db.execute(
                    "INSERT INTO archive_link VALUES (?, ?, ?, ?)",
                    (region, key, source.family, source.sha256),
                )
        return manifest

    def get(self, region: Region, key: str) -> ArchiveBatch:
        with self._open(False) as db:
            return self._get(db, region, key)

    def keys(self, region: Region, prefix: str) -> tuple[str, ...]:
        if not self.path.is_file():
            return ()
        with self._open(False) as db:
            return tuple(
                row[0]
                for row in db.execute(
                    """SELECT batch_key FROM archive_manifest
                       WHERE region = ? AND substr(batch_key, 1, ?) = ?
                       ORDER BY batch_key DESC""",
                    (region, len(prefix), prefix),
                )
            )

    def _get(self, db: sqlite3.Connection, region: Region, key: str) -> ArchiveBatch:
        row = db.execute(
            "SELECT body, digest FROM archive_manifest WHERE region = ? AND batch_key = ?",
            (region, key),
        ).fetchone()
        if row is None:
            raise NotFound(f"Atlas archive has no batch for {region}/{key}.")
        content, digest = row
        if _digest(content) != digest:
            raise ApplicationError(f"Atlas archive manifest hash mismatch for {region}/{key}.")
        manifest = _manifest.validate_json(content, strict=True)
        if (
            manifest.region,
            manifest.key,
            manifest.schema_version,
            manifest.normalization_version,
        ) != (region, key, 1, 1):
            raise ApplicationError("Atlas archive manifest identity or version mismatch.")
        responses = {}
        for family, sha, body in db.execute(
            """SELECT link.family, link.digest, payload.body FROM archive_link AS link
               JOIN archive_payload AS payload ON link.digest = payload.digest
               WHERE link.region = ? AND link.batch_key = ?""",
            (region, key),
        ):
            if _digest(body) != sha:
                raise ApplicationError(
                    f"Atlas archive payload hash mismatch for {region}/{key}/{family}."
                )
            responses[family] = (sha, body)
        if {family: sha for family, (sha, _) in responses.items()} != {
            source.family: source.sha256 for source in manifest.sources
        }:
            raise ApplicationError(f"Atlas archive response set mismatch for {region}/{key}.")
        return ArchiveBatch(manifest, {family: body for family, (_, body) in responses.items()})

    def verify(self) -> ArchiveCheck:
        with self._open(False) as db:
            if (
                db.execute("PRAGMA quick_check").fetchall() != [("ok",)]
                or db.execute("PRAGMA foreign_key_check").fetchone()
            ):
                raise ApplicationError("Atlas archive SQLite integrity check failed.")
            manifests = responses = 0
            for region, key in db.execute("SELECT region, batch_key FROM archive_manifest"):
                batch = self._get(db, Region(region), key)
                manifests += 1
                responses += len(batch.responses)
            unique, size = db.execute(
                "SELECT count(*), coalesce(sum(length(body)), 0) FROM archive_payload"
            ).fetchone()
            unreferenced = db.execute(
                """SELECT 1 FROM archive_payload AS payload WHERE NOT EXISTS
                   (SELECT 1 FROM archive_link AS link WHERE link.digest = payload.digest)
                   LIMIT 1"""
            ).fetchone()
            if unreferenced:
                raise ApplicationError("Atlas archive contains an unreferenced payload.")
            return ArchiveCheck(manifests, responses, unique, size)
