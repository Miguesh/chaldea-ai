"""Project the installed Atlas export onto supported turn replay operations."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, cast

from chaldea_ai.application.quest_planning import AttributeReading, PlanningCopy
from chaldea_ai.application.quest_replay import RosterProfile
from chaldea_ai.domain.account import AppendState, OwnedCraftEssence, OwnedServant
from chaldea_ai.domain.evidence import Evidence, EvidenceStatus
from chaldea_ai.domain.game_data import SourceEvidence
from chaldea_ai.domain.mechanics import NPActor, NPConstants
from chaldea_ai.domain.quest_cards import CardType, Combatant, Face
from chaldea_ai.domain.quest_replay import (
    STANDARD_BATTLE_RULES,
    BattleRules,
    DeathChecks,
    Effect,
    EffectKind,
    Equipment,
    Fighter,
    FormAffinity,
    Opponent,
    Phantasm,
    Skill,
    SupportNP,
    Target,
)
from chaldea_ai.domain.quest_tactics import ReviewedQuestPhase
from chaldea_ai.infrastructure.atlas_exports import export_rows

type AtlasRow = dict[str, Any]

SOURCES = tuple(
    SourceEvidence(name, f"https://api.atlasacademy.io/{path}", digest, "2992b9")
    for name, path, digest in (
        (
            "class-attack",
            "export/NA/NiceClassAttackRate.json",
            "425723c0d4299aa9e8a8ad84fe266ca65132120b072a3427d0c26a3a4ef721b5",
        ),
        (
            "attribute-affinity",
            "export/NA/NiceAttributeRelation.json",
            "6624f75d4ef52d194bd2b1893adf62c5dea939e53e81fd5d4033728e9d88d7a9",
        ),
        (
            "cards",
            "export/NA/NiceCard.json",
            "edd60ea3448e3bf59f996ea6e05ee70c9796502aad36e0d8b30d5b1eb2ce112e",
        ),
        (
            "constants",
            "export/NA/NiceConstant.json",
            "98b41c2a1aae14d84d7173e6c9150f90de2bf65458be53894670f4c66cb3afee",
        ),
    )
)

CONSTANTS = NPConstants(900, 1100, 1500)
_CLASS_ATTACK = {
    "saber": 1000,
    "archer": 950,
    "lancer": 1050,
    "rider": 1000,
    "caster": 900,
    "assassin": 900,
    "berserker": 1100,
    "shielder": 1000,
    "ruler": 1100,
    "alterEgo": 1000,
    "avenger": 1100,
    "moonCancer": 1000,
    "foreigner": 1000,
    "pretender": 1000,
    "beast": 1000,
    "beastEresh": 1000,
}
_ATTRIBUTES = {
    "earth": (1000, 900, 1100),
    "sky": (1100, 1000, 900),
    "human": (900, 1100, 1000),
    "star": (1000, 1000, 1000),
    "beast": (1000, 1000, 1000),
}
type Card = Literal["arts", "buster", "quick"]
_CARDS: dict[int, tuple[Card, int, int]] = {
    1: ("arts", 1000, 3000),
    2: ("buster", 1500, 0),
    3: ("quick", 800, 1000),
}
_CARD_TRAITS: dict[int, Card] = {4001: "arts", 4002: "buster", 4003: "quick"}
_BUFFS: dict[str, EffectKind] = {
    "upAtk": "attack",
    "upNpdamage": "np-damage",
    "upDropnp": "np-gain",
    "upDamage": "power",
    "addDamage": "flat",
    "upDefence": "defense",
    "avoidance": "evade",
    "breakAvoidance": "sure-hit",
    "pierceInvincible": "pierce",
    "invincible": "invincible",
    "specialInvincible": "special-invincible",
    "pierceDefence": "ignore-defense",
    "upCriticalrate": "critical-rate",
    "upCriticaldamage": "critical-damage",
    "regainHp": "regen",
    "regainNp": "regen-np",
    "addMaxhp": "max-hp",
    "subSelfdamage": "damage-cut",
    "guts": "guts",
    "upHate": "taunt",
    "upGrantInstantdeath": "instant-death-rate",
    "avoidInstantdeath": "death-immune",
}
_TARGETS: dict[str, Target] = {
    "self": "self",
    "ptAll": "party",
    "ptOne": "ally",
    "ptOther": "other-allies",
    "enemy": "enemy",
    "enemyAll": "enemies",
    "enemyFull": "enemies",
}
_NEGATIVE_BUFFS: dict[str, EffectKind] = {
    "downAtk": "attack",
    "downDefence": "defense",
    "downCriticalrate": "critical-rate",
    "downNpdamage": "np-damage",
    "downCriticaldamage": "critical-damage",
    "donotNoble": "np-seal",
}
_DAMAGE = frozenset(("damageNp", "damageNpPierce", "damageNpIndividual"))
_DISPEL: dict[int, frozenset[EffectKind]] = {
    3006: frozenset(
        (
            "attack",
            "arts",
            "buster",
            "quick",
            "np-damage",
            "power",
            "flat",
            "critical-damage",
            "critical-rate",
            "pierce",
            "sure-hit",
        )
    ),
    3007: frozenset(("evade", "defense")),
    3018: frozenset(("evade",)),
    3021: frozenset(("evade",)),
    3024: frozenset(),  # The scripted Knights have no Guts.
}
_BENIGN = frozenset(
    (
        "gainStar",
        "gainHp",
        "hastenNpturn",
        "delayNpturn",
        "none",
        "instantDeath",
    )
)
_BENIGN_BUFF = frozenset(
    (
        "upStarweight",
        "upDropstar",
        "upCriticalpoint",
        "regainStar",
        "upTolerance",
        "downTolerance",
        "downStarweight",
        "upToleranceSubstate",
        "upGainHp",
        "downAtk",
        "downDefence",
        "downCriticalrate",
        "downCriticalpoint",
        "donotAct",
        "donotNoble",
        "donotSkill",
        "downCommandall",
        "downDefencecommandall",
        "downNpdamage",
        "downCriticaldamage",
        "invincible",
        "specialInvincible",
        "avoidState",
        "addMaxhp",
        "addSelfdamage",
    )
)


@dataclass(frozen=True, slots=True)
class CopyProjection:
    candidate: PlanningCopy
    fighter: Fighter | None
    notes: tuple[str, ...]
    projected: "ProjectedStats | None" = None


@dataclass(frozen=True, slots=True)
class ProjectedStats:
    level: int | None
    atk: int | None
    hp: int | None
    np: int
    skills: tuple[int, ...]
    fou_atk: int
    fou_hp: int
    fou_atk_source: Literal["recorded", "derived", "assumed-zero"]
    fou_hp_source: Literal["recorded", "derived", "assumed-zero"]
    assumed: tuple[str, ...]


@lru_cache(maxsize=6)
def replay_rows(path: Path, mtime_ns: int) -> dict[str, AtlasRow]:
    return {str(row["id"]): row for row in export_rows(path) if row.get("id") is not None}


def _confirmed[T](evidence: Evidence[T]) -> T | None:
    return evidence.value if evidence.status == EvidenceStatus.CONFIRMED else None


def _known(reading: AttributeReading) -> int | None:
    return reading.value if reading.status == EvidenceStatus.CONFIRMED else None


def _growth_at(raw: AtlasRow, stat: str, level: int | None) -> int | None:
    values = raw.get(f"{stat}Growth", ())
    if level is not None and 1 <= level <= len(values):
        value = values[level - 1]
        if isinstance(value, int) and value > 0:
            return value
    if raw.get("id") == 800100 and raw.get("lvMax") == 80 and level == 90:
        # The NA export stops at level 80 for the four-star Shielder form.
        # Avalon le Fae's cap unlock uses the original Shielder growth curve.
        # https://w.atwiki.jp/f_go/pages/1514.html
        return {"atk": 9653, "hp": 14248}.get(stat)
    return None


def _fou(
    raw: AtlasRow, stat: str, level: int | None, total: int | None, recorded: int | None
) -> tuple[int, Literal["recorded", "derived", "assumed-zero"]]:
    if recorded is not None:
        return recorded, "recorded"
    base = _growth_at(raw, stat, level)
    if total is not None and base is not None:
        bonus = total - base
        if 0 <= bonus <= 2000 and bonus % 10 == 0:
            return bonus, "derived"
    return 0, "assumed-zero"


def projected_stats(owned: OwnedServant, candidate: PlanningCopy, raw: AtlasRow) -> ProjectedStats:
    saved_level = _confirmed(owned.level)
    natural_cap = raw.get("lvMax")
    level = (
        max(
            natural_cap if isinstance(natural_cap, int) else 0,
            _confirmed(owned.level_cap) or 0,
            saved_level or 0,
        )
        or None
    )
    fou_atk, atk_source = _fou(
        raw, "atk", saved_level, _confirmed(owned.atk), _confirmed(owned.fou_atk)
    )
    fou_hp, hp_source = _fou(raw, "hp", saved_level, _confirmed(owned.hp), _confirmed(owned.fou_hp))
    base_atk, base_hp = _growth_at(raw, "atk", level), _growth_at(raw, "hp", level)
    saved_np = _confirmed(owned.np_level)
    saved_skills = tuple(_known(reading) for reading in candidate.skills)
    skills = tuple(max(6, saved or 6) for saved in saved_skills)
    assumed = (
        *(("level",) if level != saved_level else ()),
        *(("np",) if saved_np is None else ()),
        *(
            f"skill-{slot}"
            for slot, (saved, applied) in enumerate(zip(saved_skills, skills, strict=True), start=1)
            if saved != applied
        ),
        *(("fou-atk",) if atk_source == "assumed-zero" else ()),
        *(("fou-hp",) if hp_source == "assumed-zero" else ()),
    )
    return ProjectedStats(
        level,
        base_atk + fou_atk if base_atk is not None else None,
        base_hp + fou_hp if base_hp is not None else None,
        saved_np or 1,
        skills,
        fou_atk,
        fou_hp,
        atk_source,
        hp_source,
        assumed,
    )


def _available(owned: OwnedServant, row: AtlasRow) -> bool:
    if row.get("releaseConditions"):
        return False
    quest = row.get("condQuestId")
    if quest:
        if (
            owned.reference.catalog_id == "800100"
            and quest in {1000008, 1000631}
            and (_confirmed(owned.level_cap) or 0) >= 80
        ):
            # Mash's recorded cap implies the earlier story NP unlocks.
            return True
        phase = row.get("condQuestPhase")
        keys = {f"quest:{quest}", f"quest:{quest}:{phase}"}
        return any(
            item.strengthening_id in keys and _confirmed(item.completed) is True
            for item in owned.strengthening
        )
    return bool(row.get("strengthStatus", 0) <= 1)


def _value(fn: AtlasRow, level: int, oc: int = 1) -> AtlasRow:
    rows = fn.get("svals" if oc == 1 else f"svals{oc}") or fn.get("svals") or ()
    return cast(AtlasRow, rows[level - 1]) if 1 <= level <= len(rows) else {}


def _effect(fn: AtlasRow, level: int, oc: int = 1) -> Effect | None:
    target = _TARGETS.get(fn.get("funcTargetType", ""))
    value = _value(fn, level, oc)
    kind = fn["funcType"]
    if target == "self" and kind == "forceInstantDeath" and value == {"Rate": 5000}:
        return Effect("retire")
    if kind == "addStateShort" and value.get("Value2") == 1:
        skill = value.get("Value")
        buffs = fn.get("buffs", ())
        if target == "self" and skill == 966262 and any(b["id"] == 3631 for b in buffs):
            return Effect("retire-after-turn", turns=1)
        if target == "ally" and skill == 966456 and any(b["id"] == 3709 for b in buffs):
            return Effect("end-turn-drain", 2000, turns=1, target="ally")
        if target == "self" and skill == 965652 and fn.get("funcId") == 6636:
            return Effect("absorb-ally-np", 1000, turns=value["Turn"])
    if (
        kind == "addState"
        and target == "ally"
        and value.get("Value") == 966458
        and fn.get("buffs", ())[0].get("type") == "selfturnendFunction"
    ):
        return Effect("dream-end", turns=1, target="ally", unremovable=True)
    if (
        kind == "addStateShort"
        and target == "ally"
        and value.get("Value") == 966456
        and any(b["id"] == 3756 for b in fn.get("buffs", ()))
    ):
        return None
    target_traits = frozenset(item["id"] for item in fn.get("functvals", ()))
    conditional = bool(target_traits and target == "ally" and min(target_traits) > 0)
    script = fn.get("script") or {}
    buffs = fn.get("buffs", ())
    if (
        target in {"enemy", "enemies"}
        and kind in {"addState", "addStateShort"}
        and len(buffs) == 1
        and buffs[0]["type"] == "donotAct"
        and 2191 in {row["id"] for row in buffs[0].get("vals", ())}
        and not script
        and not buffs[0].get("script")
        and value.get("Turn", 0) > 0
        and value.get("Rate", 0) > 0
        and value.keys() <= {"Rate", "Turn", "Count", "ShowState"}
        and all(tag > 0 for tag in target_traits)
    ):
        return Effect(
            "charm",
            turns=value["Turn"],
            target=target,
            target_traits=target_traits,
            chance=min(1000, value["Rate"]),
        )
    if kind == "lossHpSafe" and target in {"self", "party"} and value.get("Rate") == 5000:
        tags = {item["id"] for item in script.get("funcIndividuality", ())}
        if tags == {3098} and set(script) == {"funcIndividuality"}:
            return Effect("hp-loss", int(value["Value"]), target=target)
    if (
        target is None
        or value.get("Rate", 0) < 1000
        or (target_traits and not conditional)
        or fn.get("script")
        or fn.get("funcquestTvals")
        or fn.get("overWriteTvalsList")
        or value.keys() - {"Rate", "Value", "Turn", "Count", "ShowState", "Value2"}
    ):
        return None
    amount = value.get("Value", 0)
    is_enemy = target in {"enemy", "enemies"}
    if kind == "gainNp" and amount > 0 and not is_enemy:
        return Effect("charge", amount, target=target, target_traits=target_traits)
    if kind == "gainHp" and amount > 0 and not is_enemy:
        return Effect("heal", amount, target=target)
    if kind == "lossHpSafe" and amount > 0 and not is_enemy:
        return Effect("hp-loss", amount, target=target)
    if kind == "delayNpturn" and amount > 0 and is_enemy:
        return Effect("enemy-charge", -amount, target=target)
    if kind == "shortenSkill" and amount > 0 and not is_enemy:
        return Effect("cooldown", amount, target=target)
    if (
        kind == "subState"
        and not is_enemy
        and [tag["id"] for tag in fn.get("traitVals", ())] == [3005]
        and (set(value) == {"Rate"} or value == {"Rate": 1000, "Value": 0, "Value2": 1})
    ):
        return Effect(
            "cleanse", int(value.get("Value2", 0)), target=target, target_traits=target_traits
        )
    if (
        kind == "subState"
        and target == "ally"
        and {tag["id"] for tag in fn.get("traitVals", ())} == {3011, 3026, 3015}
        and value == {"Rate": 1000}
    ):
        return Effect("cleanse-dot", target=target, target_traits=target_traits)
    if (
        kind == "subState"
        and target == "self"
        and [tag["id"] for tag in fn.get("traitVals", ())] == [3007]
        and set(value) == {"Rate"}
    ):
        return Effect("remove-defense-buffs")
    if kind not in {"addState", "addStateShort"} or len(buffs) != 1:
        return None
    buff = buffs[0]
    if target == "self" and buff["type"] == "overwriteClassRelation" and buff.get("id") == 4061:
        turns = value.get("Turn", 0)
        return Effect("caster-affinity", turns=turns) if turns > 0 else None
    if value.keys() - {"Rate", "Value", "Turn", "Count", "ShowState"}:
        return None
    if set(buff.get("script", {})) - {"ProgressSelfTurn"} and buff.get("id") != 180:
        return None
    tags = {row["id"] for row in buff.get("tvals", ())} - {5000}
    own_tags = {row["id"] for row in buff.get("ckSelfIndv", ())} - {5000}
    enemy_tags = {row["id"] for row in buff.get("ckOpIndv", ())} - {5000}
    effect = _BUFFS.get(buff["type"])
    if (
        target == "ally"
        and buff["type"] == "buffRate"
        and buff.get("name") == "Boost NP Strength Up"
    ):
        effect = "np-damage-boost"
    if is_enemy:
        effect = _NEGATIVE_BUFFS.get(buff["type"])
        amount = -amount
        if buff["type"] == "reduceHp" and buff.get("name") == "Burn":
            effect = "burn"
            amount = -amount
    elif target == "self" and buff["type"] == "donotAct" and buff.get("name") == "Stun":
        effect = "stun"
    if buff["type"] == "upCommandall":
        tag = next(iter(own_tags | tags), None)
        effect = _CARD_TRAITS.get(tag) if tag is not None and len(own_tags | tags) == 1 else None
        tags = set()
        own_tags = set()
    if effect == "power":
        tags |= enemy_tags
        enemy_tags = set()
    if effect is None or own_tags or enemy_tags or (tags and (effect != "power" or len(tags) > 1)):
        return None
    turns, uses = value.get("Turn", -1), value.get("Count", -1)
    if uses != -1 and (
        effect
        not in {
            "evade",
            "invincible",
            "special-invincible",
            "guts",
            "damage-cut",
            "arts",
            "buster",
            "quick",
        }
        or uses < 1
        or (effect == "guts" and uses != 1)
    ):
        return None
    return Effect(
        effect,
        amount,
        turns if turns > 0 else None,
        uses if uses > 0 else None,
        target,
        frozenset(tags),
        target_traits=target_traits,
    )


def _benign(fn: AtlasRow) -> bool:
    return (
        fn.get("funcType") in _BENIGN
        or (
            fn.get("funcType") == "addStateShort"
            and any(row.get("id") == 3756 for row in fn.get("buffs", ()))
        )
        or (fn.get("funcType") == "lossNp" and fn.get("funcTargetTeam") == "enemy")
        or (
            fn.get("funcType") in {"addStateShort", "addState"}
            and bool(fn.get("buffs"))
            and all(
                row.get("type") in _BENIGN_BUFF
                or (row.get("type") == "reduceHp" and row.get("name") == "Curse")
                for row in fn["buffs"]
            )
        )
    )


def _functions(
    fns: list[AtlasRow],
    level: int,
    oc: int = 1,
    *,
    strict: bool = True,
) -> tuple[Effect, ...] | None:
    effects = []
    for fn in fns:
        if fn.get("funcId") == 6644 and _value(fn, level, oc).get("Value") == 965653:
            # The enemy-side twin of Caren's drain removes charge bars instead of party NP.
            continue
        if (
            fn.get("funcId") == 2195
            and fn.get("funcTargetTeam") == "enemy"
            and any(other.get("funcId") == 358 for other in fns)
        ):
            continue
        if (
            fn.get("funcType") == "lossNp"
            and fn.get("funcTargetType") in {"enemy", "enemyAll"}
            and any(
                other.get("funcType") == "delayNpturn"
                and other.get("funcTargetType") == fn["funcTargetType"]
                for other in fns
            )
        ):
            continue
        effect = _effect(fn, level, oc)
        if effect is not None:
            effects.append(effect)
        elif strict and not _benign(fn):
            return None
    return tuple(effects)


def _aurea_poculum(row: AtlasRow, level: int) -> tuple[Effect, ...] | None:
    if row["name"] != "Aurea Poculum C":
        return None
    functions = row["functions"]
    if [item.get("funcId") for item in functions] != [1352, 353]:
        return None
    clear, stun = (_value(item, level) for item in functions)
    if clear != {"Rate": 1000} or not (turns := stun.get("Turn")):
        return None
    return (
        Effect("remove-avoidance", target="enemy"),
        Effect("stun", turns=turns, target="enemy", chance=stun["Rate"]),
    )


def _idea_blood(row: AtlasRow, level: int) -> tuple[Effect, ...] | None:
    if row["id"] != 2390450:
        return None
    functions = row["functions"]
    if not 1 <= level <= 10 or [fn.get("funcId") for fn in functions] != [
        9929,
        530,
        460,
        470,
        177,
        21929,
    ]:
        return None
    _, _, charge, _, defense, heal = (_value(fn, level) for fn in functions)
    if heal.get("Value") != 970554:
        return None
    # The skill's on-damage trigger invokes Atlas skill 970554 at the same level.
    recovery = 2000 if level == 10 else 900 + 100 * level
    return (
        Effect("redraw-own-cards"),
        Effect("charge", charge["Value"]),
        Effect("defense", defense["Value"], defense["Turn"], defense["Count"]),
        Effect("heal-when-hit", recovery, heal["Turn"], heal["Count"]),
    )


def _np_effects(
    fns: list[AtlasRow],
    level: int,
    oc: int,
    damage_target: str,
) -> tuple[tuple[Effect, ...], frozenset[EffectKind]] | None:
    effects, removals = [], set[EffectKind]()
    for fn in fns:
        if fn["funcType"] == "subState":
            tags = {item["id"] for item in fn.get("traitVals", ())}
            if (
                fn.get("funcTargetType") != damage_target
                or not tags
                or tags - _DISPEL.keys()
                or _value(fn, level, oc) != {"Rate": 1000}
                or fn.get("script")
            ):
                return None
            for tag in tags:
                removals.update(_DISPEL[tag])
        elif (effect := _effect(fn, level, oc)) is not None and effect.target != "ally":
            effects.append(effect)
        elif not _benign(fn):
            return None
    return tuple(effects), frozenset(removals)


def _skills(
    owned: OwnedServant,
    raw: AtlasRow,
    levels: tuple[int | None, ...],
) -> tuple[tuple[Skill, ...], tuple[str, ...]]:
    rows = tuple(raw.get("skills", ()))
    skills, notes = [], []
    for slot, level in enumerate(levels, start=1):
        variants = [row for row in rows if row.get("num") == slot and _available(owned, row)]
        if level is None or not variants:
            continue
        row = max(variants, key=lambda item: (item["strengthStatus"], item["priority"], item["id"]))
        cooldown = row["coolDown"]
        effects = (
            _aurea_poculum(row, level)
            or _idea_blood(row, level)
            or _functions(row["functions"], level)
        )
        if not effects or not 1 <= level <= len(cooldown) or not cooldown[level - 1]:
            notes.append(f"Skill {slot}: {row['name']} outside replay")
            continue
        skills.append(Skill(slot, row["name"], cooldown[level - 1], effects))
    return tuple(skills), tuple(notes)


def _death_checks(fns: list[AtlasRow], level: int, oc: int) -> DeathChecks:
    return tuple(
        (min(1000, values["Rate"]), frozenset(trait["id"] for trait in fn.get("functvals", ())))
        for fn in fns
        if fn.get("funcType") == "instantDeath"
        and fn.get("funcTargetType") in {"enemy", "enemyAll", "enemyOne"}
        and (values := _value(fn, level, oc)).get("Rate", 0) > 0
        and not fn.get("script")
        and not any(trait.get("negative") for trait in fn.get("functvals", ()))
    )


def _np(row: AtlasRow, level: int, atk: int, class_attack: int) -> Phantasm | None:
    fns = row.get("functions", ())
    card_code = str(row.get("card"))
    card = _CARDS.get(int(card_code)) if card_code in {"1", "2", "3"} else None
    hits = tuple(row.get("npDistribution", ()))
    rates = row.get("npGain", {}).get("np", ())
    damage_indices = [index for index, fn in enumerate(fns) if fn.get("funcType") in _DAMAGE]
    stella = row.get("id") in {201301, 201302} and damage_indices == [0, 1]
    if (
        (len(damage_indices) != 1 and not stella)
        or card is None
        or not hits
        or not 1 <= level <= len(rates)
    ):
        return None
    index = damage_indices[0]
    damage = fns[index]
    target = damage.get("funcTargetType")
    if (
        target not in {"enemyAll", "enemy", "enemyOne"}
        or damage.get("functvals")
        or damage.get("script")
    ):
        return None
    name, card_damage, card_gain = card
    base = _value(damage, level)
    multiplier = base.get("Value", 0)
    trait = base.get("Target") if damage["funcType"] == "damageNpIndividual" else None
    before, after, bonus = [], [], []
    extra: list[int] = []
    pre_dispel: frozenset[EffectKind] = frozenset()
    post_dispel: frozenset[EffectKind] = frozenset()
    for oc in range(1, 6):
        value = _value(damage, level, oc)
        correction = value.get("Correction", 1000)
        if (
            value.keys() - {"Rate", "Value", "Target", "Correction", "ShowState"}
            or value.get("Rate") != 1000
            or value.get("Value") != multiplier
            or multiplier < 1
            or value.get("Target") != trait
            or (trait is not None and correction < 1000)
        ):
            return None
        pre = _np_effects(fns[:index], level, oc, target)
        post = _np_effects(fns[index + (2 if stella else 1) :], level, oc, target)
        # Enemy debuffs omitted by the projection are deliberately outside the NP replay.
        if pre is None or post is None:
            return None
        before.append(pre[0])
        after.append(post[0])
        if oc > 1 and (pre[1] != pre_dispel or post[1] != post_dispel):
            return None
        pre_dispel, post_dispel = pre[1], post[1]
        bonus.append(correction)
        extra.append(int(_value(fns[1], level, oc).get("Value", 0)) if stella else 0)
    return Phantasm(
        row["name"],
        NPActor(atk, multiplier, card_damage, card_gain, class_attack, rates[level - 1], hits),
        name,
        target == "enemyAll",
        damage["funcType"] == "damageNpPierce",
        tuple(before),
        tuple(after),
        trait,
        tuple(bonus),
        pre_dispel,
        post_dispel,
        tuple(extra),
        tuple(_death_checks(fns[:index], level, oc) for oc in range(1, 6)),
        tuple(_death_checks(fns[index + 1 :], level, oc) for oc in range(1, 6)),
    )


def _support_np(row: AtlasRow, level: int) -> SupportNP | None:
    card_code = str(row.get("card"))
    if row.get("effectFlags") != ["support"] or card_code not in {"1", "2", "3"}:
        return None
    ranks = []
    for oc in range(1, 6):
        actions = []
        for fn in row["functions"]:
            effect = _effect(fn, level, oc)
            if effect is not None and effect.target != "ally":
                actions.append(effect)
            elif (
                fn["funcType"] == "subState"
                and fn["funcTargetType"] in {"self", "ptAll"}
                and [tag["id"] for tag in fn.get("traitVals", ())] == [3005]
                and not fn.get("script")
                and _value(fn, level, oc) == {"Rate": 1000}
            ):
                actions.append(Effect("cleanse", target=_TARGETS[fn["funcTargetType"]]))
            elif not _benign(fn):
                return None
        if not actions:
            return None
        ranks.append(tuple(actions))
    return SupportNP(row["name"], _CARDS[int(card_code)][0], tuple(ranks))


def project_copy(
    owned: OwnedServant,
    candidate: PlanningCopy,
    raw: AtlasRow | None,
    opponents: tuple[Opponent, ...],
    rules: BattleRules = STANDARD_BATTLE_RULES,
    reviewed: ReviewedQuestPhase | None = None,
    profile: RosterProfile = "saved",
) -> CopyProjection:
    if raw is None:
        return CopyProjection(candidate, None, ("Missing Servant in the installed Atlas export",))
    projected = projected_stats(owned, candidate, raw) if profile == "projected" else None
    attack_rate = _CLASS_ATTACK.get(str(raw.get("className")))
    attribute = str(raw.get("attribute"))
    attributes = tuple(_attribute_rate(attribute, enemy.attribute) for enemy in opponents)
    matchups = tuple(row.outgoing_permille for row in candidate.matchups)
    incoming = tuple(row.incoming_permille for row in candidate.matchups)
    if (
        attack_rate is None
        or attribute not in _ATTRIBUTES
        or len(matchups) != len(opponents)
        or None in matchups
    ):
        return CopyProjection(
            candidate, None, ("Class or attribute matchup unsupported",), projected
        )
    if projected is None:
        level, np_level, atk, hp = (
            _confirmed(owned.level),
            _confirmed(owned.np_level),
            _confirmed(owned.atk),
            _confirmed(owned.hp),
        )
        levels = tuple(_known(reading) for reading in candidate.skills)
    else:
        level, np_level, atk, hp = projected.level, projected.np, projected.atk, projected.hp
        levels = projected.skills
    skills, skill_notes = _skills(owned, raw, levels)
    notes = list(skill_notes)
    phantasm = None
    support = None
    variants = raw.get("noblePhantasms", ())
    available = [row for row in variants if _available(owned, row)]
    variant = max(available, key=lambda row: (row["strengthStatus"], row["id"]), default=None)
    if level and np_level and atk and variant is not None:
        phantasm = _np(variant, np_level, atk, attack_rate)
        if phantasm is None:
            support = _support_np(variant, np_level)
        if (phantasm is not None or support is not None) and len(available) < len(variants):
            notes.append("Uses the confirmed/base NP variant")
        if phantasm is None and support is None:
            notes.append("NP effects or targeting outside replay")
    elif not level or not np_level or not atk:
        notes.append("NP requires level, NP level and ATK")
    else:
        notes.append("NP variant availability unresolved")
    combat = _combatant(raw, variant, hp, atk, attack_rate, incoming, opponents)
    forms = tuple(
        FormAffinity(
            shift.destination.form,
            (
                affinity.alternate_outgoing_permille,
                _attribute_rate(attribute, shift.destination.attribute),
            ),
            (
                affinity.alternate_incoming_permille,
                _attribute_rate(shift.destination.attribute, attribute),
            ),
        )
        for row, affinity in zip(opponents, candidate.matchups, strict=True)
        if (shift := row.transform) is not None
        and affinity.alternate_outgoing_permille is not None
        and affinity.alternate_incoming_permille is not None
    )
    if reviewed is not None and candidate.class_name is not None:
        reserve = {
            row.form: row
            for row in (
                *opponents,
                *rules.reinforcements,
                *((rules.storm_arrival,) if rules.storm_arrival else ()),
                *((rules.steam_machine,) if rules.steam_machine else ()),
                *(rules.chimera_hunger or ()),
                *(row for forms in rules.highlights_forms for row in forms),
                *(row for wave in rules.waves for row in wave),
            )
            if row.form
        }
        for enemy in opponents:
            stage = enemy.guts_to or enemy.break_to
            while stage is not None:
                if stage.form:
                    reserve.setdefault(stage.form, stage)
                stage = stage.guts_to or stage.break_to
        forms += tuple(
            FormAffinity(
                key,
                (dealt, _attribute_rate(attribute, row.attribute)),
                (taken, _attribute_rate(row.attribute, attribute)),
            )
            for key, row in reserve.items()
            for dealt, taken in (reviewed.affinity(candidate.class_name, row.class_name),)
            if dealt is not None and taken is not None
        )
    if combat is None:
        notes.append("Cards or HP/ATK unavailable for this profile")
    if phantasm is None and support is None and not skills and combat is None:
        return CopyProjection(candidate, None, tuple(notes), projected)
    passive: list[Effect] = []
    for row in raw.get("classPassive", ()):
        if _available(owned, row) and not row.get("condLimitCount") and not row.get("condLv"):
            passive.extend(_functions(row["functions"], 1, strict=False) or ())
    for row in raw.get("appendPassive", ()):
        if row.get("num") != 101:
            continue
        skill = row["skill"]
        progress = _confirmed(owned.append_progress(str(skill["id"]))) or _confirmed(
            owned.append_progress("2")
        )
        if progress and progress.state == AppendState.UNLOCKED and progress.level:
            passive.extend(_functions(skill["functions"], progress.level, strict=False) or ())
    return CopyProjection(
        candidate,
        Fighter(
            owned.id,
            candidate.catalog_id,
            candidate.name,
            raw["cost"],
            (10000 if np_level is None or np_level == 1 else 30000 if np_level == 5 else 20000),
            skills,
            phantasm,
            tuple(passive),
            tuple(zip(cast(tuple[int, ...], matchups), attributes, strict=True)),
            combat,
            support,
            forms,
            frozenset(row["id"] for row in raw.get("traits", ()) if isinstance(row.get("id"), int)),
            int(raw.get("instantDeathChance") or 0),
        ),
        tuple(notes),
        projected,
    )


def _attribute_rate(attacker: str, defender: str) -> int:
    keys = ("earth", "sky", "human")
    if attacker in _ATTRIBUTES and defender in keys:
        return _ATTRIBUTES[attacker][keys.index(defender)]
    return 1100 if {attacker, defender} == {"star", "beast"} else 1000


def _combatant(
    raw: AtlasRow,
    variant: AtlasRow | None,
    hp: int | None,
    atk: int | None,
    attack_rate: int,
    incoming: tuple[int | None, ...],
    opponents: tuple[Opponent, ...],
) -> Combatant | None:
    if not hp or not atk or variant is None or None in incoming:
        return None
    lookup: dict[str, CardType] = {"1": "arts", "2": "buster", "3": "quick", "4": "extra"}
    codes = tuple(str(row) for row in raw.get("cards", ()))
    if len(codes) != 5 or any(code not in {"1", "2", "3"} for code in codes):
        return None
    details = raw.get("cardDetails", {})
    hits = raw.get("hitsDistribution", {})
    rates = variant.get("npGain", {})
    if any(
        not hits.get(code)
        or not rates.get(color)
        or details.get(code, {}).get("attackType", "one") != "one"
        for code, color in lookup.items()
    ) or not rates.get("defence"):
        return None
    attribute = raw.get("attribute")
    if attribute not in _ATTRIBUTES:
        return None
    defenses = tuple(_attribute_rate(enemy.attribute, attribute) for enemy in opponents)
    cards = cast(tuple[Card, ...], tuple(lookup[code] for code in codes))
    return Combatant(
        hp,
        atk,
        attack_rate,
        cards,
        tuple(Face(color, rates[color][0], tuple(hits[code])) for code, color in lookup.items()),
        rates["defence"][0],
        tuple(zip(cast(tuple[int, ...], incoming), defenses, strict=True)),
    )


def project_essence(owned: OwnedCraftEssence, raw: AtlasRow | None) -> Equipment | None:
    if raw is None:
        return None
    lb, level = _confirmed(owned.limit_break), _confirmed(owned.level)
    growth = raw.get("atkGrowth", ())
    if lb is None or level is None or not 1 <= level <= len(growth):
        return None
    atk = growth[level - 1]
    if (saved := _confirmed(owned.atk)) is not None and atk != saved:
        return None
    skills = raw.get("skills", ())
    qualified = [row["condLimitCount"] for row in skills if row["condLimitCount"] <= lb]
    fns = [
        fn
        for row in skills
        if qualified and row["condLimitCount"] == max(qualified)
        for fn in row["functions"]
    ]
    effects = _functions(fns, 1)
    if effects is None:
        return None
    hp_growth = raw.get("hpGrowth", ())
    hp = hp_growth[level - 1] if level <= len(hp_growth) else 0
    if (saved_hp := _confirmed(owned.hp)) is not None and hp != saved_hp:
        return None
    return Equipment(owned.id, raw["name"], raw["cost"], atk, effects, hp)
