"""Install the Advanced Quest datasets on disk and validate matches by phase digest."""

import json
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Any, Literal

import httpx
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from chaldea_ai.application.contracts import ApplicationError, Conflict
from chaldea_ai.domain.quest_replay import STANDARD_BATTLE_RULES, BattleRules, Opponent
from chaldea_ai.domain.quest_tactics import QuestEntry, ReviewedQuestPhase
from chaldea_ai.infrastructure.advanced_quest_manifest import (
    ClassTable,
    Manifest,
    PhaseRecord,
    Provider,
)
from chaldea_ai.infrastructure.atlas_exports import ATLAS, AtlasExports, export_url

_LIMIT = 8 * 1024 * 1024
_MAX_PHASES = 256
_AFFINITIES = ("base_affinities", "outgoing_overrides", "incoming_overrides")
type QuestKey = tuple[int, int]
type Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


@dataclass(frozen=True, slots=True)
class ReplayProfile:
    phase: ReviewedQuestPhase
    opponents: tuple[Opponent, ...]
    rules: BattleRules = STANDARD_BATTLE_RULES


class ProfileRow(BaseModel):
    quest: int = Field(gt=0)
    phase: int = Field(gt=0)
    phase_digest: Digest
    profile: dict[str, Any]


class ProfileFile(BaseModel):
    version: Literal[1]
    region: Literal["NA"]
    profiles: tuple[ProfileRow, ...] = Field(max_length=_MAX_PHASES)


@dataclass(frozen=True, slots=True)
class QuestDataStatus:
    location: Path
    revision: str | None
    structural_phases: int
    playable_phases: int
    unmatched_profiles: int


_PROFILE = TypeAdapter(ReplayProfile)


def _decode_profile(document: ProfileRow) -> ReplayProfile:
    phase = dict(document.profile["phase"])
    for name in _AFFINITIES:
        phase[name] = {tuple(key.split(",")): rate for key, rate in phase[name].items()}
    return _PROFILE.validate_python({**document.profile, "phase": phase})


def _read(path: Path) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(_LIMIT + 1)
    if len(data) > _LIMIT:
        raise ApplicationError("The Advanced Quest file is too large.")
    return data


def _parse_manifest(raw: bytes) -> Manifest:
    try:
        document = Manifest.model_validate_json(raw)
    except ValidationError as exc:
        raise ApplicationError("Invalid NA Advanced Quest manifest.") from exc
    keys = {(phase.quest, phase.phase) for phase in document.phases}
    if len(keys) != len(document.phases) or not 1 <= len(keys) <= _MAX_PHASES:
        raise ApplicationError("The Advanced Quest manifest must contain unique phases.")
    return document


def _parse_profiles(raw: bytes) -> dict[QuestKey, tuple[str, ReplayProfile]]:
    try:
        document = ProfileFile.model_validate_json(raw)
        profiles = {
            (row.quest, row.phase): (row.phase_digest, _decode_profile(row))
            for row in document.profiles
        }
    except (ValidationError, TypeError, ValueError, KeyError, AttributeError) as exc:
        raise ApplicationError("Invalid local Advanced Quest replay profiles.") from exc
    if len(profiles) != len(document.profiles):
        raise ApplicationError("The Advanced Quest profiles must have unique phase identities.")
    return profiles


@lru_cache(maxsize=4)
def _installed_manifest(path: Path, mtime: int, size: int) -> Manifest:
    return _parse_manifest(_read(path))


@lru_cache(maxsize=4)
def _installed_profiles(
    path: Path, mtime: int, size: int
) -> dict[QuestKey, tuple[str, ReplayProfile]]:
    return _parse_profiles(_read(path))


def _write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stage: Path | None = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            stage = Path(handle.name)
            handle.write(payload)
        stage.replace(path)
    finally:
        if stage is not None:
            stage.unlink(missing_ok=True)


