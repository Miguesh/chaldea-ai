from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from chaldea_ai.domain.evidence import DomainError, require_aware


class Region(StrEnum):
    NA = "NA"
    JP = "JP"


class CatalogKind(StrEnum):
    SERVANT = "servant"
    CRAFT_ESSENCE = "craft_essence"


@dataclass(frozen=True, slots=True)
class CatalogSnapshot:
    region: Region
    snapshot_id: str
    source_id: str
    retrieved_at: datetime
    schema_version: int
    synthetic: bool
    upstream_version: str | None = None

    def __post_init__(self) -> None:
        require_aware(self.retrieved_at)
        if (
            not self.snapshot_id.strip()
            or not self.source_id.strip()
            or type(self.schema_version) is not int
            or self.schema_version < 1
        ):
            raise DomainError("A snapshot requires identifiers and a positive schema version.")


@dataclass(frozen=True, slots=True)
class CatalogReference:
    region: Region
    snapshot_id: str
    kind: CatalogKind
    catalog_id: str

    def __post_init__(self) -> None:
        if not self.catalog_id.strip() or not self.snapshot_id.strip():
            raise DomainError("Catalog and snapshot identifiers cannot be blank.")


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    reference: CatalogReference
    name: str
    content_reference: str
    effective_from: datetime | None = None
    collection_number: int | None = None
    rarity: int | None = None
    class_name: str | None = None

    def __post_init__(self) -> None:
        if not self.name.strip() or not self.content_reference.strip():
            raise DomainError("A catalog entry requires a name and content provenance.")
        if self.effective_from is not None:
            require_aware(self.effective_from)
        for value in (self.collection_number, self.rarity):
            if value is not None and (type(value) is not int or value < 0):
                raise DomainError(
                    "Catalog collection number and rarity must be nonnegative integers."
                )
