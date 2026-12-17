import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from urllib.request import Request, urlopen

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from chaldea_ai.application.contracts import ApplicationError, CatalogRelease, NotFound
from chaldea_ai.application.planning import InputScope, PlanningData
from chaldea_ai.domain.catalog import (
    CatalogEntry,
    CatalogKind,
    CatalogReference,
    CatalogSnapshot,
    Region,
)
from chaldea_ai.domain.game_data import (
    EssenceFacts,
    MaterialFacts,
    QuestFacts,
    RegionalRules,
    ServantFacts,
    SourceEvidence,
)
from chaldea_ai.domain.progression import Material, Upgrade
from chaldea_ai.infrastructure import atlas_shapes
from chaldea_ai.infrastructure.atlas_archive import (
    ArchiveBatch,
    ArchiveManifest,
    AtlasArchive,
    build_batch,
)

_BASE = "https://api.atlasacademy.io"
_SOURCE = "atlas-academy"
_MAX_BYTES = 20_000_000
type Sources = Mapping[str, tuple[str, str | None]]
type Responses = dict[str, tuple[str, str | None, bytes]]


class _ExportRow(BaseModel):
    model_config = ConfigDict(strict=True)
    id: int
    name: str
    collectionNo: int
    rarity: int
    className: str | None = None


class _Revision(BaseModel):
    model_config = ConfigDict(strict=True)
    hash: str
    timestamp: int


class _Item(BaseModel):
    model_config = ConfigDict(strict=True)
    id: int
    name: str


class _CostItem(BaseModel):
    model_config = ConfigDict(strict=True)
    item: _Item
    amount: int = Field(gt=0)


class _Cost(BaseModel):
    model_config = ConfigDict(strict=True)
    items: list[_CostItem]
    qp: int = Field(ge=0)


class _SkillSlot(BaseModel):
    model_config = ConfigDict(strict=True)
    num: int


class _AppendSlot(_SkillSlot):
    unlockMaterials: list[_CostItem]


class _ServantCosts(BaseModel):
    model_config = ConfigDict(strict=True)
    id: int
    ascensionMaterials: dict[str, _Cost]
    skillMaterials: dict[str, _Cost]
    appendSkillMaterials: dict[str, _Cost]
    skills: list[_SkillSlot]
    appendPassive: list[_AppendSlot]


_rows = TypeAdapter(list[_ExportRow])
_revisions = TypeAdapter(dict[str, _Revision])


def _fetch(path: str) -> bytes:
    request = Request(
        _BASE + path, headers={"Accept": "application/json", "User-Agent": "CHALDE.AI"}
    )
    try:
        with urlopen(request, timeout=20) as response:
            payload: bytes = response.read(_MAX_BYTES + 1)
    except OSError as exc:
        raise ApplicationError(f"Atlas Academy request failed for {path}.") from exc
    if len(payload) > _MAX_BYTES:
        raise ApplicationError("Atlas Academy export exceeds the supported file size.")
    return payload


