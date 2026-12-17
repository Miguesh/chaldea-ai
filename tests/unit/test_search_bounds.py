from dataclasses import replace
from itertools import combinations
from uuid import UUID

from chaldea_ai.application.planning import _SearchWork, _teams
from chaldea_ai.domain.battle import Build, Member, NPOutcome, Scenario, Wave


def test_safe_team_pruning_matches_independent_exhaustive_oracle() -> None:
    equipment = UUID(int=99)
    members = [
        Member(
            UUID(int=i + 1),
            Build(
                str(i // 2),
                30,
                1,
                1 + i % 3,
                100,
                0,
                (NPOutcome(1 + i % 2, (8 if i < 6 else 1,), 0),),
                owned_id=UUID(int=i + 1),
                essence_id=equipment if i in (0, 3) else None,
            ),
        )
        for i in range(8)
    ]
    scenario = Scenario("fixture", (Wave((5,)), Wave((5,))), 2, tuple(m.build for m in members))
    expected = set()
    for a, b in combinations(members, 2):
        if (
            a.build.catalog_id != b.build.catalog_id
            and a.build.cost + b.build.cost <= 4
            and not (a.build.essence_id == b.build.essence_id == equipment)
            and {
                outcome.wave
                for m in (a, b)
                for outcome in m.build.outcomes
                if outcome.minimum_damage[0] >= 5
            }
            == {1, 2}
        ):
            expected.add(frozenset((a.owned_id, b.owned_id)))
    work = _SearchWork()
    actual = {frozenset(m.owned_id for m in team) for team in _teams(members, scenario, 4, work)}
    assert actual == expected
    assert work.pruned
    too_large = replace(scenario, team_size=3)
    assert list(_teams(members, too_large, 2, _SearchWork())) == []
