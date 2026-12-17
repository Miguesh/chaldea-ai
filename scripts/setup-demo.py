"""Add an explicitly fictional account to a local or container database."""

import argparse
from datetime import UTC, datetime
from uuid import UUID, uuid5

from chaldea_ai.application.contracts import AccountExport, CatalogRelease
from chaldea_ai.bootstrap import create_runtime
from chaldea_ai.domain.account import Account, MasterProfile, OwnedCraftEssence, OwnedServant
from chaldea_ai.domain.catalog import CatalogKind, CatalogSnapshot, Region
from chaldea_ai.domain.evidence import Evidence

NAMESPACE = UUID("fed2bfe3-534b-4ea7-af30-b25a74cd97aa")
STAMP = datetime(2026, 1, 1, tzinfo=UTC)
NA = Region.NA


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--atlas", action="store_true", help="Use an installed NA Atlas release.")
    args = parser.parse_args()
    runtime = create_runtime()
    runtime.database.initialize()
    if args.atlas:
        installed = runtime.atlas_exports.installed()
        if installed is None:
            parser.error("Run 'chaldea catalog atlas-exports' before the Atlas demo.")
        _, inventory = installed
        revision = inventory.revision
        by_id = runtime.advanced_quests.servants(revision)
        # Familiar units from the real catalog, in a fictional account.
        entries = tuple(
            by_id[(CatalogKind.SERVANT, catalog_id)].entry
            for catalog_id in ("201300", "201200", "202700", "300100", "501200", "504500")
        )
        snapshot = CatalogSnapshot(
            NA,
            entries[0].reference.snapshot_id,
            "atlas-academy",
            inventory.verified_at_utc,
            1,
            False,
            revision,
        )
        title = "Demo Advanced Quests"
        release = CatalogRelease(snapshot, entries)
    else:
        release = runtime.demo_catalog.load(NA)
        title = "Synthetic Demo"
    account_id = uuid5(NAMESPACE, release.snapshot.snapshot_id)
    if any(row.id == account_id for row in runtime.accounts.list_profiles()):
        print(f"{title}: {account_id}")
        return
    profile = MasterProfile(account_id, title, NA, team_cost_limit=Evidence.confirmed(114, STAMP))
    servants = tuple(
        OwnedServant(
            uuid5(account_id, entry.reference.catalog_id),
            entry.reference,
            STAMP,
            STAMP,
            level=Evidence.confirmed(50, STAMP),
            np_level=Evidence.confirmed(1, STAMP),
        )
        for entry in release.entries
        if entry.reference.kind is CatalogKind.SERVANT
    )
    essences = tuple(
        OwnedCraftEssence(
            uuid5(account_id, entry.reference.catalog_id), entry.reference, STAMP, STAMP
        )
        for entry in release.entries
        if entry.reference.kind is CatalogKind.CRAFT_ESSENCE
    )
    runtime.accounts.restore(AccountExport(Account(profile, servants, essences), (release,)))
    print(f"{title}: {account_id}")


if __name__ == "__main__":
    main()