class AtlasCatalogProvider:
    def __init__(
        self, fetch: Callable[[str], bytes] = _fetch, *, archive: AtlasArchive | None = None
    ) -> None:
        self._fetch = fetch
        self.archive = archive

    def _stable(
        self,
        region: Region,
        sources: Sources,
        expected: str | None = None,
    ) -> tuple[_Revision, Responses]:
        try:
            before = self._fetch("/info")
            revision = _revisions.validate_json(before)[region]
            if expected is not None and revision.hash != expected:
                raise ApplicationError(
                    "The pinned Atlas revision has changed since the catalog import."
                )
            responses = {
                family: (_BASE + path, source_id, self._fetch(path))
                for family, (path, source_id) in sources.items()
            }
            after = self._fetch("/info")
            if _revisions.validate_json(after)[region] != revision:
                raise ApplicationError(
                    "Atlas Academy changed revision during retrieval. Retry the import."
                )
        except (ValidationError, KeyError) as exc:
            raise ApplicationError(
                "Atlas Academy returned an incompatible region or revision."
            ) from exc
        responses["revision-before"] = (_BASE + "/info", region, before)
        responses["revision-after"] = (_BASE + "/info", region, after)
        return revision, responses

    def _save(
        self,
        region: Region,
        key: str,
        revision: _Revision,
        responses: Responses,
        retrieved_at: datetime,
    ) -> ArchiveManifest | None:
        if self.archive is None:
            return None
        return self.archive.save(
            region, key, revision.hash, revision.timestamp, retrieved_at, responses
        )

    def _read(
        self,
        region: Region,
        key: str,
        sources: Sources,
        expected: str | None = None,
    ) -> ArchiveBatch:
        if self.archive is None:
            raise NotFound("Atlas archival is unavailable in this runtime.")
        batch = self.archive.get(region, key)
        try:
            before = _revisions.validate_json(batch.payload("revision-before", _BASE + "/info"))[
                region
            ]
            after = _revisions.validate_json(batch.payload("revision-after", _BASE + "/info"))[
                region
            ]
        except (ValidationError, KeyError) as exc:
            raise ApplicationError("Archived Atlas revision evidence is invalid.") from exc
        if (
            before != after
            or (before.hash, before.timestamp)
            != (batch.manifest.revision, batch.manifest.provider_timestamp)
            or (expected is not None and before.hash != expected)
        ):
            raise ApplicationError(
                "Archived Atlas revision evidence disagrees with the requested input."
            )
        for family, (path, source_id) in sources.items():
            batch.payload(family, _BASE + path)
            item = next(source for source in batch.manifest.sources if source.family == family)
            if item.source_id != source_id:
                raise ApplicationError(f"Archived Atlas source ID mismatch for {family}.")
        return batch

    @staticmethod
    def _catalog_sources(region: Region) -> Sources:
        prefix = f"/export/{region}"
        return {
            "servants": (f"{prefix}/basic_servant.json", None),
            "craft-essences": (f"{prefix}/basic_equip.json", None),
        }

    def load(self, region: Region) -> CatalogRelease:
        revision, responses = self._stable(region, self._catalog_sources(region))
        release = self._catalog(
            region,
            revision.hash,
            revision.timestamp,
            {family: payload for family, (_, _, payload) in responses.items()},
        )
        snapshot = release.snapshot
        if self.archive is not None:
            try:
                return self.load_archived(region, snapshot.snapshot_id)
            except NotFound:
                pass
        manifest = self._save(
            region, f"catalog/{snapshot.snapshot_id}", revision, responses, snapshot.retrieved_at
        )
        if manifest is None:
            return release
        return replace(release, snapshot=replace(snapshot, retrieved_at=manifest.retrieved_at))

    def load_archived(self, region: Region, snapshot_id: str) -> CatalogRelease:
        batch = self._read(region, f"catalog/{snapshot_id}", self._catalog_sources(region))
        manifest = batch.manifest
        release = self._catalog(
            region, manifest.revision, manifest.provider_timestamp, batch.responses
        )
        if release.snapshot.snapshot_id != snapshot_id:
            raise ApplicationError(
                "Archived Atlas catalog does not reproduce the requested snapshot."
            )
        return replace(
            release, snapshot=replace(release.snapshot, retrieved_at=manifest.retrieved_at)
        )

    def _catalog(
        self,
        region: Region,
        revision: str,
        timestamp: int,
        responses: Mapping[str, bytes],
    ) -> CatalogRelease:
        try:
            servants = _rows.validate_json(responses["servants"])
            essences = _rows.validate_json(responses["craft-essences"])
        except ValidationError as exc:
            raise ApplicationError(
                "Atlas Academy returned an incompatible regional export."
            ) from exc
        return self.normalize(region, revision, timestamp, servants, essences)

    def upgrade_data(
        self,
        reference: CatalogReference,
        snapshot: CatalogSnapshot,
        *,
        offline: bool = False,
    ) -> PlanningData:
        if (
            snapshot.source_id != _SOURCE
            or snapshot.synthetic
            or snapshot.upstream_version is None
            or reference.kind != CatalogKind.SERVANT
            or not reference.catalog_id.isascii()
            or not reference.catalog_id.isdecimal()
            or (reference.region, reference.snapshot_id) != (snapshot.region, snapshot.snapshot_id)
        ):
            raise ApplicationError("Atlas upgrade data requires a pinned Atlas Academy Servant.")
        path = f"/nice/{reference.region}/servant/{reference.catalog_id}"
        sources = {"servant-detail": (path, reference.catalog_id)}
        key = f"servant/{reference.snapshot_id}/{reference.catalog_id}"
        batch, revision, responses = self._evidence(snapshot, key, sources, offline=offline)
        payload = (
            batch.payload("servant-detail", _BASE + path)
            if batch
            else responses["servant-detail"][2]
        )
        result = self._upgrades(reference, snapshot.upstream_version, path, payload)
        if revision is not None:
            self._save(reference.region, key, revision, responses, datetime.now(UTC))
        return result

    def _evidence(
        self,
        snapshot: CatalogSnapshot,
        key: str,
        sources: Sources,
        *,
        offline: bool,
    ) -> tuple[ArchiveBatch | None, _Revision | None, Responses]:
        if snapshot.source_id != _SOURCE or snapshot.synthetic or snapshot.upstream_version is None:
            raise ApplicationError("Atlas evidence requires a pinned Atlas catalog snapshot.")
        try:
            return self._read(snapshot.region, key, sources, snapshot.upstream_version), None, {}
        except NotFound:
            if offline:
                raise
        revision, responses = self._stable(snapshot.region, sources, snapshot.upstream_version)
        if self.archive is not None:
            try:
                catalog = self.archive.get(snapshot.region, f"catalog/{snapshot.snapshot_id}")
            except NotFound:
                # v0.2 snapshots store only the provider hash.
                pass
            else:
                if (catalog.manifest.revision, catalog.manifest.provider_timestamp) != (
                    revision.hash,
                    revision.timestamp,
                ):
                    raise ApplicationError(
                        "The Atlas revision timestamp differs from the pinned catalog."
                    )
        return None, revision, responses

    def _normalized[T](
        self,
        snapshot: CatalogSnapshot,
        key: str,
        sources: Sources,
        normalize: Callable[[ArchiveBatch], T],
        *,
        offline: bool,
    ) -> T:
        batch, revision, responses = self._evidence(snapshot, key, sources, offline=offline)
        if batch is not None:
            return normalize(batch)
        assert revision is not None
        obtained = datetime.now(UTC)
        batch = build_batch(
            snapshot.region, key, revision.hash, revision.timestamp, obtained, responses
        )
        result = normalize(batch)
        self._save(snapshot.region, key, revision, responses, obtained)
        return result

    def rules(self, snapshot: CatalogSnapshot, *, offline: bool = False) -> RegionalRules:
        prefix = f"/export/{snapshot.region}"
        paths = {
            "class-attack": "NiceClassAttackRate.json",
            "class-affinity": "NiceClassRelation.json",
            "attribute-affinity": "NiceAttributeRelation.json",
            "cards": "NiceCard.json",
            "constants": "NiceConstant.json",
        }
        return self._normalized(
            snapshot,
            f"rules/{snapshot.snapshot_id}",
            {family: (f"{prefix}/{name}", None) for family, name in paths.items()},
            lambda batch: atlas_shapes.rules(snapshot, batch),
            offline=offline,
        )

    def servant_facts(
        self,
        snapshot: CatalogSnapshot,
        catalog_id: str,
        *,
        offline: bool = False,
    ) -> ServantFacts:
        if not catalog_id.isascii() or not catalog_id.isdecimal():
            raise ApplicationError("Atlas Servant ID must contain ASCII digits.")
        return self._normalized(
            snapshot,
            f"servant/{snapshot.snapshot_id}/{catalog_id}",
            {"servant-detail": (f"/nice/{snapshot.region}/servant/{catalog_id}", catalog_id)},
            lambda batch: atlas_shapes.servant(catalog_id, batch),
            offline=offline,
        )

    def quest_facts(
        self,
        snapshot: CatalogSnapshot,
        quest_id: int,
        phase: int,
        *,
        offline: bool = False,
    ) -> QuestFacts:
        if quest_id < 1 or phase < 1:
            raise ApplicationError("Atlas quest ID and phase must be positive integers.")
        return self._normalized(
            snapshot,
            f"quest/{snapshot.snapshot_id}/{quest_id}/{phase}",
            {
                "quest-phase": (
                    f"/nice/{snapshot.region}/quest/{quest_id}/{phase}",
                    f"{quest_id}/{phase}",
                )
            },
            lambda batch: atlas_shapes.quest(quest_id, phase, batch),
            offline=offline,
        )

    def essence_facts(
        self,
        snapshot: CatalogSnapshot,
        catalog_id: str,
        *,
        offline: bool = False,
    ) -> EssenceFacts:
        if not catalog_id.isascii() or not catalog_id.isdecimal():
            raise ApplicationError("Atlas Craft Essence ID must contain ASCII digits.")
        return self._normalized(
            snapshot,
            f"essence/{snapshot.snapshot_id}/{catalog_id}",
            {"essence-detail": (f"/nice/{snapshot.region}/equip/{catalog_id}", catalog_id)},
            lambda batch: atlas_shapes.essence(catalog_id, batch),
            offline=offline,
        )

    def materials(
        self,
        snapshot: CatalogSnapshot,
        *,
        offline: bool = False,
    ) -> tuple[tuple[MaterialFacts, ...], SourceEvidence]:
        return self._normalized(
            snapshot,
            f"materials/{snapshot.snapshot_id}",
            {"materials": (f"/export/{snapshot.region}/nice_item.json", None)},
            lambda batch: (atlas_shapes.materials(batch), atlas_shapes.source(batch, "materials")),
            offline=offline,
        )

    @staticmethod
    def _upgrades(
        reference: CatalogReference,
        revision: str,
        path: str,
        payload: bytes,
    ) -> PlanningData:
        try:
            data = _ServantCosts.model_validate_json(payload)
        except ValidationError as exc:
            raise ApplicationError(
                "Atlas Academy returned incompatible Servant upgrade data."
            ) from exc
        if str(data.id) != reference.catalog_id:
            raise ApplicationError("Atlas Academy returned an unexpected Servant.")
        source = f"{_BASE}{path}#revision={revision}"
        tracks = {"ascension": data.ascensionMaterials}
        tracks.update(
            {f"skill:{skill.num}": data.skillMaterials for skill in data.skills if skill.num > 0}
        )
        tracks.update(
            {f"append:{slot.num}": data.appendSkillMaterials for slot in data.appendPassive}
        )
        upgrades = [
            Upgrade(
                reference.catalog_id, track, int(level), _materials(cost.items, cost.qp), source
            )
            for track, costs in tracks.items()
            for level, cost in costs.items()
            if level.isascii() and level.isdecimal()
        ]
        upgrades.extend(
            Upgrade(
                reference.catalog_id,
                f"append:{slot.num}",
                0,
                _materials(slot.unlockMaterials),
                source,
            )
            for slot in data.appendPassive
            if slot.unlockMaterials
        )
        return PlanningData(
            1, reference.region, reference.snapshot_id, source, InputScope.ATLAS, tuple(upgrades)
        )

    @staticmethod
    def normalize(
        region: Region,
        revision: str,
        timestamp: int,
        servants: list[_ExportRow],
        essences: list[_ExportRow],
    ) -> CatalogRelease:
        if not revision.strip() or not servants or not essences:
            raise ApplicationError("Atlas Academy returned an empty catalog or revision.")
        categories = (
            (CatalogKind.SERVANT, "basic_servant.json", sorted(servants, key=lambda row: row.id)),
            (
                CatalogKind.CRAFT_ESSENCE,
                "basic_equip.json",
                sorted(essences, key=lambda row: row.id),
            ),
        )
        normalized = [(kind, [row.model_dump() for row in rows]) for kind, _, rows in categories]
        fingerprint = hashlib.sha256(
            json.dumps((region, revision, timestamp, normalized), sort_keys=True).encode()
        ).hexdigest()
        snapshot_id = f"atlas-v1-{fingerprint}"
        snapshot = CatalogSnapshot(
            region, snapshot_id, _SOURCE, datetime.now(UTC), 1, False, revision
        )
        entries = tuple(
            CatalogEntry(
                CatalogReference(region, snapshot_id, kind, str(row.id)),
                row.name,
                f"{_BASE}/export/{region}/{filename}#id={row.id}",
                collection_number=row.collectionNo,
                rarity=row.rarity,
                class_name=row.className,
            )
            for kind, filename, rows in categories
            for row in rows
        )
        return CatalogRelease(snapshot, entries)


def _materials(items: list[_CostItem], qp: int = 0) -> tuple[Material, ...]:
    result = [
        Material(f"atlas-item:{entry.item.id}", entry.amount, entry.item.name) for entry in items
    ]
    if qp:
        result.append(Material("qp", qp, "QP"))
    return tuple(result)
