from dataclasses import replace
from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from chaldea_ai.domain.account import (
    Account,
    AppendProgress,
    AppendSkill,
    AppendState,
    MasterProfile,
    OwnedServant,
)
from chaldea_ai.domain.catalog import CatalogKind, CatalogReference, Region
from chaldea_ai.domain.evidence import (
    DomainError,
    Evidence,
    EvidenceStatus,
    Provenance,
    SourceType,
    reconcile_observation,
)


def make_servant(instant: datetime) -> OwnedServant:
    reference = CatalogReference(Region.NA, "synthetic-v1", CatalogKind.SERVANT, "demo")
    return OwnedServant(uuid4(), reference, instant, instant)


def test_append_progress_distinguishes_unknown_locked_and_unlocked(instant: datetime) -> None:
    locked = Evidence.confirmed(AppendProgress(AppendState.LOCKED), instant)
    unlocked = Evidence.confirmed(AppendProgress(AppendState.UNLOCKED, 3), instant)
    servant = replace(
        make_servant(instant),
        append_skills=(AppendSkill("lock", locked), AppendSkill("unlock", unlocked)),
    )
    assert servant.append_progress("absent") == Evidence()
    assert servant.append_progress("lock") == locked
    assert servant.append_progress("unlock") == unlocked
    with pytest.raises(DomainError, match="requires a positive level"):
        AppendProgress(AppendState.UNLOCKED)
    with pytest.raises(DomainError, match="has no level"):
        AppendProgress(AppendState.LOCKED, 0)


def test_level_update_preserves_identity_and_validates_cap(instant: datetime) -> None:
    servant = replace(make_servant(instant), level_cap=Evidence.confirmed(50, instant))
    later = instant + timedelta(seconds=1)
    updated = servant.with_level(40, later)
    assert (updated.id, updated.reference, updated.created_at) == (
        servant.id,
        servant.reference,
        instant,
    )
    assert updated.level == Evidence.confirmed(40, later)
    assert updated.updated_at == later
    with pytest.raises(DomainError, match="exceed"):
        servant.with_level(51, later)
    with pytest.raises(DomainError, match="at least 1"):
        servant.with_level(0, later)
    with pytest.raises(DomainError, match="integer"):
        servant.with_level(True, later)
    with pytest.raises(DomainError, match="UTC offset"):
        servant.with_level(40, later.replace(tzinfo=None))
    with pytest.raises(DomainError, match="last recorded update"):
        updated.with_level(40, instant)


def test_account_allows_duplicates_of_definition_with_distinct_owned_ids(instant: datetime) -> None:
    first, second = make_servant(instant), make_servant(instant)
    profile = MasterProfile(uuid4(), "Synthetic Master", Region.NA)
    assert Account(profile, (first, second)).servants == (first, second)
    with pytest.raises(DomainError, match="Duplicate owned instance"):
        Account(profile, (first, first))
    with pytest.raises(DomainError, match="account region"):
        Account(replace(profile, region=Region.JP), (first,))


def test_reconciliation_surfaces_conflict_and_preserves_confirmed(instant: datetime) -> None:
    current = Evidence.confirmed(4, instant)
    observed = Evidence(
        5, EvidenceStatus.OBSERVED, Provenance(SourceType.IMPORT, instant, uuid4(), 0.2)
    )
    result = reconcile_observation(current, observed)
    assert result.current == current
    assert result.conflicting_observation == observed
    assert reconcile_observation(Evidence(), observed).current == observed
    assert reconcile_observation(current, Evidence()).current == current
    assert (
        reconcile_observation(current, replace(observed, value=4)).conflicting_observation is None
    )


def test_evidence_requires_valid_status_and_provenance(instant: datetime) -> None:
    with pytest.raises(DomainError, match="Unknown"):
        Evidence(0)
    with pytest.raises(DomainError, match="requires a value and provenance"):
        Evidence(0, EvidenceStatus.OBSERVED)
    with pytest.raises(DomainError, match="UTC offset"):
        Provenance(SourceType.MANUAL, instant.replace(tzinfo=None))
    with pytest.raises(DomainError, match="confidence"):
        Provenance(SourceType.IMPORT, instant, confidence=float("nan"))
    assert Evidence.confirmed(0, instant).value == 0
