from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from chaldea_ai.domain.evidence import DomainError, Evidence, require_aware


@dataclass(frozen=True, slots=True)
class LevelObservation:
    offset_ms: int
    value: int | None = None
    confidence: float | None = None

    def __post_init__(self) -> None:
        if self.offset_ms < 0 or (self.value is None) != (self.confidence is None):
            raise DomainError("Invalid scanned frame observation.")
        if self.value is not None and self.value < 1:
            raise DomainError("Observed level must be positive.")
        if self.confidence is not None and not 0 <= self.confidence <= 1:
            raise DomainError("Recognition confidence must be between zero and one.")


class ReviewState(StrEnum):
    PENDING = "pending"
    APPLIED = "applied"
    DISMISSED = "dismissed"


@dataclass(frozen=True, slots=True)
class LevelScan:
    id: UUID
    account_id: UUID
    servant_id: UUID
    created_at: datetime
    baseline: Evidence[int]
    observations: tuple[LevelObservation, ...]
    state: ReviewState = ReviewState.PENDING
    applied_level: int | None = None

    def __post_init__(self) -> None:
        require_aware(self.created_at)
        timestamps = tuple(item.offset_ms for item in self.observations)
        if not timestamps or tuple(sorted(set(timestamps))) != timestamps:
            raise DomainError("A scan needs frames with unique ascending timestamps.")
        if (self.state == ReviewState.APPLIED) != (self.applied_level is not None):
            raise DomainError("An applied scan must record its reviewed level.")

    def proposal(self) -> LevelObservation | None:
        return propose_level(self.observations)


def propose_level(observations: tuple[LevelObservation, ...]) -> LevelObservation | None:
    accepted = tuple(
        obs for obs in observations if obs.confidence is not None and obs.confidence >= 0.7
    )
    if len({obs.value for obs in accepted}) != 1:
        return None
    return max(accepted, key=lambda obs: obs.confidence or 0.0)


@dataclass(frozen=True, slots=True)
class ScanEvaluation:
    clips: int
    frames: int
    proposed: int
    exact_matches: int
    coverage: float
    accuracy_on_proposals: float | None


def evaluate_levels(
    samples: tuple[tuple[int, tuple[LevelObservation, ...]], ...],
) -> ScanEvaluation:
    if not samples or any(label < 1 for label, _ in samples):
        raise DomainError("Evaluation requires clips with positive level labels.")
    predicted = tuple(propose_level(frames) for _, frames in samples)
    proposed = sum(result is not None for result in predicted)
    exact = sum(
        result is not None and result.value == label
        for (label, _), result in zip(samples, predicted, strict=True)
    )
    return ScanEvaluation(
        len(samples),
        sum(len(frames) for _, frames in samples),
        proposed,
        exact,
        proposed / len(samples),
        exact / proposed if proposed else None,
    )
