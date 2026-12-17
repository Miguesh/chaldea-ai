"""Level and limit-break rules backed by one pinned Craft Essence record."""

from dataclasses import dataclass
from typing import Literal

type EssenceCategory = Literal["standard", "event", "bond", "gift", "experience", "other"]


@dataclass(frozen=True, slots=True)
class EssenceGrowth:
    category: EssenceCategory
    caps: tuple[int | None, ...]
    atk: tuple[int, ...]
    hp: tuple[int, ...]

    def agrees(self, level: int | None, cap: int | None, breaks: int | None) -> bool:
        if level is not None and cap is not None and level > cap:
            return False
        if breaks is None:
            return True
        if not 0 <= breaks < len(self.caps):
            return False
        expected = self.caps[breaks]
        return expected is None or (
            (cap is None or cap == expected) and (level is None or level <= expected)
        )

    def stats(self, level: int, cap: int | None, breaks: int | None) -> tuple[int, int] | None:
        if (
            self.category not in {"standard", "event", "bond"}
            or not 1 <= level <= min(len(self.atk), len(self.hp))
            or not self.agrees(level, cap, breaks)
            or (cap is not None and cap not in self.caps)
        ):
            return None
        return self.atk[level - 1], self.hp[level - 1]
