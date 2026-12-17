from dataclasses import dataclass
from typing import Protocol

from chaldea_ai.domain.account import Account
from chaldea_ai.domain.catalog import CatalogEntry, CatalogSnapshot, Region
from chaldea_ai.domain.evidence import DomainError

EXPORT_VERSION = 1


class ApplicationError(Exception):
    """A use case could not be completed."""


class NotFound(ApplicationError):
    """A requested record does not exist."""


class Conflict(ApplicationError):
    """A write conflicts with stored data."""


class MissingEvidence(ApplicationError):
    """Required input has not been confirmed or archived."""


@dataclass(frozen=True, slots=True)
class CatalogRelease:
    snapshot: CatalogSnapshot
    entries: tuple[CatalogEntry, ...]

    def __post_init__(self) -> None:
        references = {entry.reference for entry in self.entries}
        if len(references) != len(self.entries):
            raise DomainError("Duplicate catalog references in snapshot.")
        if any(
            (ref.region, ref.snapshot_id) != (self.snapshot.region, self.snapshot.snapshot_id)
            for ref in references
        ):
            raise DomainError("Every entry must belong to its declared snapshot.")


@dataclass(frozen=True, slots=True)
class AccountExport:
    account: Account
    catalog: tuple[CatalogRelease, ...]
    schema_version: int = EXPORT_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != EXPORT_VERSION:
            raise DomainError(f"Unsupported account export version {self.schema_version}.")
        snapshots = {
            (release.snapshot.region, release.snapshot.snapshot_id) for release in self.catalog
        }
        if len(snapshots) != len(self.catalog) or any(
            not release.entries for release in self.catalog
        ):
            raise DomainError("An export must contain distinct, referenced catalog snapshots.")
        references = {entry.reference for release in self.catalog for entry in release.entries}
        if references != {item.reference for item in self.account.owned}:
            raise DomainError(
                "An export must include exactly the catalog entries the account uses."
            )


class CatalogProvider(Protocol):
    def load(self, region: Region) -> CatalogRelease:
        """Return one immutable, normalized regional release."""
        ...
