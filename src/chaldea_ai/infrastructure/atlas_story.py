"""Select currently released story chapters from the pinned regional Atlas export."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from chaldea_ai.application.contracts import NotFound
from chaldea_ai.application.story_setup import Chapter, StoryRelease
from chaldea_ai.domain.catalog import Region
from chaldea_ai.infrastructure.atlas_exports import AtlasExports, export_rows
from chaldea_ai.infrastructure.atlas_local_art import AtlasLocalArt

_ARCS = {1: "Singularities", 2: "Epic of Remnant", 3: "Cosmos in the Lostbelt", 4: "Ordeal Call"}


class AtlasStory:
    def __init__(self, exports: AtlasExports) -> None:
        self.exports = exports
        self.art = AtlasLocalArt(exports.root)
        self._cached: tuple[str, StoryRelease, dict[int, Path]] | None = None

    def load(self, region: Region) -> StoryRelease:
        local = self.exports.installed() if region == Region.NA else None
        if local is None:
            return StoryRelease(region, "", ())
        folder, inventory = local
        media = self.art.inventory(inventory.revision)
        key = f"{folder}/{media.stat().st_mtime_ns if media else 0}"
        if self._cached and self._cached[0] == key:
            return self._cached[1]
        artwork: dict[int, Path] = {}
        chapters = []
        rows: Iterator[dict[str, Any]] = export_rows(folder / "exports" / "nice_war.json")
        for row in rows:
            if "mainScenario" not in row.get("flags", ()) or not row.get("lastQuestId"):
                continue
            quests = (quest for spot in row.get("spots", ()) for quest in spot.get("quests", ()))
            if not any(
                quest.get("type") == "main"
                and 0
                < quest.get("openedAt", 0)
                <= inventory.provider_timestamp
                < quest.get("closedAt", 0)
                for quest in quests
            ):
                continue
            ident = int(row["id"])
            name, title = str(row["name"]), str(row.get("longName") or row["name"])
            if title.strip() in {"", "-"}:
                continue
            if media:
                for url in (row.get("banner"), *(m.get("mapImage") for m in row.get("maps", ()))):
                    if isinstance(url, str):
                        try:
                            artwork[ident] = self.art.resolve_source(media, inventory.revision, url)
                            break
                        except NotFound:
                            continue
            chapter = Chapter(
                ident,
                _ARCS.get(ident // 100, "Other story chapters"),
                title,
                name,
                int(row["priority"]),
                "isWarIconFree" in row.get("flags", ()),
                int(row["lastQuestId"]),
                ident in artwork,
            )
            chapters.append(chapter)
        release = StoryRelease(
            region, inventory.revision, tuple(sorted(chapters, key=lambda row: row.priority))
        )
        self._cached = key, release, artwork
        return release

    def image(self, region: Region, ident: int) -> Path:
        release = self.load(region)
        if self._cached and self._cached[1] == release and (path := self._cached[2].get(ident)):
            return path
        raise NotFound("No installed banner is available for this regional story chapter.")
