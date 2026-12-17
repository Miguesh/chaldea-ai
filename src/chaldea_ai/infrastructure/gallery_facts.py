"""Presentation facts copied from a pinned Nice Servant export."""

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class UpgradeMaterial:
    id: int
    name: str
    amount: int
    icon: str | None = None


@dataclass(frozen=True, slots=True)
class UpgradeStage:
    track: str
    source_stage: str
    qp: int | None
    materials: tuple[UpgradeMaterial, ...]


@dataclass(frozen=True, slots=True)
class GalleryFacts:
    attribute: str | None = None
    gender: str | None = None
    atk_base: int | None = None
    atk_max: int | None = None
    hp_base: int | None = None
    hp_max: int | None = None
    max_level: int | None = None
    atk_growth: tuple[int, ...] = ()
    hp_growth: tuple[int, ...] = ()
    cards: tuple[str, ...] = ()
    traits: tuple[str, ...] = ()
    passives: tuple[str, ...] = ()
    append_skills: tuple[str, ...] = ()
    strengthening: tuple[str, ...] = ()
    np_variants: tuple[str, ...] = ()
    development: tuple[UpgradeStage, ...] = ()


def _integer(value: object) -> int | None:
    return value if type(value) is int else None


def _string(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _rows(value: object) -> list[dict[str, object]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _names(rows: list[dict[str, object]]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(name for row in rows if (name := _string(row.get("name")))))


def _integers(value: object) -> tuple[int, ...]:
    if not isinstance(value, list) or not all(type(number) is int for number in value):
        return ()
    return tuple(value)


def _costs(row: Mapping[str, object]) -> tuple[UpgradeStage, ...]:
    stages = []
    for track, field in (
        ("ascension", "ascensionMaterials"),
        ("skill", "skillMaterials"),
        ("append", "appendSkillMaterials"),
    ):
        costs = row.get(field)
        if not isinstance(costs, dict):
            continue
        for stage, cost in costs.items():
            if not isinstance(stage, str) or not isinstance(cost, dict):
                continue
            materials = []
            for entry in _rows(cost.get("items")):
                item, amount = entry.get("item"), _integer(entry.get("amount"))
                if isinstance(item, dict) and amount is not None and amount >= 0:
                    ident, name = _integer(item.get("id")), _string(item.get("name"))
                    if ident is not None and name:
                        materials.append(
                            UpgradeMaterial(ident, name, amount, _string(item.get("icon")))
                        )
            stages.append(UpgradeStage(track, stage, _integer(cost.get("qp")), tuple(materials)))
    return tuple(stages)


def gallery_facts(row: Mapping[str, object]) -> GalleryFacts:
    cards = row.get("cards")
    passives = _rows(row.get("classPassive")) + _rows(row.get("extraPassive"))
    appends = [
        item
        for slot in _rows(row.get("appendPassive"))
        if isinstance(item := slot.get("skill"), dict)
    ]
    skills = _rows(row.get("skills"))
    slots: set[int] = set()
    variants = []
    for skill in skills:
        slot = _integer(skill.get("num"))
        if slot is not None and slot in {1, 2, 3}:
            if slot in slots:
                variants.append(skill)
            slots.add(slot)
    return GalleryFacts(
        attribute=_string(row.get("attribute")),
        gender=_string(row.get("gender")),
        atk_base=_integer(row.get("atkBase")),
        atk_max=_integer(row.get("atkMax")),
        hp_base=_integer(row.get("hpBase")),
        hp_max=_integer(row.get("hpMax")),
        max_level=_integer(row.get("lvMax")),
        atk_growth=_integers(row.get("atkGrowth")),
        hp_growth=_integers(row.get("hpGrowth")),
        cards=tuple(str(card) for card in cards if card in ("1", "2", "3", 1, 2, 3))
        if isinstance(cards, list)
        else (),
        traits=_names(_rows(row.get("traits"))),
        passives=_names(passives),
        append_skills=_names(appends),
        strengthening=_names(variants),
        np_variants=_names(_rows(row.get("noblePhantasms"))),
        development=_costs(row),
    )
