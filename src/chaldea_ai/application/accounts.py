from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

from chaldea_ai.application.contracts import (
    AccountExport,
    ApplicationError,
    CatalogProvider,
    CatalogRelease,
    Conflict,
    NotFound,
)
from chaldea_ai.application.ports import AccountRepository, CatalogRepository, Transaction
from chaldea_ai.domain.account import (
    Account,
    ActiveSkill,
    AppendProgress,
    AppendSkill,
    ClassScore,
    ClassScoreEffect,
    EssenceStat,
    MasterProfile,
    MysticCodeCapability,
    OwnedCraftEssence,
    OwnedServant,
    ServantStat,
    SpoilerPreference,
)
from chaldea_ai.domain.catalog import (
    CatalogEntry,
    CatalogKind,
    CatalogReference,
    CatalogSnapshot,
    Region,
)
from chaldea_ai.domain.evidence import Evidence


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _check_owned_version(current: datetime, expected: datetime | None) -> None:
    if expected is not None and expected != current:
        raise Conflict("This copy has changed. Refresh its details before editing.")


def _store_release(repository: CatalogRepository, release: CatalogRelease) -> None:
    repository.put_snapshot(release.snapshot)
    for entry in release.entries:
        repository.put_entry(entry)


def find_servant(repository: AccountRepository, account_id: UUID, servant_id: UUID) -> OwnedServant:
    account = repository.get(account_id)
    for item in account.servants:
        if item.id == servant_id:
            return item
    raise NotFound(f"Owned Servant {servant_id} was not found in this account.")


