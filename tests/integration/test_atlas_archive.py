import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from chaldea_ai.application.contracts import ApplicationError, NotFound
from chaldea_ai.domain.catalog import Region
from chaldea_ai.infrastructure.atlas import AtlasCatalogProvider
from chaldea_ai.infrastructure.atlas_archive import AtlasArchive


def test_catalog_replays_offline_and_preserves_original_payload(tmp_path: Path) -> None:
    info = b'{"NA":{"hash":"na-one","timestamp":1},"JP":{"hash":"jp-one","timestamp":2}}'
    entries = b'[ {"id":1,"name":"Synthetic entity","collectionNo":1,"rarity":3} ]'

    def fetch(path: str) -> bytes:
        return info if path == "/info" else entries

    def offline(path: str) -> bytes:
        pytest.fail(f"Unexpected request for {path}")

    archive = AtlasArchive(tmp_path / "atlas.sqlite3")
    live = AtlasCatalogProvider(fetch, archive=archive)
    release = live.load(Region.NA)
    assert live.load(Region.NA) == release
    reusable = AtlasCatalogProvider(offline, archive=archive)
    assert reusable.load_archived(Region.NA, release.snapshot.snapshot_id) == release
    with pytest.raises(NotFound):
        reusable.load_archived(Region.JP, release.snapshot.snapshot_id)
    batch = archive.get(Region.NA, f"catalog/{release.snapshot.snapshot_id}")
    assert batch.responses["servants"] == entries
    assert batch.manifest.revision == "na-one"
    assert (batch.manifest.schema_version, batch.manifest.normalization_version) == (1, 1)
    check = archive.verify()
    assert (check.manifests, check.responses, check.unique_payloads) == (1, 4, 2)
    assert check.payload_bytes == len(info) + len(entries)


def test_detect_corrupted_archived_bytes_without_fallback(tmp_path: Path) -> None:
    def fetch(path: str) -> bytes:
        if path == "/info":
            return b'{"NA":{"hash":"na-one","timestamp":1}}'
        return b'[{"id":1,"name":"Synthetic entity","collectionNo":1,"rarity":3}]'

    archive = AtlasArchive(tmp_path / "atlas.sqlite3")
    provider = AtlasCatalogProvider(fetch, archive=archive)
    release = provider.load(Region.NA)
    with closing(sqlite3.connect(archive.path)) as db, db:
        db.execute("UPDATE archive_payload SET body = ?", (b"damaged",))
    with pytest.raises(ApplicationError, match="hash mismatch"):
        archive.verify()
    with pytest.raises(ApplicationError, match="hash mismatch"):
        provider.load_archived(Region.NA, release.snapshot.snapshot_id)


def test_unstable_revision_has_no_archive_commit(tmp_path: Path) -> None:
    fetch_count = 0

    def fetch(path: str) -> bytes:
        nonlocal fetch_count
        if path == "/info":
            fetch_count += 1
            return json.dumps({"NA": {"hash": str(fetch_count), "timestamp": fetch_count}}).encode()
        return b'[{"id":1,"name":"Synthetic entity","collectionNo":1,"rarity":3}]'

    archive = AtlasArchive(tmp_path / "atlas.sqlite3")
    with pytest.raises(ApplicationError, match="changed revision"):
        AtlasCatalogProvider(fetch, archive=archive).load(Region.NA)
    assert not archive.path.exists()
