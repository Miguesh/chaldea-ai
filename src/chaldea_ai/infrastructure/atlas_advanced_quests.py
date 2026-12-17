"""Read the released Advanced Quest index and Servant roster metadata offline."""

from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Literal

from chaldea_ai.application.account_vision import VisionEntry
from chaldea_ai.application.contracts import NotFound
from chaldea_ai.application.quest_benchmark import (
    BenchAttacker,
    BenchTarget,
    TargetBenchmark,
    benchmark_targets,
)
from chaldea_ai.application.quest_planning import QuestAssessment
from chaldea_ai.application.quest_replay import Encounter, RosterProfile
from chaldea_ai.domain.account import Account
from chaldea_ai.domain.catalog import CatalogKind, Region
from chaldea_ai.domain.quest_replay import Opponent
from chaldea_ai.domain.quest_tactics import ClassMatchup, QuestEntry, ReviewedQuestPhase
from chaldea_ai.infrastructure.advanced_quest_manifest import ClassTable, PhaseRecord
from chaldea_ai.infrastructure.atlas_exports import AtlasExports, export_rows
from chaldea_ai.infrastructure.atlas_quest_data import (
    AtlasQuestData,
    QuestDataStatus,
    fetch_manifest,
)
from chaldea_ai.infrastructure.atlas_quest_replay import (
    CONSTANTS,
    AtlasRow,
    CopyProjection,
    _attribute_rate,
    project_copy,
    project_essence,
    replay_rows,
)
from chaldea_ai.infrastructure.synthetic import DEMO_SNAPSHOT_ID
from chaldea_ai.infrastructure.synthetic_quest import (
    DEMO_PHASE,
    DEMO_QUEST,
    demo_account,
    demo_encounter,
    demo_servants,
)
from chaldea_ai.infrastructure.vision_catalog import vision_entry

_ADVANCED_WAR = 1006
_SERVANT = CatalogKind.SERVANT


@dataclass(frozen=True, slots=True)
class QuestIndex:
    revision: str
    quests: tuple[QuestEntry, ...]
    dataset: Literal["atlas", "synthetic"]


@lru_cache(maxsize=3)
def _quests(path: Path, mtime_ns: int, timestamp: int) -> tuple[QuestEntry, ...]:
    war = next((row for row in export_rows(path) if row.get("id") == _ADVANCED_WAR), None)
    if war is None or not isinstance(spots := war.get("spots"), list):
        return ()
    quests = []
    for spot in spots:
        for row in spot.get("quests", ()):
            if not 0 < row.get("openedAt", 0) <= timestamp < row.get("closedAt", 0):
                continue
            phases = tuple(row.get("phasesWithEnemies", ()))
            if row.get("consumeType") != "ap" or not phases:
                continue
            flags = row.get("flags", ())
            quests.append(
                QuestEntry(
                    row["id"],
                    row["name"],
                    phases,
                    row["consume"],
                    row["recommendLv"],
                    "eventDeckNoSupport" in flags,
                    "noContinue" in flags,
                )
            )
    return tuple(quests)


@lru_cache(maxsize=3)
def _servants(
    path: Path, mtime_ns: int, revision: str
) -> dict[tuple[CatalogKind, str], VisionEntry]:
    return {
        (_SERVANT, entry.entry.reference.catalog_id): entry
        for row in export_rows(path)
        if (
            entry := vision_entry(
                Region.NA, f"atlas-nice-v1-{revision}", _SERVANT, "nice_servant", row
            )
        )
        is not None
    }