class AccountService:
    def __init__(
        self, transaction: Transaction, *, clock: Callable[[], datetime] = _utc_now
    ) -> None:
        self._transaction = transaction
        self._clock = clock

    def create(
        self,
        display_name: str,
        region: Region,
        *,
        spoilers: SpoilerPreference = SpoilerPreference.HIDE,
    ) -> MasterProfile:
        profile = MasterProfile(uuid4(), display_name.strip(), region, spoiler_preference=spoilers)
        with self._transaction(True) as repositories:
            repositories.accounts.add(Account(profile))
        return profile

    def list_profiles(self) -> tuple[MasterProfile, ...]:
        with self._transaction(False) as repositories:
            return repositories.accounts.list_profiles()

    def get(self, account_id: UUID) -> Account:
        with self._transaction(False) as repositories:
            return repositories.accounts.get(account_id)

    def edit_profile(
        self,
        account_id: UUID,
        *,
        name: str | None = None,
        story: str | None = None,
        cost_limit: int | None = None,
        spoilers: SpoilerPreference | None = None,
        preferences: tuple[str, ...] | None = None,
        objectives: tuple[str, ...] | None = None,
    ) -> MasterProfile:
        with self._transaction(True) as repositories:
            current = repositories.accounts.get(account_id).profile
            now = self._clock()
            updated = replace(
                current,
                display_name=current.display_name if name is None else name.strip(),
                story_progression=current.story_progression
                if story is None
                else Evidence.confirmed(story, now),
                team_cost_limit=current.team_cost_limit
                if cost_limit is None
                else Evidence.confirmed(cost_limit, now),
                spoiler_preference=current.spoiler_preference if spoilers is None else spoilers,
                preferences=current.preferences if preferences is None else preferences,
                development_objectives=current.development_objectives
                if objectives is None
                else objectives,
            )
            repositories.accounts.update_profile(updated)
        return updated

    def load_catalog(self, provider: CatalogProvider, region: Region) -> CatalogRelease:
        release = provider.load(region)
        if release.snapshot.region != region:
            raise ApplicationError("The provider returned a snapshot for a different region.")
        return self.import_catalog(release)

    def record_mystic_code(
        self, account_id: UUID, region: Region, capability: MysticCodeCapability, *, overwrite: bool
    ) -> MasterProfile:
        with self._transaction(True) as repositories:
            profile = repositories.accounts.get(account_id).profile
            if profile.region != region:
                raise Conflict("This Mystic Code does not belong to the account region.")
            owned = {item.catalog_id: item for item in profile.mystic_codes}
            current = owned.get(capability.catalog_id)
            if current is not None:
                contradicts = current.available.value != capability.available.value or (
                    current.level.value is not None
                    and capability.level.value is not None
                    and current.level.value != capability.level.value
                )
                if contradicts and not overwrite:
                    raise Conflict(
                        "Verify the change to the confirmed Mystic Code before replacing it."
                    )
                if capability.available.value and capability.level.value is None:
                    capability = replace(capability, level=current.level)
            owned[capability.catalog_id] = capability
            updated = replace(profile, mystic_codes=tuple(owned.values()))
            repositories.accounts.update_profile(updated)
            return updated

    def import_catalog(self, release: CatalogRelease) -> CatalogRelease:
        with self._transaction(True) as repositories:
            _store_release(repositories.catalog, release)
            stored = repositories.catalog.get_snapshot(
                release.snapshot.region, release.snapshot.snapshot_id
            )
        return replace(release, snapshot=stored)

    def catalog_snapshot(self, region: Region, snapshot_id: str) -> CatalogSnapshot:
        with self._transaction(False) as repositories:
            return repositories.catalog.get_snapshot(region, snapshot_id)

    def catalog_snapshots(self, region: Region) -> tuple[CatalogSnapshot, ...]:
        with self._transaction(False) as repositories:
            return repositories.catalog.list_snapshots(region)

    def servant_snapshot(
        self, account_id: UUID, servant_id: UUID
    ) -> tuple[OwnedServant, CatalogSnapshot]:
        with self._transaction(False) as repositories:
            owned = find_servant(repositories.accounts, account_id, servant_id)
            snapshot = repositories.catalog.get_snapshot(
                owned.reference.region, owned.reference.snapshot_id
            )
        return owned, snapshot

    def catalog_entries(
        self, region: Region, snapshot_id: str, *, kind: CatalogKind | None = None, name: str = ""
    ) -> tuple[CatalogEntry, ...]:
        with self._transaction(False) as repositories:
            repositories.catalog.get_snapshot(region, snapshot_id)
            entries = repositories.catalog.list_entries(region, snapshot_id)
        return tuple(
            entry
            for entry in entries
            if (kind is None or entry.reference.kind == kind)
            and name.casefold() in entry.name.casefold()
        )

    def add_servant(
        self,
        account_id: UUID,
        catalog_id: str,
        snapshot_id: str,
        *,
        level: int | None = None,
        unknown_append_ids: tuple[str, ...] = (),
    ) -> OwnedServant:
        with self._transaction(True) as repositories:
            profile = repositories.accounts.get(account_id).profile
            reference = CatalogReference(
                profile.region, snapshot_id, CatalogKind.SERVANT, catalog_id
            )
            repositories.catalog.get_entry(reference)
            now = self._clock()
            servant = OwnedServant(
                uuid4(),
                reference,
                now,
                now,
                level=Evidence.confirmed(level, now) if level is not None else Evidence(),
                append_skills=tuple(AppendSkill(skill_id) for skill_id in unknown_append_ids),
            )
            repositories.accounts.add_owned(account_id, servant)
        return servant

    def set_servant_level(self, account_id: UUID, servant_id: UUID, level: int) -> OwnedServant:
        return self.edit_servant(account_id, servant_id, {ServantStat.LEVEL: level})

    def edit_servant(
        self,
        account_id: UUID,
        servant_id: UUID,
        stats: Mapping[ServantStat, int],
        *,
        expected_updated_at: datetime | None = None,
    ) -> OwnedServant:
        if not stats:
            raise ApplicationError("Provide at least one Servant attribute.")
        with self._transaction(True) as repositories:
            servant = find_servant(repositories.accounts, account_id, servant_id)
            _check_owned_version(servant.updated_at, expected_updated_at)
            updated = servant.with_stats(stats, self._clock())
            repositories.accounts.update_servant(account_id, updated)
        return updated

    def edit_skill(
        self,
        account_id: UUID,
        servant_id: UUID,
        skill_id: str,
        progress: int | AppendProgress,
        *,
        expected_updated_at: datetime | None = None,
    ) -> OwnedServant:
        with self._transaction(True) as repositories:
            servant = find_servant(repositories.accounts, account_id, servant_id)
            _check_owned_version(servant.updated_at, expected_updated_at)
            now = self._clock()
            skill: ActiveSkill | AppendSkill
            if isinstance(progress, AppendProgress):
                skill = AppendSkill(skill_id, Evidence.confirmed(progress, now))
            else:
                skill = ActiveSkill(skill_id, Evidence.confirmed(progress, now))
            updated = servant.with_skill(skill, now)
            repositories.accounts.update_servant(account_id, updated)
        return updated

    def add_craft_essence(
        self,
        account_id: UUID,
        catalog_id: str,
        snapshot_id: str,
        *,
        level: int | None = None,
    ) -> OwnedCraftEssence:
        with self._transaction(True) as repositories:
            profile = repositories.accounts.get(account_id).profile
            reference = CatalogReference(
                profile.region, snapshot_id, CatalogKind.CRAFT_ESSENCE, catalog_id
            )
            repositories.catalog.get_entry(reference)
            now = self._clock()
            essence = OwnedCraftEssence(
                uuid4(),
                reference,
                now,
                now,
                level=Evidence.confirmed(level, now) if level is not None else Evidence(),
            )
            repositories.accounts.add_owned(account_id, essence)
        return essence

    def register_class_score(self, account_id: UUID, score: ClassScore) -> None:
        """Replace the recorded effect set for one class without touching other classes."""
        with self._transaction(True) as repositories:
            repositories.accounts.put_class_score(account_id, score)

    def set_class_score_effect(
        self, account_id: UUID, class_id: str, effect: ClassScoreEffect
    ) -> None:
        with self._transaction(True) as repositories:
            account = repositories.accounts.get(account_id)
            existing = next(
                (score for score in account.class_scores if score.class_id == class_id), None
            )
            effects = {item.effect_id: item for item in existing.effects} if existing else {}
            effects[effect.effect_id] = effect
            repositories.accounts.put_class_score(
                account_id, ClassScore(class_id, tuple(effects.values()))
            )

    def edit_essence(
        self,
        account_id: UUID,
        essence_id: UUID,
        stats: Mapping[EssenceStat, int],
        *,
        expected_updated_at: datetime | None = None,
    ) -> OwnedCraftEssence:
        if not stats:
            raise ApplicationError("Provide at least one Craft Essence attribute.")
        with self._transaction(True) as repositories:
            account = repositories.accounts.get(account_id)
            essence = next((item for item in account.craft_essences if item.id == essence_id), None)
            if essence is None:
                raise NotFound(f"Owned Craft Essence {essence_id} was not found in this account.")
            _check_owned_version(essence.updated_at, expected_updated_at)
            updated = essence.with_stats(stats, self._clock())
            repositories.accounts.update_essence(account_id, updated)
        return updated

    def export(self, account_id: UUID) -> AccountExport:
        with self._transaction(False) as repositories:
            account = repositories.accounts.get(account_id)
            groups: dict[tuple[Region, str], list[CatalogEntry]] = {}
            for ref in dict.fromkeys(item.reference for item in account.owned):
                entry = repositories.catalog.get_entry(ref)
                groups.setdefault((ref.region, ref.snapshot_id), []).append(entry)
            catalog = tuple(
                CatalogRelease(repositories.catalog.get_snapshot(*key), tuple(entries))
                for key, entries in groups.items()
            )
            return AccountExport(account, catalog)

    def remove_owned(self, account_id: UUID, owned_id: UUID, kind: CatalogKind) -> None:
        with self._transaction(True) as repositories:
            repositories.accounts.remove_owned(account_id, owned_id, kind)

    def restore(self, backup: AccountExport) -> MasterProfile:
        account = backup.account
        with self._transaction(True) as repositories:
            try:
                current = repositories.accounts.get(account.profile.id)
            except NotFound:
                current = None
            if current is not None and current != account:
                raise Conflict(f"Account {account.profile.id} already exists with different data.")
            for release in backup.catalog:
                _store_release(repositories.catalog, release)
            if current is None:
                repositories.accounts.add(account)
        return account.profile
