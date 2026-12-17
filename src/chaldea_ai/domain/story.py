from dataclasses import dataclass
from enum import StrEnum

from chaldea_ai.domain.evidence import DomainError, Evidence


class ChapterState(StrEnum):
    COMPLETED = "completed"
    IN_PROGRESS = "in_progress"
    NOT_STARTED = "not_started"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ChapterProgress:
    chapter_id: int
    revision: str
    state: Evidence[ChapterState]

    def __post_init__(self) -> None:
        if self.chapter_id < 1 or not self.revision.strip():
            raise DomainError(
                "Chapter progression requires a regional chapter and source revision."
            )