class AtlasAdvancedQuests:
    def __init__(self, exports: AtlasExports, replay_archive: Path | None = None) -> None:
        self.exports = exports
        self.replay_archive = replay_archive
        self.data = AtlasQuestData(exports.root / "quest-data")

    def recorded_replay(self, quest: int, phase: int) -> str | None:
        if self.replay_archive is None:
            return None
        path = self.replay_archive / f"victory-{quest}-{phase}.json"
        try:
            if path.stat().st_size <= 2_000_000:
                return path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return None
        return None

    def index(self, region: Region) -> QuestIndex:
        installed = self.exports.installed() if region == Region.NA else None
        if installed is None:
            raise NotFound("Install the NA Atlas Library to open Advanced Quests.")
        folder, inventory = installed
        path = folder / "exports" / "nice_war.json"
        if not path.is_file():
            raise NotFound("The installed NA release has no War export.")
        return QuestIndex(
            inventory.revision,
            _quests(path, path.stat().st_mtime_ns, inventory.provider_timestamp),
            "atlas",
        )

    def index_for(self, account: Account) -> QuestIndex:
        if demo_account(account):
            return QuestIndex(DEMO_SNAPSHOT_ID, (DEMO_QUEST,), "synthetic")
        return self.index(account.profile.region)

    def install_data(
        self, *, download: bool, manifest: Path | None, profiles: Path | None
    ) -> QuestDataStatus:
        if download:
            index = self.index(Region.NA)
            return self.data.install(fetch_manifest(index.revision, index.quests))
        return self.data.import_files(manifest, profiles)

    def servants(
        self, revision: str, region: Region = Region.NA
    ) -> dict[tuple[CatalogKind, str], VisionEntry]:
        if revision == DEMO_SNAPSHOT_ID:
            return demo_servants(region)
        installed = self.exports.installed(revision)
        if installed is None:
            return {}
        folder, _ = installed
        path = folder / "exports" / "nice_servant.json"
        return _servants(path, path.stat().st_mtime_ns, revision) if path.is_file() else {}

    def _exports(self, revision: str, name: str) -> dict[str, AtlasRow]:
        installed = self.exports.installed(revision)
        if installed is None:
            raise NotFound("The pinned Atlas catalog is unavailable.")
        path = installed[0] / "exports" / name
        return replay_rows(path, path.stat().st_mtime_ns) if path.is_file() else {}

    def benchmark(
        self,
        revision: str,
        account: Account,
        assessment: QuestAssessment,
        record: PhaseRecord,
        table: ClassTable,
        roster_profile: RosterProfile,
    ) -> tuple[int, tuple[TargetBenchmark, ...]]:
        servants = self._exports(revision, "nice_servant.json")
        candidates = {row.copy_id: row for row in assessment.candidates}
        attackers = []
        neutral = (Opponent(1, "Benchmark target", 1, frozenset(), None),)
        for item in account.servants:
            candidate = candidates.get(item.id)
            raw = servants.get(item.reference.catalog_id)
            if candidate is None or raw is None or candidate.class_name is None:
                continue
            # An existing one-slot shape resolves the same skills and NP used by turn replays.
            projection = project_copy(
                item,
                replace(candidate, matchups=(ClassMatchup(1, 1000, 1000),)),
                raw,
                neutral,
                profile=roster_profile,
            )
            if (fighter := projection.fighter) and fighter.phantasm:
                attackers.append(
                    BenchAttacker(
                        fighter, fighter.phantasm, candidate.class_name, str(raw["attribute"])
                    )
                )
        targets = tuple(
            BenchTarget(
                wave.number,
                row.slot,
                row.label or row.name,
                row.class_name,
                row.hp,
                row.attribute,
                frozenset(row.traits),
                row.np_rate,
            )
            for wave in record.wave_data
            for row in wave.enemies
            if row.hp > 0
        )
        attributes = {
            (attacker, defender): _attribute_rate(attacker, defender)
            for attacker in {row.attribute for row in attackers}
            for defender in {row.attribute for row in targets}
        }
        return len(attackers), benchmark_targets(
            tuple(attackers),
            targets,
            table.outgoing,
            attributes,
            CONSTANTS,
        )

    def replay_data(
        self,
        revision: str,
        account: Account,
        assessment: QuestAssessment,
        roster_profile: RosterProfile = "saved",
    ) -> tuple[Encounter, tuple[CopyProjection, ...]]:
        if assessment.quest.id == DEMO_QUEST.id and revision == DEMO_SNAPSHOT_ID:
            return demo_encounter(assessment)
        profile = self.data.profile((assessment.quest.id, assessment.phase))
        if profile is None:
            raise NotFound("A compatible local replay profile is required for this Atlas phase.")
        servants, essences = (
            self._exports(revision, name) for name in ("nice_servant.json", "nice_equip.json")
        )
        candidates = {item.copy_id: item for item in assessment.candidates}
        opponents = profile.opponents
        rows = tuple(
            project_copy(
                item,
                candidates[item.id],
                servants.get(item.reference.catalog_id),
                opponents,
                profile.rules,
                profile.phase,
                roster_profile,
            )
            for item in account.servants
            if item.id in candidates
        )
        equipment = tuple(
            item
            for owned in account.craft_essences
            if (item := project_essence(owned, essences.get(owned.reference.catalog_id)))
            is not None
        )
        cap = assessment.team_cost_limit
        return Encounter(
            tuple(row.fighter for row in rows if row.fighter is not None),
            equipment,
            opponents,
            CONSTANTS,
            cap.value if cap.status == "confirmed" else None,
            profile.rules,
        ), rows

    def reviewed(
        self, quest: QuestEntry, phase: int, *, synthetic: bool = False
    ) -> ReviewedQuestPhase | None:
        if synthetic:
            return DEMO_PHASE if quest.id == DEMO_QUEST.id and phase in DEMO_QUEST.phases else None
        if (
            quest.no_support
            and quest.no_continue
            and (profile := self.data.profile((quest.id, phase)))
        ):
            return profile.phase
        return None