class AtlasQuestData:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.manifest_path = root / "manifest.json"
        self.profiles_path = root / "profiles.json"

    def manifest(self) -> Manifest | None:
        try:
            stat = self.manifest_path.stat()
            return _installed_manifest(self.manifest_path, stat.st_mtime_ns, stat.st_size)
        except FileNotFoundError:
            return None

    def profiles(self) -> dict[QuestKey, tuple[str, ReplayProfile]]:
        try:
            stat = self.profiles_path.stat()
            return _installed_profiles(self.profiles_path, stat.st_mtime_ns, stat.st_size)
        except FileNotFoundError:
            return {}

    def record(self, quest: int, phase: int) -> PhaseRecord | None:
        manifest = self.manifest()
        return manifest.record(quest, phase) if manifest is not None else None

    def profile(self, key: QuestKey) -> ReplayProfile | None:
        if (record := self.record(*key)) is None:
            return None
        saved = self.profiles().get(key)
        return saved[1] if saved and saved[0] == record.digest else None

    def status(self) -> QuestDataStatus:
        catalog = self.manifest()
        records = {(row.quest, row.phase): row.digest for row in catalog.phases} if catalog else {}
        profiles = self.profiles()
        matched = sum(records.get(key) == item[0] for key, item in profiles.items())
        return QuestDataStatus(
            self.root,
            catalog.provider.hash if catalog else None,
            len(records),
            matched,
            len(profiles) - matched,
        )

    def install(
        self, manifest: bytes | None = None, profiles: bytes | None = None
    ) -> QuestDataStatus:
        structure = _parse_manifest(manifest) if manifest is not None else self.manifest()
        if profiles is not None:
            candidates = _parse_profiles(profiles)
            digests = (
                {(row.quest, row.phase): row.digest for row in structure.phases}
                if structure
                else {}
            )
            if any(digests.get(key) != saved[0] for key, saved in candidates.items()):
                raise Conflict(
                    "The replay profiles need a local manifest with the same phase digests."
                )
        if manifest is not None:
            _write(self.manifest_path, manifest)
        if profiles is not None:
            _write(self.profiles_path, profiles)
        return self.status()

    def import_files(self, manifest: Path | None, profiles: Path | None) -> QuestDataStatus:
        try:
            return self.install(
                _read(manifest) if manifest else None, _read(profiles) if profiles else None
            )
        except OSError as exc:
            raise ApplicationError(
                "Could not read or store the local Advanced Quest files."
            ) from exc


def _download(client: httpx.Client, url: str) -> bytes:
    data = bytearray()
    with client.stream("GET", url) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes():
            data.extend(chunk)
            if len(data) > _LIMIT:
                raise ApplicationError("Atlas returned an oversized Advanced Quest response.")
    return bytes(data)


def phase_record(data: dict[str, Any], digest: str) -> dict[str, Any]:
    waves = []
    for stage in data["stages"]:
        enemies = []
        for enemy in stage["enemies"]:
            script = enemy.get("enemyScript", {})
            passives = enemy["classPassive"].get("addPassive", ())
            enemies.append(
                {
                    "slot": enemy["deckId"],
                    "id": enemy["uniqueId"],
                    "name": enemy["svt"]["name"],
                    "label": enemy["name"],
                    "class_name": enemy["svt"]["className"],
                    "hp": enemy["hp"],
                    "atk": enemy["atk"],
                    "charges": enemy["chargeTurn"],
                    "ai": enemy["ai"]["aiId"],
                    "breaks": script.get("shift", []),
                    "initial": script.get("appear"),
                    "passives": [row["id"] for row in passives],
                    "attribute": enemy["svt"]["attribute"],
                    "traits": [row["id"] for row in enemy["traits"]],
                    "np_rate": enemy["serverMod"]["tdRate"],
                }
            )
        waves.append(
            {
                "number": stage["wave"],
                "field_ai": [row["id"] for row in stage.get("fieldAis", ())],
                "calls": stage.get("call") or stage.get("originalScript", {}).get("call", []),
                "enemies": enemies,
            }
        )
    return {
        "quest": data["id"],
        "phase": data["phase"],
        "digest": digest,
        "enemy_hash": data.get("enemyHash"),
        "wave_data": waves,
        "restriction_codes": [row["type"] for row in data.get("restrictions", ())],
    }


def fetch_manifest(
    revision: str, quests: tuple[QuestEntry, ...], *, transport: httpx.BaseTransport | None = None
) -> bytes:
    phases = []
    try:
        with httpx.Client(
            timeout=httpx.Timeout(40, connect=10),
            follow_redirects=False,
            transport=transport,
            headers={"User-Agent": "CHALDE.AI", "Accept": "application/json"},
        ) as client:
            before = AtlasExports._revision(client)
            if before.hash != revision:
                raise Conflict(
                    "Refresh the NA Atlas library before downloading current quest data."
                )
            for quest in quests:
                for phase in quest.phases:
                    raw = _download(client, f"{ATLAS}/nice/NA/quest/{quest.id}/{phase}")
                    data = json.loads(raw)
                    if (data["id"], data["phase"], data["warId"]) != (quest.id, phase, 1006):
                        raise ApplicationError("Atlas sent an unexpected quest phase.")
                    phases.append(
                        PhaseRecord.model_validate(phase_record(data, sha256(raw).hexdigest()))
                    )
            class_data = _download(client, export_url("NiceClassRelation"))
            if AtlasExports._revision(client) != before:
                raise Conflict("Atlas changed revision during the quest download. Try again.")
        table = ClassTable.model_validate(
            {
                "digest": sha256(class_data).hexdigest(),
                "revision": revision,
                "outgoing": json.loads(class_data),
            }
        )
        result = Manifest(
            region="NA",
            provider=Provider(hash=before.hash, timestamp=before.timestamp),
            phases=tuple(phases),
            class_table=table,
        )
        return result.model_dump_json().encode()
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise ApplicationError("Could not verify the Atlas NA quest download.") from exc
