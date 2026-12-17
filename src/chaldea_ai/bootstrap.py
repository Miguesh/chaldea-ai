import os
from dataclasses import dataclass
from pathlib import Path

from chaldea_ai.application.account_vision import AccountVisionImport
from chaldea_ai.application.accounts import AccountService
from chaldea_ai.application.guidance import GuidanceService
from chaldea_ai.application.intelligence import RegionalIntelligence
from chaldea_ai.application.planning import PlanningService
from chaldea_ai.application.scans import ScannerService
from chaldea_ai.application.story_setup import StorySetup
from chaldea_ai.application.verified_planning import VerifiedPlanningService
from chaldea_ai.infrastructure.artwork_catalog import ArtworkCatalog, registry_path
from chaldea_ai.infrastructure.atlas import AtlasCatalogProvider
from chaldea_ai.infrastructure.atlas_advanced_quests import AtlasAdvancedQuests
from chaldea_ai.infrastructure.atlas_archive import AtlasArchive
from chaldea_ai.infrastructure.atlas_exports import AtlasExports
from chaldea_ai.infrastructure.atlas_story import AtlasStory
from chaldea_ai.infrastructure.database import Database
from chaldea_ai.infrastructure.essence_catalog import EssenceCatalog
from chaldea_ai.infrastructure.private_exhibition import ExhibitionConfig, PrivateExhibition
from chaldea_ai.infrastructure.quest_model import ConfiguredQuestModel, QuestModelConfig
from chaldea_ai.infrastructure.synthetic import SyntheticCatalogProvider
from chaldea_ai.infrastructure.vision_catalog import LocalVisionCatalog
from chaldea_ai.infrastructure.vision_jobs import VisionJobs
from chaldea_ai.infrastructure.vision_outfits import OutfitIndex
from chaldea_ai.infrastructure.vision_video import RecordingFolder


@dataclass(frozen=True, slots=True)
class Runtime:
    database: Database
    accounts: AccountService
    demo_catalog: SyntheticCatalogProvider
    atlas_catalog: AtlasCatalogProvider
    atlas_archive: AtlasArchive
    atlas_exports: AtlasExports
    essences: EssenceCatalog
    scanner: ScannerService
    planning: PlanningService
    intelligence: RegionalIntelligence
    guidance: GuidanceService
    verified_planning: VerifiedPlanningService
    vision: VisionJobs
    story: StorySetup
    story_source: AtlasStory
    exhibition: PrivateExhibition
    advanced_quests: AtlasAdvancedQuests
    quest_model: ConfiguredQuestModel


def create_runtime(
    db_path: Path | None = None,
    *,
    atlas_root: Path | None = None,
    recordings_root: Path | None = None,
) -> Runtime:
    if db_path is None:
        configured = os.environ.get("CHALDEA_DB")
        db_path = Path(configured) if configured else Path(".chaldea", "chaldea.sqlite3")
    database = Database(db_path.expanduser().resolve())
    archive = AtlasArchive(database.path.with_name(f"{database.path.name}.atlas.sqlite3"))
    planning = PlanningService(database.transaction)
    accounts = AccountService(database.transaction)
    provider = AtlasCatalogProvider(archive=archive)
    exports = AtlasExports(
        atlas_root or Path(os.environ.get("CHALDEA_ATLAS_ROOT", "data/atlas/NA")),
        ArtworkCatalog(registry_path(database.path)),
    )
    vision_work = database.path.with_name(f"{database.path.name}.vision")
    recordings = recordings_root or Path(os.environ.get("CHALDEA_RECORDINGS", "cuenta_mia"))
    story_source = AtlasStory(exports)
    essences = EssenceCatalog(exports)
    return Runtime(
        database,
        accounts,
        SyntheticCatalogProvider(),
        provider,
        archive,
        exports,
        essences,
        ScannerService(database.transaction),
        planning,
        RegionalIntelligence(database.transaction),
        GuidanceService(database.transaction, planning),
        VerifiedPlanningService(accounts, planning, provider),
        VisionJobs(
            RecordingFolder(recordings),
            vision_work,
            LocalVisionCatalog(exports, vision_work / "index"),
            accounts,
            AccountVisionImport(database.transaction),
            OutfitIndex(exports),
        ),
        StorySetup(database.transaction, story_source),
        story_source,
        PrivateExhibition(
            ExhibitionConfig.from_environment(),
            database.path.with_name(f"{database.path.name}.exhibition"),
        ),
        AtlasAdvancedQuests(exports, database.path.parent / "advanced-quests"),
        ConfiguredQuestModel(QuestModelConfig.from_environment()),
    )
