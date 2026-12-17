"""Read Craft Essence dossiers from the installed, verified NA exports."""

from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from chaldea_ai.application.contracts import NotFound
from chaldea_ai.domain.essence import EssenceCategory, EssenceGrowth
from chaldea_ai.infrastructure.atlas_exports import AtlasExports, export_rows, export_url


@dataclass(frozen=True, slots=True)
class EssenceSummary:
    id: int
    number: int
    name: str
    rarity: int
    cost: int
    category: EssenceCategory


@dataclass(frozen=True, slots=True)
class EssenceEffect:
    id: int
    name: str
    description: str
    limit_break: int


@dataclass(frozen=True, slots=True)
class EssenceRecord:
    card: EssenceSummary
    max_level: int
    growth: EssenceGrowth
    effects: tuple[EssenceEffect, ...]
    illustrator: str | None
    lore: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EssenceRelease:
    revision: str
    source: str
    verified_at: datetime


@dataclass(frozen=True, slots=True)
class EssencePage:
    release: EssenceRelease
    total: int
    items: tuple[EssenceSummary, ...]


def _category(flags: set[str]) -> EssenceCategory:
    if "svtEquipChocolate" in flags:
        return "gift"
    if "svtEquipExp" in flags:
        return "experience"
    if "svtEquipFriendShip" in flags:
        return "bond"
    if flags.intersection({"svtEquipEvent", "svtEquipEventReward", "svtEquipCampaign"}):
        return "event"
    return (
        "standard" if not flags or flags <= {"svtEquipNormal", "svtEquipManaExchange"} else "other"
    )


def _growth_array(values: Any) -> tuple[int, ...]:
    if isinstance(values, list) and all(type(value) is int and value >= 0 for value in values):
        return tuple(values)
    return ()


def essence_growth(row: dict[str, Any]) -> EssenceGrowth:
    values = row.get("ascensionAdd", {}).get("lvMax", {}).get("ascension", {})
    return EssenceGrowth(
        _category(set(row.get("flags", ()))),
        tuple(values.get(str(stage)) for stage in range(5)),
        _growth_array(row.get("atkGrowth")),
        _growth_array(row.get("hpGrowth")),
    )


def _record(row: dict[str, Any]) -> EssenceRecord:
    growth = essence_growth(row)
    card = EssenceSummary(
        row["id"], row["collectionNo"], row["name"], row["rarity"], row["cost"], growth.category
    )
    profile = row.get("profile") or {}
    effects = tuple(
        dict.fromkeys(
            EssenceEffect(skill["id"], skill["name"], skill["detail"], skill["condLimitCount"])
            for skill in row.get("skills", ())
            if skill.get("detail") and type(skill.get("condLimitCount")) is int
        )
    )
    return EssenceRecord(
        card,
        row["lvMax"],
        growth,
        effects,
        profile.get("illustrator") or None,
        tuple(
            comment["comment"] for comment in profile.get("comments", ()) if comment.get("comment")
        ),
    )


@lru_cache(maxsize=3)
def _records(path: Path, mtime_ns: int, size: int) -> dict[int, EssenceRecord]:
    records = (
        _record(row)
        for row in export_rows(path)
        if row.get("type") == "servantEquip" and type(row.get("id")) is int
    )
    return {record.card.id: record for record in records}


class EssenceCatalog:
    def __init__(self, exports: AtlasExports) -> None:
        self.exports = exports

    def read(self, revision: str | None = None) -> tuple[EssenceRelease, dict[int, EssenceRecord]]:
        installed = self.exports.installed(revision)
        if installed is None:
            raise NotFound(
                "Install the verified NA Atlas Library to open the Craft Essence catalog."
            )
        folder, inventory = installed
        files = {file.dataset for file in inventory.exports}
        dataset = "nice_equip_lore" if "nice_equip_lore" in files else "nice_equip"
        path = folder / "exports" / f"{dataset}.json"
        if dataset not in files or not path.is_file():
            raise NotFound("This Atlas release has no installed Craft Essence export.")
        stat = path.stat()
        return (
            EssenceRelease(inventory.revision, export_url(dataset), inventory.verified_at_utc),
            _records(path, stat.st_mtime_ns, stat.st_size),
        )

    def record(
        self, catalog_id: int, revision: str | None = None
    ) -> tuple[EssenceRelease, EssenceRecord]:
        release, records = self.read(revision)
        if catalog_id not in records:
            raise NotFound("This Craft Essence is unavailable in the selected NA release.")
        return release, records[catalog_id]

    def page(
        self,
        name: str,
        offset: int,
        limit: int,
        category: EssenceCategory | None,
        rarity: int | None,
    ) -> EssencePage:
        release, records = self.read()
        matches = sorted(
            (
                record.card
                for record in records.values()
                if name.casefold() in record.card.name.casefold()
                and (category is None or record.card.category == category)
                and (rarity is None or record.card.rarity == rarity)
            ),
            key=lambda card: (card.number <= 0, card.number, card.id),
        )
        return EssencePage(release, len(matches), tuple(matches[offset : offset + limit]))
