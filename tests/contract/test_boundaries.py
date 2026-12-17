from dataclasses import replace
from datetime import datetime
from uuid import uuid4

import pytest

from chaldea_ai.application.accounts import AccountService
from chaldea_ai.application.contracts import Conflict, NotFound
from chaldea_ai.application.ports import Transaction
from chaldea_ai.domain.account import Account, MasterProfile
from chaldea_ai.domain.catalog import CatalogKind, CatalogReference, Region
from chaldea_ai.infrastructure.database import Database
from chaldea_ai.infrastructure.synthetic import (
    DEMO_SERVANT_ID,
    DEMO_SNAPSHOT_ID,
    SyntheticCatalogProvider,
)


@pytest.fixture
def transactions(db: Database) -> Transaction:
    return db.transaction


def test_account_repository_contract(transactions: Transaction) -> None:
    account = Account(MasterProfile(uuid4(), "Synthetic Master", Region.NA))
    with transactions(True) as repos:
        repos.accounts.add(account)
    with transactions(False) as repos:
        assert repos.accounts.get(account.profile.id) == account
        assert repos.accounts.list_profiles() == (account.profile,)
        with pytest.raises(NotFound):
            repos.accounts.get(uuid4())
    with pytest.raises(Conflict), transactions(True) as repos:
        repos.accounts.add(account)


@pytest.mark.parametrize("region", list(Region))
def test_provider_and_repository_keep_pinned_release(
    transactions: Transaction, instant: datetime, region: Region
) -> None:
    service = AccountService(transactions, clock=lambda: instant)
    provider = SyntheticCatalogProvider()
    release = service.load_catalog(provider, region)
    assert release.snapshot.region == region
    assert release.snapshot.synthetic
    assert service.load_catalog(provider, region) == release
    ref = CatalogReference(region, DEMO_SNAPSHOT_ID, CatalogKind.SERVANT, DEMO_SERVANT_ID)
    with transactions(False) as repos:
        assert repos.catalog.get_snapshot(region, DEMO_SNAPSHOT_ID) == release.snapshot
        entry = repos.catalog.get_entry(ref)
        assert entry in release.entries
    with pytest.raises(Conflict), transactions(True) as repos:
        repos.catalog.put_entry(replace(entry, name="Synthetic conflicting name"))


def test_application_does_not_substitute_jp_catalog_for_na(accounts: AccountService) -> None:
    accounts.load_catalog(SyntheticCatalogProvider(), Region.JP)
    profile = accounts.create("Synthetic NA Master", Region.NA)
    with pytest.raises(NotFound, match="NA/synthetic-v1"):
        accounts.add_servant(profile.id, DEMO_SERVANT_ID, DEMO_SNAPSHOT_ID)
    assert not accounts.get(profile.id).owned
