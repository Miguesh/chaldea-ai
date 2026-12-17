"""Reproduce the candidate-generation benchmark on synthetic account copies."""

from itertools import combinations
from statistics import median
from time import perf_counter
from uuid import UUID

from chaldea_ai.application.planning import _SearchWork, _teams
from chaldea_ai.domain.battle import Build, Member, NPOutcome, Scenario, Wave


def main() -> None:
    builds = tuple(
        Build(str(i), 50, 1, 6 if i < 12 else 20, 100, 0, (NPOutcome(1 + i % 3, (100,), 0),))
        for i in range(30)
    )
    members = [Member(UUID(int=i + 1), builds[i // 4]) for i in range(len(builds) * 4)]
    scenario = Scenario("benchmark", (Wave((90,)),) * 3, 3, builds)

    def measured() -> tuple[float, float, int, int]:
        start = perf_counter()
        oracle = set()
        for team in combinations(members, 3):
            if sum(member.build.cost for member in team) > 18:
                continue
            if len({member.build.catalog_id for member in team}) != 3:
                continue
            if {outcome.wave for member in team for outcome in member.build.outcomes} != {1, 2, 3}:
                continue
            oracle.add(frozenset(member.owned_id for member in team))
        exhaustive_seconds = perf_counter() - start
        start = perf_counter()
        work = _SearchWork()
        pruned = {
            frozenset(member.owned_id for member in team)
            for team in _teams(members, scenario, 18, work)
        }
        pruned_seconds = perf_counter() - start
        assert oracle == pruned
        return exhaustive_seconds, pruned_seconds, len(pruned), work.pruned

    observations = [measured() for _ in range(3)]
    print(f"Candidates {len(members)}, eligible teams {observations[-1][2]}")
    print(f"Partial branches pruned {observations[-1][3]}")
    print(f"Median exhaustive generation {median(row[0] for row in observations):.4f} s")
    print(f"Median constrained generation {median(row[1] for row in observations):.4f} s")


if __name__ == "__main__":
    main()
