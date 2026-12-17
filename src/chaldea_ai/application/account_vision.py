"""Review and commit a locally observed roster in one account transaction."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID, uuid5

from chaldea_ai.application.contracts import ApplicationError, Conflict
from chaldea_ai.application.ports import Transaction
from chaldea_ai.domain.account import (
    Account,
    ActiveSkill,
    AppendProgress,
    AppendSkill,
    AppendState,
    OwnedCraftEssence,
    OwnedServant,
)
from chaldea_ai.domain.catalog import CatalogEntry, CatalogKind, CatalogReference, CatalogSnapshot
from chaldea_ai.domain.essence import EssenceGrowth
from chaldea_ai.domain.evidence import Evidence, EvidenceStatus, Provenance, SourceType
from chaldea_ai.domain.vision import SERVANT_STAT_SCREENS, Proposal, Screen

type Owned = OwnedServant | OwnedCraftEssence


@dataclass(frozen=True, slots=True)
class VisionEntry:
    entry: CatalogEntry
    active: tuple[str | None, ...] = ()
    append: tuple[str | None, ...] = ()
    active_variants: tuple[tuple[str, ...], ...] = ()
    essence_growth: EssenceGrowth | None = None


@dataclass(frozen=True, slots=True)
class ImportChoice:
    proposal_id: str
    catalog_id: str
    target: UUID | None = None
    add_separate_copy: bool = False
    overwrite: bool = False
    fields: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ImportChange:
    proposal_id: str
    copy_id: UUID
    name: str
    action: str
    fields: dict[str, int]


@dataclass(frozen=True, slots=True)
class AttributeCoverage:
    saved: int = 0
    proposed: int = 0
    shown_dash: int = 0


@dataclass(frozen=True, slots=True)
class AttributeDisagreement:
    proposal_id: str
    field: str
    saved: int
    detected: int
    crop: str


@dataclass(frozen=True, slots=True)
class AttributeDraft:
    roster_revision: str
    choices: tuple[ImportChoice, ...]
    coverage: dict[str, AttributeCoverage] = field(default_factory=dict)
    disagreements: tuple[AttributeDisagreement, ...] = ()


_SERVANT_FIELDS = {
    "level": (1, 120),
    "level_cap": (1, 120),
    "hp": (1, 99999),
    "atk": (1, 99999),
    "np_level": (1, 5),
}
_ESSENCE_FIELDS = {"level": (1, 100), "level_cap": (1, 100), "limit_break": (0, 4)}
ESSENCE_RECOVERY_PREFIX = "essence-recovery/"
ESSENCE_TIMELINE_PREFIX = f"{ESSENCE_RECOVERY_PREFIX}timeline/"
_ACTIVE_SLOTS = {f"skill_{index}": index - 1 for index in range(1, 4)}
_APPEND_SLOTS = {f"append_{index}": index - 1 for index in range(1, 6)}
_SKILL_FIELDS = _ACTIVE_SLOTS.keys() | _APPEND_SLOTS.keys()
_SERVANT_SOURCES = {
    "level": {Screen.LEVEL, Screen.SKILLS},
    "level_cap": {Screen.LEVEL, Screen.SKILLS},
    **{name: {screen} for name, screen in SERVANT_STAT_SCREENS.items()},
    "np_level": {Screen.APPEND},
    **{name: {Screen.SKILLS} for name in _ACTIVE_SLOTS},
    **{name: {Screen.APPEND} for name in _APPEND_SLOTS},
}


def accepts_servant_reading(name: str, value: int, screen: Screen) -> bool:
    if screen not in _SERVANT_SOURCES.get(name, ()):
        return False
    minimum, maximum = _SERVANT_FIELDS.get(name, (1, 10))
    return minimum <= value <= maximum


def accepts_essence_reading(name: str, value: int, screen: Screen) -> bool:
    if screen != Screen.ESSENCE or name not in _ESSENCE_FIELDS:
        return False
    minimum, maximum = _ESSENCE_FIELDS[name]
    return minimum <= value <= maximum


def _recovery_values(item: OwnedCraftEssence, entry: VisionEntry, row: Proposal) -> dict[str, int]:
    if row.conflicts or any(
        (saved := getattr(item, name)).value is not None and saved.value != value
        for name, value in row.values.items()
    ):
        return {}
    level = row.values.get("level", item.level.value)
    cap = row.values.get("level_cap", item.level_cap.value)
    breaks = row.values.get("limit_break", item.limit_break.value)
    growth = entry.essence_growth
    if growth is None or not growth.agrees(level, cap, breaks):
        return {}
    values = {
        name: value for name, value in row.values.items() if getattr(item, name).value is None
    }
    # Derivation requires a transcribed level on this copy, even if it was already saved.
    if level is not None and "level" in row.values and (stats := growth.stats(level, cap, breaks)):
        values.update(
            (name, value)
            for name, value in zip(("atk", "hp"), stats, strict=True)
            if getattr(item, name).value is None
        )
    return values


def _essence_group_ids(
    account_id: UUID,
    catalog: Mapping[tuple[CatalogKind, str], VisionEntry],
    rows: tuple[Proposal, ...],
) -> dict[str, set[UUID]]:
    groups: dict[str, set[UUID]] = defaultdict(set)
    for row in rows:
        entry = catalog.get((row.kind, row.catalog_id))
        if (
            row.id.startswith(ESSENCE_RECOVERY_PREFIX)
            and not row.id.startswith(ESSENCE_TIMELINE_PREFIX)
            and row.duplicate
            and entry is not None
        ):
            groups[row.catalog_id].add(vision_copy_id(account_id, entry.entry.reference, row.id))
    return groups


def suggest_essence_recovery(
    account: Account,
    catalog: Mapping[tuple[CatalogKind, str], VisionEntry],
    rows: tuple[Proposal, ...],
) -> AttributeDraft:
    copies: dict[str, list[OwnedCraftEssence]] = defaultdict(list)
    for copy in account.craft_essences:
        copies[copy.reference.catalog_id].append(copy)
    coverage = {
        name: AttributeCoverage(
            saved=sum(getattr(copy, name).value is not None for copy in account.craft_essences)
        )
        for name in (*_ESSENCE_FIELDS, "atk", "hp")
    }
    choices: list[ImportChoice] = []
    disagreements: list[AttributeDisagreement] = []
    groups = _essence_group_ids(account.profile.id, catalog, rows)
    now = datetime.now(UTC)
    for row in rows:
        matches = copies.get(row.catalog_id, [])
        entry = catalog.get((row.kind, row.catalog_id))
        if not row.id.startswith(ESSENCE_RECOVERY_PREFIX) or entry is None:
            continue
        if row.id.startswith(ESSENCE_TIMELINE_PREFIX):
            ident = vision_copy_id(account.profile.id, entry.entry.reference, row.id)
            if all(copy.id != ident for copy in matches):
                new_copy = OwnedCraftEssence(ident, entry.entry.reference, now, now)
                if fields := _recovery_values(new_copy, entry, row):
                    choices.append(
                        ImportChoice(row.id, row.catalog_id, add_separate_copy=True, fields=fields)
                    )
            continue
        if row.duplicate:
            ident = vision_copy_id(account.profile.id, entry.entry.reference, row.id)
            saved_ids = {copy.id for copy in matches}
            if ident in saved_ids or saved_ids - groups[row.catalog_id]:
                continue
            new_copy = OwnedCraftEssence(ident, entry.entry.reference, now, now)
            if fields := _recovery_values(new_copy, entry, row):
                choices.append(
                    ImportChoice(row.id, row.catalog_id, add_separate_copy=True, fields=fields)
                )
            continue
        if len(matches) != 1:
            continue
        item = matches[0]
        for name, value in row.values.items():
            saved = getattr(item, name).value
            if saved is not None and saved != value:
                crop = next(
                    obs.crop
                    for obs in row.observations
                    if any(t.field == name and t.reviewed for t in obs.fields)
                )
                disagreements.append(AttributeDisagreement(row.id, name, saved, value, crop))
        fields = _recovery_values(item, entry, row)
        if fields:
            choices.append(ImportChoice(row.id, row.catalog_id, target=item.id, fields=fields))
            for name in fields:
                coverage[name] = replace(coverage[name], proposed=coverage[name].proposed + 1)
    return AttributeDraft(roster_revision(account), tuple(choices), coverage, tuple(disagreements))


def vision_copy_id(account_id: UUID, reference: CatalogReference, proposal_id: str) -> UUID:
    return uuid5(
        account_id,
        f"vision/{reference.region}/{reference.kind}/{reference.catalog_id}/{proposal_id}",
    )


def suggest_reviewed_copies(
    account: Account,
    catalog: Mapping[tuple[CatalogKind, str], VisionEntry],
    rows: tuple[Proposal, ...],
    reviewed_ids: frozenset[str],
) -> AttributeDraft:
    owned: dict[str, set[UUID]] = defaultdict(set)
    for item in account.servants:
        owned[item.reference.catalog_id].add(item.id)
    groups: dict[str, list[tuple[Proposal, VisionEntry, UUID]]] = defaultdict(list)
    for row in rows:
        if row.id not in reviewed_ids or row.kind != CatalogKind.SERVANT:
            continue
        entry = catalog.get((row.kind, row.catalog_id))
        if entry is not None:
            ref = entry.entry.reference
            if ref.region == account.profile.region:
                groups[row.catalog_id].append(
                    (row, entry, vision_copy_id(account.profile.id, ref, row.id))
                )
    result = []
    for ident, copies in groups.items():
        existing = owned[ident]
        if existing - {copy_id for _, _, copy_id in copies}:
            continue
        for row, entry, copy_id in copies:
            if copy_id in existing:
                continue
            fields = {
                name: value
                for name, value in row.values.items()
                if name not in _SKILL_FIELDS or _skill_reference(entry, name)[1] is not None
            }
            result.append(ImportChoice(row.id, ident, add_separate_copy=True, fields=fields))
    return AttributeDraft(roster_revision(account), tuple(result))


def _skill_reference(entry: VisionEntry, field: str) -> tuple[bool, str | None]:
    is_append = field in _APPEND_SLOTS
    index = (_APPEND_SLOTS if is_append else _ACTIVE_SLOTS)[field]
    ids = entry.append if is_append else entry.active
    if not is_append and index < len(entry.active_variants) and entry.active_variants[index]:
        return False, str(index + 1)
    return is_append, ids[index] if index < len(ids) else None


def _active_skill_keys(entry: VisionEntry, field: str, primary: str) -> tuple[str, ...]:
    index = _ACTIVE_SLOTS[field]
    variants = entry.active_variants[index] if index < len(entry.active_variants) else ()
    return tuple(dict.fromkeys((primary, str(index + 1), *variants)))


def active_slot_evidence(
    item: OwnedServant, entry: VisionEntry | None
) -> tuple[tuple[Evidence[int], ...], ...]:
    """Read every recorded variant for each of the three active slots."""
    if entry is None or entry.entry.reference != item.reference:
        return (), (), ()
    active = {skill.skill_id: skill.level for skill in item.active_skills}
    readings = []
    for slot in _ACTIVE_SLOTS:
        _, primary = _skill_reference(entry, slot)
        keys = _active_skill_keys(entry, slot, primary) if primary else ()
        readings.append(tuple(active[key] for key in keys if key in active))
    return tuple(readings)


def roster_revision(account: Account) -> str:
    return sha256(
        "\n".join(
            sorted(f"{row.id}:{row.updated_at.isoformat()}" for row in account.owned)
        ).encode()
    ).hexdigest()


def _saved_attributes(item: OwnedServant, entry: VisionEntry | None) -> dict[str, int]:
    result: dict[str, int] = {}
    for name in _SERVANT_FIELDS:
        if (value := getattr(item, name).value) is not None:
            result[name] = value
    if entry is None or entry.entry.reference != item.reference:
        return result
    active = {skill.skill_id: skill.level.value for skill in item.active_skills}
    appends = {
        skill.skill_id: skill.progress.value.level or 0
        for skill in item.append_skills
        if skill.progress.value is not None
    }
    for name in _SKILL_FIELDS:
        append, ident = _skill_reference(entry, name)
        if ident is None:
            continue
        if append:
            value = appends.get(ident)
        else:
            value = next(
                (
                    active[key]
                    for key in _active_skill_keys(entry, name, ident)
                    if active.get(key) is not None
                ),
                None,
            )
        if value is not None:
            result[name] = value
    return result


def _observed_attributes(row: Proposal) -> tuple[dict[str, str], set[str]]:
    selected: dict[str, tuple[int, str]] = {}
    dashes: dict[str, set[str]] = defaultdict(set)
    disputed_copy = any(
        token.reviewed and token.field in SERVANT_STAT_SCREENS and token.field in row.conflicts
        for sighting in row.observations
        for token in sighting.fields
    )
    for sighting in row.observations:
        if sighting.identity != row.catalog_id:
            continue
        for token in sighting.fields:
            name = token.field
            if sighting.screen not in _SERVANT_SOURCES.get(name, ()) or name in row.conflicts:
                continue
            if name in SERVANT_STAT_SCREENS and (disputed_copy or not token.reviewed):
                continue
            strength = 101 if token.reviewed else token.quality or 0
            if token.raw == "-" and strength >= 43:
                dashes[name].add(sighting.crop)
            if token.value is None or row.values.get(name) != token.value:
                continue
            if name not in selected or selected[name][0] < strength:
                selected[name] = (strength, sighting.crop)
    return (
        {name: crop for name, (_, crop) in selected.items()},
        {name for name, crops in dashes.items() if len(crops) >= 2 and name not in selected},
    )


def _compatible_field(item: OwnedServant, entry: VisionEntry, name: str, value: int) -> bool:
    if name in _SERVANT_FIELDS:
        minimum, maximum = _SERVANT_FIELDS[name]
        return minimum <= value <= maximum
    if name in _SKILL_FIELDS and item.reference == entry.entry.reference:
        return bool(_skill_reference(entry, name)[1]) and 1 <= value <= 10
    return False


def _valid_level_pair(item: OwnedServant, values: dict[str, int]) -> None:
    level = values.get("level", item.level.value)
    cap = values.get("level_cap", item.level_cap.value)
    if level is not None and cap is not None and level > cap:
        values.pop("level", None)
        values.pop("level_cap", None)


def suggest_servant_attributes(
    account: Account,
    catalog: Mapping[tuple[CatalogKind, str], VisionEntry],
    rows: tuple[Proposal, ...],
    *,
    stats_only: bool = False,
) -> AttributeDraft:
    by_identity: dict[str, list[OwnedServant]] = defaultdict(list)
    coverage = {
        name: AttributeCoverage()
        for name in (SERVANT_STAT_SCREENS if stats_only else _SERVANT_SOURCES)
    }
    saved: dict[UUID, dict[str, int]] = {}
    for item in account.servants:
        by_identity[item.reference.catalog_id].append(item)
        previous = _saved_attributes(
            item, catalog.get((CatalogKind.SERVANT, item.reference.catalog_id))
        )
        saved[item.id] = previous
        for name in previous.keys() & coverage.keys():
            coverage[name] = replace(coverage[name], saved=coverage[name].saved + 1)
    choices = []
    disagreements = []
    for row in rows:
        if row.kind != CatalogKind.SERVANT or row.duplicate or not row.catalog_id:
            continue
        copies = by_identity.get(row.catalog_id, ())
        entry = catalog.get((row.kind, row.catalog_id))
        if len(copies) != 1 or entry is None:
            continue
        item = copies[0]
        if entry.entry.reference.region != item.reference.region:
            continue
        previous = saved[item.id]
        observed, dashed = _observed_attributes(row)
        fields = {}
        overwrite = False
        for name, crop in observed.items():
            value = row.values[name]
            if name not in coverage or not _compatible_field(item, entry, name, value):
                continue
            if name not in previous:
                fields[name] = value
            elif previous[name] != value:
                disagreements.append(
                    AttributeDisagreement(row.id, name, previous[name], value, crop)
                )
                if stats_only:
                    fields[name] = value
                    overwrite = True
        _valid_level_pair(item, fields)
        for name in fields.keys() - previous.keys():
            coverage[name] = replace(coverage[name], proposed=coverage[name].proposed + 1)
        for name in (dashed - previous.keys()) & coverage.keys():
            if name in _SKILL_FIELDS and _compatible_field(item, entry, name, 1):
                coverage[name] = replace(coverage[name], shown_dash=coverage[name].shown_dash + 1)
        if fields:
            choices.append(
                ImportChoice(
                    row.id, row.catalog_id, target=item.id, fields=fields, overwrite=overwrite
                )
            )
    return AttributeDraft(roster_revision(account), tuple(choices), coverage, tuple(disagreements))


def _apply_fields(
    item: Owned,
    entry: VisionEntry,
    choice: ImportChoice,
    row: Proposal,
    job: UUID,
    now: datetime,
) -> Owned:
    valid_stats = _SERVANT_FIELDS if isinstance(item, OwnedServant) else _ESSENCE_FIELDS
    stats: dict[str, Evidence[int]] = {}
    active = (
        {skill.skill_id: skill for skill in item.active_skills}
        if isinstance(item, OwnedServant)
        else {}
    )
    append = (
        {skill.skill_id: skill for skill in item.append_skills}
        if isinstance(item, OwnedServant)
        else {}
    )

    def evidence[T](name: str, value: T, current: Evidence[T]) -> Evidence[T]:
        if current.value == value:
            return current
        if current.status == EvidenceStatus.CONFIRMED and not choice.overwrite:
            raise Conflict(f"{entry.entry.name}: {name} already has a different confirmed value.")
        recorded = value.level if isinstance(value, AppendProgress) else value
        matching = (
            (101 if token.reviewed else token.quality or 0, obs.crop)
            for obs in row.observations
            for token in obs.fields
            if token.field == name
            and token.value == recorded
            and (not isinstance(item, OwnedServant) or obs.screen in _SERVANT_SOURCES[name])
            and (name not in SERVANT_STAT_SCREENS or token.reviewed)
        )
        _, crop = max(matching, key=lambda item: item[0], default=(0, None))
        return Evidence(
            value,
            EvidenceStatus.CONFIRMED,
            Provenance(
                SourceType.IMPORT if crop else SourceType.MANUAL,
                now,
                import_session_id=job,
                observation_reference=crop
                if name in SERVANT_STAT_SCREENS
                else crop or row.observations[0].crop,
            ),
        )

    for name, value in choice.fields.items():
        if row.id.startswith(ESSENCE_RECOVERY_PREFIX) and name in {"atk", "hp"}:
            observed = next(
                obs
                for obs in row.observations
                if any(t.reviewed and t.field == "level" for t in obs.fields)
            )
            stats[name] = Evidence(
                value,
                EvidenceStatus.DERIVED,
                Provenance(
                    SourceType.CALCULATION,
                    now,
                    import_session_id=job,
                    observation_reference=f"{entry.entry.content_reference}@{entry.entry.reference.snapshot_id}"
                    f"|level={row.values['level']}|crop={observed.crop}",
                ),
            )
        elif name in valid_stats:
            minimum, maximum = valid_stats[name]
            if not minimum <= value <= maximum:
                raise ApplicationError(f"{name} is out of range.")
            stats[name] = evidence(name, value, getattr(item, name))
        elif isinstance(item, OwnedServant) and name in _SKILL_FIELDS:
            append_field, skill_id = _skill_reference(entry, name)
            if not skill_id or not 1 <= value <= 10:
                raise ApplicationError(
                    f"{entry.entry.name}: no verified skill mapping or level for {name}."
                )
            if append_field:
                current_append = append.get(skill_id, AppendSkill(skill_id)).progress
                append[skill_id] = AppendSkill(
                    skill_id,
                    evidence(name, AppendProgress(AppendState.UNLOCKED, value), current_append),
                )
            else:
                existing = [
                    active[key]
                    for key in _active_skill_keys(entry, name, skill_id)
                    if key in active and active[key].level.value is not None
                ]
                if len(existing) > 1 and any(skill.level.value != value for skill in existing):
                    raise Conflict(
                        f"{entry.entry.name}: reconcile existing entries for {name} first."
                    )
                prior = existing[0] if existing else ActiveSkill(skill_id)
                skill_id = prior.skill_id
                current_active = prior.level
                active[skill_id] = ActiveSkill(skill_id, evidence(name, value, current_active))
        else:
            raise ApplicationError(f"Unsupported account field {name}.")

    if isinstance(item, OwnedServant):
        updated: Owned = replace(
            item,
            level=stats.get("level", item.level),
            level_cap=stats.get("level_cap", item.level_cap),
            hp=stats.get("hp", item.hp),
            atk=stats.get("atk", item.atk),
            np_level=stats.get("np_level", item.np_level),
            active_skills=tuple(active.values()),
            append_skills=tuple(append.values()),
        )
    else:
        development_changed = any(
            name in stats and stats[name].value != getattr(item, name).value
            for name in _ESSENCE_FIELDS
        )

        def combat_stat(name: str, current: Evidence[int]) -> Evidence[int]:
            return stats.get(
                name,
                Evidence()
                if development_changed and current.status == EvidenceStatus.DERIVED
                else current,
            )

        updated = replace(
            item,
            level=stats.get("level", item.level),
            level_cap=stats.get("level_cap", item.level_cap),
            limit_break=stats.get("limit_break", item.limit_break),
            atk=combat_stat("atk", item.atk),
            hp=combat_stat("hp", item.hp),
        )
    return item if updated == item else replace(updated, updated_at=now)


class AccountVisionImport:
    def __init__(self, transaction: Transaction) -> None:
        self._transaction = transaction

    def apply(
        self,
        account_id: UUID,
        job: UUID,
        snapshot: CatalogSnapshot,
        catalog: Mapping[tuple[CatalogKind, str], VisionEntry],
        proposals: tuple[Proposal, ...],
        choices: tuple[ImportChoice, ...],
        expected: str,
        *,
        commit: bool,
    ) -> tuple[ImportChange, ...]:
        if not choices:
            raise ApplicationError("Select at least one reviewed copy.")
        by_proposal = {row.id: row for row in proposals}
        if len({choice.proposal_id for choice in choices}) != len(choices):
            raise ApplicationError("A proposal can only be applied once per import.")
        now = datetime.now(UTC)
        essence_groups = _essence_group_ids(account_id, catalog, proposals)
        with self._transaction(commit) as repositories:
            account = repositories.accounts.get(account_id)
            if snapshot.region != account.profile.region:
                raise Conflict("The proposal and account use different regions.")
            if roster_revision(account) != expected:
                raise Conflict("The roster changed. Refresh the proposal before importing.")
            existing = {item.id: item for item in account.owned}
            used: set[UUID] = set()
            changes = []
            if commit:
                repositories.catalog.put_snapshot(snapshot)
            for choice in choices:
                row = by_proposal.get(choice.proposal_id)
                entry = catalog.get((row.kind, choice.catalog_id)) if row else None
                if row is None or entry is None:
                    raise ApplicationError(
                        "Choose a valid proposal and a catalog identity from this release."
                    )
                ref = entry.entry.reference
                ident = vision_copy_id(account_id, ref, row.id)
                imported = existing.get(ident)
                current = existing.get(choice.target) if choice.target is not None else imported
                if choice.target is not None and (
                    current is None
                    or (current.reference.kind, current.reference.catalog_id)
                    != (row.kind, choice.catalog_id)
                ):
                    raise Conflict(
                        "This target is no longer an owned copy of the selected identity."
                    )
                others = any(
                    (item.reference.kind, item.reference.catalog_id)
                    == (row.kind, choice.catalog_id)
                    for item in existing.values()
                )
                if current is None and (others or row.duplicate) and not choice.add_separate_copy:
                    raise Conflict(
                        "Select the existing target or explicitly confirm a separate copy."
                    )
                item: Owned = current or (
                    OwnedServant(ident, ref, now, now)
                    if row.kind == CatalogKind.SERVANT
                    else OwnedCraftEssence(ident, ref, now, now)
                )
                if row.id.startswith(ESSENCE_TIMELINE_PREFIX):
                    if (
                        not isinstance(item, OwnedCraftEssence)
                        or not row.duplicate
                        or choice.catalog_id != row.catalog_id
                        or current is not None
                        or choice.target is not None
                        or not choice.add_separate_copy
                        or choice.overwrite
                        or not choice.fields
                        or choice.fields != _recovery_values(item, entry, row)
                    ):
                        raise Conflict("Preview the verified timeline entry as a new copy.")
                elif row.id.startswith(ESSENCE_RECOVERY_PREFIX):
                    copies = {
                        copy.id
                        for copy in existing.values()
                        if isinstance(copy, OwnedCraftEssence)
                        and copy.reference.catalog_id == row.catalog_id
                    }
                    linked = (
                        current is not None and choice.target == current.id and len(copies) == 1
                    )
                    separate = (
                        current is None
                        and choice.target is None
                        and not copies - essence_groups.get(row.catalog_id, set())
                    )
                    if (
                        not isinstance(item, OwnedCraftEssence)
                        or choice.catalog_id != row.catalog_id
                        or choice.overwrite
                        or not choice.fields
                        or (row.duplicate and (not separate or not choice.add_separate_copy))
                        or (not row.duplicate and (not linked or choice.add_separate_copy))
                        or choice.fields != _recovery_values(item, entry, row)
                    ):
                        raise Conflict("Refresh the verified Craft Essence recovery proposal.")
                elif row.kind == CatalogKind.CRAFT_ESSENCE and choice.fields:
                    raise Conflict("Use Craft Essence recovery to import verified attributes.")
                if item.id in used:
                    raise Conflict("Two proposals target the same owned copy.")
                used.add(item.id)
                updated = _apply_fields(item, entry, choice, row, job, now)
                action = (
                    "add" if current is None else ("unchanged" if current == updated else "update")
                )
                if commit and action == "add":
                    repositories.catalog.put_entry(entry.entry)
                    repositories.accounts.add_owned(account_id, updated)
                elif commit and action == "update":
                    if isinstance(updated, OwnedServant):
                        repositories.accounts.update_servant(account_id, updated)
                    else:
                        repositories.accounts.update_essence(account_id, updated)
                existing[updated.id] = updated
                changes.append(
                    ImportChange(row.id, item.id, entry.entry.name, action, choice.fields)
                )
            return tuple(changes)
