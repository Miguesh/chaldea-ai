from datetime import UTC, datetime

from chaldea_ai.application.contracts import CatalogRelease
from chaldea_ai.domain.catalog import (
    CatalogEntry,
    CatalogKind,
    CatalogReference,
    CatalogSnapshot,
    Region,
)

DEMO_SNAPSHOT_ID = "synthetic-v1"
DEMO_SERVANT_ID = "demo-servant-001"
DEMO_ESSENCE_ID = "demo-essence-001"


class SyntheticCatalogProvider:
    def load(self, region: Region) -> CatalogRelease:
        snapshot = CatalogSnapshot(
            region,
            DEMO_SNAPSHOT_ID,
            "chaldea-synthetic",
            datetime(2026, 1, 1, tzinfo=UTC),
            schema_version=1,
            synthetic=True,
        )
        return CatalogRelease(
            snapshot,
            (
                CatalogEntry(
                    CatalogReference(
                        region, DEMO_SNAPSHOT_ID, CatalogKind.SERVANT, DEMO_SERVANT_ID
                    ),
                    "Synthetic Servant",
                    "synthetic:servant/001",
                ),
                CatalogEntry(
                    CatalogReference(
                        region,
                        DEMO_SNAPSHOT_ID,
                        CatalogKind.CRAFT_ESSENCE,
                        DEMO_ESSENCE_ID,
                    ),
                    "Synthetic Craft Essence",
                    "synthetic:craft-essence/001",
                ),
            ),
        )
