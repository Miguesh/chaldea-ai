from dataclasses import replace
from datetime import UTC, datetime

import pytest

from chaldea_ai.application.planning import InputScope, PlanningData, _farm
from chaldea_ai.domain.catalog import Region
from chaldea_ai.domain.evidence import DomainError
from chaldea_ai.domain.progression import DropSample, FarmingQuest


def test_binary_drop_probability_and_count_mean_use_separate_estimators() -> None:
    sample = DropSample(
        "example", 10, 5, 20, "synthetic sample", Region.NA, datetime(2026, 1, 1, tzinfo=UTC), True
    )
    quest = FarmingQuest("q", "Synthetic test", 20, (sample,), 3, "matching event conditions")
    data = PlanningData(
        1, Region.NA, "synthetic-v1", "synthetic", InputScope.SYNTHETIC, farming=(quest,)
    )
    result = _farm(data, "example", None)[0]
    assert (result.hit_probability_estimate, result.mean_drops, result.estimated_ap_per_item) == (
        0.5,
        2.0,
        10.0,
    )
    assert result.hit_interval_95 == pytest.approx((0.2366, 0.7634), abs=0.0001)
    assert result.phase == 3 and result.accessible is None
    legacy = replace(quest, drops=(replace(sample, independent_runs=None),))
    assert _farm(replace(data, farming=(legacy,)), "example", None)[0].hit_interval_95 is None
    jp = replace(quest, drops=(replace(sample, region=Region.JP),))
    with pytest.raises(DomainError, match="planning region"):
        replace(data, farming=(jp,))
