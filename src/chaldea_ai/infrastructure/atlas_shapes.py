from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from chaldea_ai.application.contracts import ApplicationError
from chaldea_ai.domain.catalog import CatalogSnapshot
from chaldea_ai.domain.game_data import (
    CardFactors,
    EnemyFacts,
    EssenceFacts,
    MaterialFacts,
    NPVariant,
    QuestFacts,
    QuestWave,
    RegionalRules,
    ServantFacts,
    SkillVariant,
    SourceEvidence,
)
from chaldea_ai.domain.mechanics import NPConstants
from chaldea_ai.infrastructure.atlas_archive import ArchiveBatch


class _Shape(BaseModel):
    model_config = ConfigDict(strict=True)


class _Card(_Shape):
    adjustAtk: int
    adjustTdGauge: int


class _Value(_Shape):
    model_config = ConfigDict(strict=True, extra="allow")
    Value: int | None = None
    Rate: int | None = None


class _Function(_Shape):
    funcType: str
    funcTargetType: str | None = None
    svals: list[_Value] = Field(default_factory=list)


class _Skill(_Shape):
    id: int
    num: int
    strengthStatus: int
    condQuestId: int
    condQuestPhase: int
    coolDown: list[int]
    functions: list[_Function]


class _Append(_Shape):
    num: int
    skill: _Skill


class _NPGain(_Shape):
    np: list[int]


class _NP(_Shape):
    id: int
    card: str | int
    strengthStatus: int
    condQuestId: int
    condQuestPhase: int
    npDistribution: list[int]
    npGain: _NPGain
    functions: list[_Function]
    releaseConditions: list[object] | None = None


class _Servant(_Shape):
    id: int
    className: str
    attribute: str
    cost: int
    skills: list[_Skill]
    classPassive: list[_Skill]
    appendPassive: list[_Append]
    noblePhantasms: list[_NP]
    type: str | None = None
    collectionNo: int | None = None


class _LevelCaps(_Shape):
    ascension: dict[str, int]


class _AscensionAdd(_Shape):
    lvMax: _LevelCaps | None = None


class _Essence(_Shape):
    id: int
    cost: int
    atkGrowth: list[int]
    skills: list[object]
    type: str
    flag: str
    flags: list[str]
    ascensionAdd: _AscensionAdd


class _EnemyType(_Shape):
    className: str
    attribute: str


class _ServerModifiers(_Shape):
    tdRate: int | None = None


class _Enemy(_Shape):
    deckId: int
    hp: int
    adjustHp: int | None = None
    svt: _EnemyType
    serverMod: _ServerModifiers | None = None
    enemyScript: dict[str, object] | None = None
    originalEnemyScript: dict[str, object] | None = None


class _Stage(_Shape):
    wave: int
    enemies: list[_Enemy]
    fieldAis: list[object] | None = None
    call: list[object] | None = None
    originalScript: dict[str, object] | None = None


class _Quest(_Shape):
    id: int
    phase: int
    enemyHash: str | None = None
    availableEnemyHashes: list[str] = Field(default_factory=list)
    consumeType: str
    consume: int
    openedAt: int | None = None
    closedAt: int | None = None
    releaseConditions: list[object] | None = None
    restrictions: list[object] | None = None
    phaseScripts: list[object] | None = None
    stages: list[_Stage]


class _Material(_Shape):
    id: int
    name: str
    type: str
    startedAt: int | None = None
    endedAt: int | None = None


_items = TypeAdapter(list[_Material])
_card_table = TypeAdapter(dict[str, dict[str, _Card]])
_rate_table = TypeAdapter(dict[str, int])
_relation_table = TypeAdapter(dict[str, dict[str, int]])
_constants_table = TypeAdapter(dict[str, object])


def source(batch: ArchiveBatch, family: str) -> SourceEvidence:
    record = next((item for item in batch.manifest.sources if item.family == family), None)
    if record is None:
        raise ApplicationError(f"Missing Atlas evidence for {family}.")
    return SourceEvidence(record.family, record.url, record.sha256, batch.manifest.revision)


def rules(snapshot: CatalogSnapshot, batch: ArchiveBatch) -> RegionalRules:
    try:
        classes = _rate_table.validate_json(batch.responses["class-attack"], strict=True)
        affinity = _relation_table.validate_json(batch.responses["class-affinity"], strict=True)
        attributes = _relation_table.validate_json(
            batch.responses["attribute-affinity"], strict=True
        )
        cards = _card_table.validate_json(batch.responses["cards"], strict=True)
        constants = _constants_table.validate_json(batch.responses["constants"], strict=True)
        selected = {card: cards[str(card)]["1"] for card in (1, 2, 3)}
        random_min = constants["ATTACK_RATE_RANDOM_MIN"]
        random_max = constants["ATTACK_RATE_RANDOM_MAX"]
        overkill = constants["OVER_KILL_NP_RATE"]
        if type(random_min) is not int or type(random_max) is not int or type(overkill) is not int:
            raise ApplicationError("Atlas returned non-integer NP constants.")
    except (ValidationError, KeyError) as exc:
        raise ApplicationError("Atlas returned incompatible regional mechanics tables.") from exc
    if not classes or not affinity or not attributes:
        raise ApplicationError("Atlas returned empty mechanics tables.")
    return RegionalRules(
        snapshot.region,
        snapshot.snapshot_id,
        NPConstants(random_min, random_max, overkill),
        classes,
        affinity,
        attributes,
        {card: CardFactors(row.adjustAtk, row.adjustTdGauge) for card, row in selected.items()},
        tuple(
            source(batch, family)
            for family in (
                "class-attack",
                "class-affinity",
                "attribute-affinity",
                "cards",
                "constants",
            )
        ),
    )


