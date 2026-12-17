from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from chaldea_ai.application.contracts import ApplicationError
from chaldea_ai.application.planning import StrategyReport
from chaldea_ai.application.ports import Transaction
from chaldea_ai.domain.account import SpoilerPreference
from chaldea_ai.domain.catalog import CatalogEntry, Region


@dataclass(frozen=True, slots=True)
class JPDifference:
    entry: CatalogEntry
    evidence: str = "present-in-jp-snapshot-only"
    projected_na_date: None = None


@dataclass(frozen=True, slots=True)
class RegionalComparison:
    spoilers_hidden: bool
    entries: tuple[JPDifference, ...] = ()


class RegionalIntelligence:
    def __init__(self, transaction: Transaction) -> None:
        self._transaction = transaction

    def compare(self, account_id: UUID, na_snapshot: str, jp_snapshot: str) -> RegionalComparison:
        with self._transaction(False) as repositories:
            account = repositories.accounts.get(account_id)
            if account.profile.region != Region.NA:
                raise ApplicationError("JP-to-NA comparison is available for NA accounts.")
            if account.profile.spoiler_preference == SpoilerPreference.HIDE:
                return RegionalComparison(spoilers_hidden=True)
            na = repositories.catalog.get_snapshot(Region.NA, na_snapshot)
            jp = repositories.catalog.get_snapshot(Region.JP, jp_snapshot)
            if na.source_id != jp.source_id or na.synthetic != jp.synthetic:
                raise ApplicationError("Compare equivalent releases from the same provider.")
            na_entries = repositories.catalog.list_entries(Region.NA, na_snapshot)
            jp_entries = repositories.catalog.list_entries(Region.JP, jp_snapshot)
        existing = {(e.reference.kind, e.reference.catalog_id) for e in na_entries}
        return RegionalComparison(
            False,
            tuple(
                JPDifference(entry)
                for entry in jp_entries
                if (entry.reference.kind, entry.reference.catalog_id) not in existing
                and (entry.collection_number is None or entry.collection_number > 0)
            ),
        )


class ExplanationProvider(Protocol):
    def order(self, facts: dict[str, str]) -> tuple[str, ...]: ...


def explain(report: StrategyReport, provider: ExplanationProvider | None = None) -> tuple[str, ...]:
    facts = {"scope": f"The input evidence is {report.scope}."}
    if report.ranks:
        result = report.ranks[0]
        facts["turns"] = f"The top replay clears {result.replay.state.wave - 1} waves."
        facts["actions"] = f"The validated sequence uses {len(result.replay.steps)} actions."
        facts["cost"] = f"The team costs {result.cost} of the recorded limit {report.cost_limit}."
    else:
        facts["result"] = "The search returned no qualifying replay."
    if not report.search_complete:
        facts["coverage"] = "The search reached its work budget before covering every team."
    if provider is None:
        return tuple(facts.values())
    order = provider.order(dict(facts))
    if len(order) != len(facts) or set(order) != facts.keys():
        raise ApplicationError("The explanation provider returned an invalid set of evidence IDs.")
    return tuple(facts[key] for key in order)
