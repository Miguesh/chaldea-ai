from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from chaldea_ai.application.contracts import Conflict
from chaldea_ai.application.ports import Transaction
from chaldea_ai.domain.account import MasterProfile
from chaldea_ai.domain.catalog import Region
from chaldea_ai.domain.evidence import Evidence
from chaldea_ai.domain.story import ChapterProgress, ChapterState


@dataclass(frozen=True, slots=True)
class Chapter:
    id: int
    arc: str
    title: str
    name: str
    priority: int
    optional: bool
    last_quest_id: int
    artwork: bool


@dataclass(frozen=True, slots=True)
class StoryRelease:
    region: Region
    revision: str
    chapters: tuple[Chapter, ...]


class StorySource(Protocol):
    def load(self, region: Region) -> StoryRelease: ...


class StorySetup:
    def __init__(self, transaction: Transaction, source: StorySource) -> None:
        self._transaction = transaction
        self.source = source

    def save(
        self,
        account_id: UUID,
        revision: str,
        choices: Mapping[int, ChapterState],
        master_level: int | None,
        team_cost: int | None,
    ) -> MasterProfile:
        now = datetime.now(UTC)
        with self._transaction(True) as repositories:
            profile = repositories.accounts.get(account_id).profile
            release = self.source.load(profile.region)
            if revision != release.revision or not set(choices) <= {
                chapter.id for chapter in release.chapters
            }:
                raise Conflict(
                    "The chapter selection does not belong to the current regional release."
                )
            chapters = {chapter.chapter_id: chapter for chapter in profile.story_chapters}
            for chapter_id, state in choices.items():
                chapters[chapter_id] = ChapterProgress(
                    chapter_id, revision, Evidence.confirmed(state, now)
                )
            updated = replace(
                profile,
                story_chapters=tuple(chapters.values()),
                master_level=Evidence.confirmed(master_level, now)
                if master_level is not None
                else profile.master_level,
                team_cost_limit=Evidence.confirmed(team_cost, now)
                if team_cost is not None
                else profile.team_cost_limit,
            )
            repositories.accounts.update_profile(updated)
            return updated