def servant(catalog_id: str, batch: ArchiveBatch) -> ServantFacts:
    def skill(row: _Skill, slot: int) -> SkillVariant:
        values: tuple[int | None, ...] = ()
        if len(row.functions) == 1:
            effect = row.functions[0]
            if effect.funcType == "gainNp" and effect.funcTargetType == "self":
                values = tuple(
                    value.Value if value.Rate == 1000 and not value.model_extra else None
                    for value in effect.svals
                )
        return SkillVariant(
            row.id,
            slot,
            row.strengthStatus,
            row.condQuestId or None,
            row.condQuestPhase or None,
            tuple(row.coolDown),
            tuple(fn.funcType for fn in row.functions),
            values,
        )

    try:
        row = _Servant.model_validate_json(batch.responses["servant-detail"])
    except ValidationError as exc:
        raise ApplicationError("Atlas returned incompatible Servant effect definitions.") from exc
    if str(row.id) != catalog_id:
        raise ApplicationError("Atlas returned an unexpected Servant for the mechanics archive.")
    nps = []
    for np in row.noblePhantasms:
        damage = [fn for fn in np.functions if fn.funcType == "damageNp"]
        irrelevant: tuple[str, ...] = ()
        if (
            np.functions
            and np.functions[0].funcType == "damageNp"
            and all(
                (fn.funcType, fn.funcTargetType)
                in {("gainHp", "self"), ("gainHp", "ptAll"), ("gainStar", "self")}
                for fn in np.functions[1:]
            )
        ):
            irrelevant = tuple(fn.funcType for fn in np.functions[1:])
        nps.append(
            NPVariant(
                np.id,
                int(np.card) if str(np.card).isascii() and str(np.card).isdecimal() else None,
                np.strengthStatus,
                np.condQuestId or None,
                np.condQuestPhase or None,
                tuple(np.npDistribution),
                tuple(np.npGain.np),
                tuple(
                    value.Value if value.Rate == 1000 and not value.model_extra else None
                    for value in damage[0].svals
                )
                if len(damage) == 1
                else (),
                tuple(fn.funcType for fn in np.functions),
                bool(np.releaseConditions) if np.releaseConditions is not None else None,
                damage[0].funcTargetType if len(damage) == 1 else None,
                irrelevant,
            )
        )
    return ServantFacts(
        catalog_id,
        row.className,
        row.attribute,
        row.cost,
        tuple(skill(item, item.num) for item in row.skills),
        tuple(skill(item, item.num) for item in row.classPassive),
        tuple(skill(item.skill, item.num) for item in row.appendPassive),
        tuple(nps),
        source(batch, "servant-detail"),
        row.type in {"normal", "heroine"} and row.collectionNo > 0
        if row.type is not None and row.collectionNo is not None
        else None,
    )


def essence(catalog_id: str, batch: ArchiveBatch) -> EssenceFacts:
    try:
        row = _Essence.model_validate_json(batch.responses["essence-detail"])
    except ValidationError as exc:
        raise ApplicationError("Atlas returned incompatible Craft Essence definitions.") from exc
    if str(row.id) != catalog_id:
        raise ApplicationError("Atlas returned an unexpected Craft Essence.")
    limits = row.ascensionAdd.lvMax
    caps = (
        {
            int(key): value
            for key, value in limits.ascension.items()
            if key.isascii() and key.isdecimal()
        }
        if limits is not None
        else {}
    )
    return EssenceFacts(
        catalog_id,
        row.cost,
        tuple(row.atkGrowth),
        bool(row.skills),
        source(batch, "essence-detail"),
        caps,
        row.type == "servantEquip" and row.flag == "normal" and not row.flags,
    )


def _script_state(*parts: object | None) -> bool | None:
    if any(parts):
        return True
    if any(part is None for part in parts):
        return None
    return False


def quest(quest_id: int, phase: int, batch: ArchiveBatch) -> QuestFacts:
    try:
        row = _Quest.model_validate_json(batch.responses["quest-phase"])
    except ValidationError as exc:
        raise ApplicationError("Atlas returned an incompatible quest phase.") from exc
    if (row.id, row.phase) != (quest_id, phase):
        raise ApplicationError("Atlas returned a different quest ID or phase.")
    return QuestFacts(
        row.id,
        row.phase,
        row.enemyHash,
        tuple(row.availableEnemyHashes),
        row.consumeType,
        row.consume,
        row.openedAt,
        row.closedAt,
        bool(row.releaseConditions) if row.releaseConditions is not None else None,
        bool(row.restrictions) if row.restrictions is not None else None,
        bool(row.phaseScripts) if row.phaseScripts is not None else None,
        tuple(
            QuestWave(
                stage.wave,
                tuple(
                    EnemyFacts(
                        enemy.deckId,
                        enemy.svt.className,
                        enemy.svt.attribute,
                        enemy.hp,
                        enemy.adjustHp,
                        enemy.serverMod.tdRate if enemy.serverMod else None,
                        _script_state(enemy.enemyScript, enemy.originalEnemyScript),
                    )
                    for enemy in stage.enemies
                ),
                _script_state(stage.fieldAis, stage.call, stage.originalScript),
            )
            for stage in row.stages
        ),
        source(batch, "quest-phase"),
    )


def materials(batch: ArchiveBatch) -> tuple[MaterialFacts, ...]:
    try:
        items = _items.validate_json(batch.responses["materials"])
    except ValidationError as exc:
        raise ApplicationError("Atlas returned an incompatible material catalog.") from exc
    return tuple(
        MaterialFacts(item.id, item.name, item.type, item.startedAt, item.endedAt) for item in items
    )
