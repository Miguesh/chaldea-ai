from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class DomainError(ValueError):
    """A domain invariant was violated."""


def require_aware(timestamp: datetime) -> None:
    if timestamp.utcoffset() is None:
        raise DomainError("Timestamps must include a UTC offset.")


class EvidenceStatus(StrEnum):
    UNKNOWN = "unknown"
    OBSERVED = "observed"
    CONFIRMED = "confirmed"
    DERIVED = "derived"


class SourceType(StrEnum):
    MANUAL = "manual"
    IMPORT = "import"
    CALCULATION = "calculation"


@dataclass(frozen=True, slots=True)
class Provenance:
    source: SourceType
    observed_at: datetime
    import_session_id: UUID | None = None
    confidence: float | None = None
    observation_reference: str | None = None

    def __post_init__(self) -> None:
        require_aware(self.observed_at)
        if self.confidence is not None and not 0 <= self.confidence <= 1:
            raise DomainError("Recognition confidence must be between zero and one.")


@dataclass(frozen=True, slots=True)
class Evidence[T]:
    value: T | None = None
    status: EvidenceStatus = EvidenceStatus.UNKNOWN
    provenance: Provenance | None = None

    def __post_init__(self) -> None:
        if self.status == EvidenceStatus.UNKNOWN:
            if self.value is not None or self.provenance is not None:
                raise DomainError("Unknown evidence cannot carry a value or provenance.")
        elif self.value is None or self.provenance is None:
            raise DomainError("Known evidence requires a value and provenance.")

    @classmethod
    def confirmed(cls, value: T, at: datetime) -> "Evidence[T]":
        return cls(value, EvidenceStatus.CONFIRMED, Provenance(SourceType.MANUAL, at))


@dataclass(frozen=True, slots=True)
class Reconciliation[T]:
    current: Evidence[T]
    conflicting_observation: Evidence[T] | None = None


def reconcile_observation[T](current: Evidence[T], incoming: Evidence[T]) -> Reconciliation[T]:
    """Retain existing evidence when an automatic update disagrees."""
    if incoming.status not in {EvidenceStatus.OBSERVED, EvidenceStatus.UNKNOWN}:
        raise DomainError("Reconciliation expects an observation or an unknown value.")
    if incoming.status == EvidenceStatus.UNKNOWN:
        return Reconciliation(current)
    if current.status == EvidenceStatus.UNKNOWN:
        return Reconciliation(incoming)
    if current.value != incoming.value:
        return Reconciliation(current, incoming)
    return Reconciliation(current)
