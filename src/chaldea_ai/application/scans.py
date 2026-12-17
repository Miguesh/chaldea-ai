from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

from chaldea_ai.application.accounts import find_servant
from chaldea_ai.application.contracts import ApplicationError, Conflict
from chaldea_ai.application.ports import Transaction
from chaldea_ai.domain.account import OwnedServant
from chaldea_ai.domain.evidence import Evidence, EvidenceStatus, Provenance, SourceType
from chaldea_ai.domain.scanner import LevelObservation, LevelScan, ReviewState


class ScannerService:
    def __init__(self, transaction: Transaction) -> None:
        self._transaction = transaction

    def capture(
        self,
        account_id: UUID,
        servant_id: UUID,
        sample: Callable[[], tuple[LevelObservation, ...]],
    ) -> LevelScan:
        with self._transaction(False) as repositories:
            servant = find_servant(repositories.accounts, account_id, servant_id)
        scan = LevelScan(
            uuid4(), account_id, servant_id, datetime.now(UTC), servant.level, sample()
        )
        with self._transaction(True) as repositories:
            repositories.scans.add(scan)
        return scan

    def get(self, account_id: UUID, scan_id: UUID) -> LevelScan:
        with self._transaction(False) as repositories:
            return repositories.scans.get(account_id, scan_id)

    def pending_count(self, account_id: UUID) -> int:
        with self._transaction(False) as repositories:
            return repositories.scans.pending_count(account_id)

    def dismiss(self, account_id: UUID, scan_id: UUID) -> LevelScan:
        with self._transaction(True) as repositories:
            scan = repositories.scans.get(account_id, scan_id)
            if scan.state == ReviewState.APPLIED:
                raise Conflict("The scan was already applied.")
            scan = replace(scan, state=ReviewState.DISMISSED)
            repositories.scans.update_review(scan)
        return scan

    def apply(
        self,
        account_id: UUID,
        scan_id: UUID,
        *,
        corrected_level: int | None = None,
        replace_confirmed: bool = False,
    ) -> OwnedServant:
        with self._transaction(True) as repositories:
            scan = repositories.scans.get(account_id, scan_id)
            servant = find_servant(repositories.accounts, account_id, scan.servant_id)
            if scan.state == ReviewState.DISMISSED:
                raise Conflict("The scan was dismissed.")
            if scan.state == ReviewState.APPLIED:
                if corrected_level is not None and corrected_level != scan.applied_level:
                    raise Conflict("The scan was already applied with another level.")
                return servant
            proposal = scan.proposal()
            chosen = corrected_level if corrected_level is not None else None
            if chosen is None and proposal is not None:
                chosen = proposal.value
            if chosen is None:
                raise ApplicationError(
                    "Frames have no consistent proposal. Supply a corrected level."
                )
            if scan.baseline != servant.level:
                raise Conflict("The recorded level changed after capture. Start a new scan.")
            is_confirmed = servant.level.status == EvidenceStatus.CONFIRMED
            if is_confirmed and servant.level.value != chosen and not replace_confirmed:
                raise Conflict(
                    "This differs from a confirmed level. Explicitly confirm replacement."
                )
            if not is_confirmed or servant.level.value != chosen:
                from_frame = proposal if corrected_level is None else None
                now = datetime.now(UTC)
                provenance = Provenance(
                    SourceType.IMPORT if from_frame else SourceType.MANUAL,
                    scan.created_at if from_frame else now,
                    scan.id,
                    from_frame.confidence if from_frame else None,
                    f"frame:{from_frame.offset_ms}ms" if from_frame else "review:corrected-level",
                )
                servant = replace(
                    servant,
                    level=Evidence(chosen, EvidenceStatus.CONFIRMED, provenance),
                    updated_at=max(servant.updated_at, now),
                )
                repositories.accounts.update_servant(account_id, servant)
            repositories.scans.update_review(
                replace(scan, state=ReviewState.APPLIED, applied_level=chosen)
            )
        return servant
