"""Private local vision jobs, cached by recording hash and catalog revision."""

import re
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event, Lock, Thread
from typing import Literal
from uuid import UUID, uuid4

from pydantic import TypeAdapter, ValidationError

from chaldea_ai.application.account_vision import (
    ESSENCE_RECOVERY_PREFIX,
    ESSENCE_TIMELINE_PREFIX,
    AccountVisionImport,
    AttributeDraft,
    ImportChange,
    ImportChoice,
    accepts_essence_reading,
    accepts_servant_reading,
    roster_revision,
    suggest_essence_recovery,
    suggest_reviewed_copies,
    suggest_servant_attributes,
)
from chaldea_ai.application.accounts import AccountService
from chaldea_ai.application.contracts import ApplicationError, Conflict, NotFound
from chaldea_ai.domain.account import MasterProfile, MysticCodeCapability
from chaldea_ai.domain.catalog import CatalogKind, Region
from chaldea_ai.domain.evidence import Evidence, EvidenceStatus, Provenance, SourceType
from chaldea_ai.domain.vision import (
    SERVANT_STAT_SCREENS,
    Proposal,
    Screen,
    Sighting,
    Token,
    proposals,
)
from chaldea_ai.infrastructure.vision_analysis import ANALYSIS_VERSION, Analysis, analyze
from chaldea_ai.infrastructure.vision_catalog import LocalVisionCatalog
from chaldea_ai.infrastructure.vision_essence_timeline import (
    MAX_TIMELINE_CROP_BYTES,
    TimelineReview,
    TimelineSubmission,
    verify_timeline_crop,
)
from chaldea_ai.infrastructure.vision_outfits import OutfitDefinition, OutfitHint, OutfitIndex
from chaldea_ai.infrastructure.vision_video import Cancelled, Recording, RecordingFolder, inspect


@dataclass(frozen=True, slots=True)
class RecordingResult:
    recording: Recording
    cached: str = ""
    error: str = ""


@dataclass(frozen=True, slots=True)
class Job:
    id: UUID
    account_id: UUID
    region: Region
    files: tuple[RecordingResult, ...]
    stage: str = "queued"
    current: int = 0
    frames_done: int = 0
    frames_total: int = 0
    revision: str = ""
    error: str = ""


_JOB = TypeAdapter(Job)
_ANALYSIS = TypeAdapter(Analysis)
_CROP = re.compile(r"[a-f0-9]{32}")
_CACHE = re.compile(r"v\d+-[a-f0-9]{6,64}-[a-f0-9]{64}-[01]")
_FINISHED = {"ready", "cancelled", "failed"}


@dataclass(frozen=True, slots=True)
class Review:
    job: Job
    roster_revision: str
    proposals: tuple[Proposal, ...]
    sources: tuple[Analysis, ...]
    reviewed_copies: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class OutfitReview:
    options: tuple[OutfitDefinition, ...]
    samples: tuple[OutfitHint, ...]


@dataclass(frozen=True, slots=True)
class StatLabel:
    crop: str
    catalog_id: str
    field: Literal["hp", "atk"]
    value: int


_STAT_LABELS = TypeAdapter(tuple[StatLabel, ...])


@dataclass(frozen=True, slots=True)
class EssenceLabel:
    crop: str
    catalog_id: str
    fields: dict[str, int]


_ESSENCE_LABELS = TypeAdapter(tuple[EssenceLabel, ...])


def _essence_recovery_rows(
    rows: tuple[Proposal, ...], labels: tuple[EssenceLabel, ...]
) -> tuple[Proposal, ...]:
    candidates = {
        sighting.crop: sighting
        for row in rows
        if row.kind == CatalogKind.CRAFT_ESSENCE and not row.duplicate
        for sighting in row.observations
    }
    separate: dict[str, list[Sighting]] = defaultdict(list)
    for row in rows:
        if row.kind == CatalogKind.CRAFT_ESSENCE and row.duplicate:
            separate[row.catalog_id].append(row.observations[0])
    for sightings in separate.values():
        anchors = {source.crop: source for source in sightings}
        frames = {(source.recording, source.frame_ms) for source in sightings}
        cells = {(source.row, source.column) for source in sightings}
        if len(anchors) == len(cells) == len(sightings) and len(frames) == 1:
            candidates.update(anchors)
    reviewed: dict[str, Sighting] = {}
    for label in labels:
        source = candidates.get(label.crop)
        if (
            source is None
            or source.identity != label.catalog_id
            or label.crop in reviewed
            or not label.fields
            or any(
                not accepts_essence_reading(name, value, source.screen)
                for name, value in label.fields.items()
            )
            or label.fields.get("level", 0) > label.fields.get("level_cap", 100)
        ):
            raise ApplicationError(
                "Each Craft Essence label needs a unique, identified crop and valid readings."
            )
        reviewed[label.crop] = replace(
            source,
            fields=tuple(
                Token(name, str(value), value, reviewed=True)
                for name, value in label.fields.items()
            ),
        )
    result = [
        replace(row, id=f"{ESSENCE_RECOVERY_PREFIX}{row.catalog_id}")
        for row in proposals(
            [source for source in reviewed.values() if source.identity not in separate]
        )
    ]
    for ident, sightings in separate.items():
        group = [reviewed[source.crop] for source in sightings if source.crop in reviewed]
        if not group:
            continue
        if len(group) != len(sightings):
            raise ApplicationError(
                "Transcribe each visible copy in a verified same-frame Craft Essence group."
            )
        for source in group:
            (row,) = proposals([source])
            result.append(
                replace(row, id=f"{ESSENCE_RECOVERY_PREFIX}{ident}/{source.crop}", duplicate=True)
            )
    return tuple(result)


@dataclass(frozen=True, slots=True)
class CopyFieldLabel:
    crop: str
    field: str
    value: int


@dataclass(frozen=True, slots=True)
class CopyLabel:
    catalog_id: str
    anchor: str
    fields: tuple[CopyFieldLabel, ...] = ()


_COPY_LABELS = TypeAdapter(tuple[CopyLabel, ...])


def _apply_copy_labels(
    rows: tuple[Proposal, ...], labels: tuple[CopyLabel, ...]
) -> tuple[tuple[Proposal, ...], frozenset[str]]:
    anchors = {row.observations[0].crop: row for row in rows if row.duplicate}
    observations = {
        sighting.crop: (row, sighting)
        for row in rows
        if row.kind == CatalogKind.SERVANT and row.duplicate
        for sighting in row.observations
    }
    reviewed: dict[str, Proposal] = {}
    used_crops: set[str] = set()
    for label in labels:
        origin = observations.get(label.anchor)
        if origin is None or origin[1].identity != label.catalog_id:
            raise ApplicationError("A separately reviewed copy needs an identified anchor crop.")
        template, anchor = origin
        native = anchors.get(label.anchor)
        proposal_id = native.id if native else f"servant/{label.catalog_id}/reviewed-{label.anchor}"
        sources = {label.anchor: anchor}
        values: dict[str, int] = {}
        for field in label.fields:
            match = observations.get(field.crop)
            if (
                match is None
                or match[1].identity != label.catalog_id
                or field.field in values
                or not accepts_servant_reading(field.field, field.value, match[1].screen)
            ):
                raise ApplicationError(
                    "A reviewed field must identify the copy and correct screen."
                )
            source = sources.get(field.crop, match[1])
            token = Token(field.field, str(field.value), field.value, reviewed=True)
            sources[field.crop] = replace(source, fields=(*source.fields, token))
            values[field.field] = field.value
        if used_crops.intersection(sources):
            raise ApplicationError("One evidence crop cannot be assigned to two separate copies.")
        if values.get("level", 0) > values.get("level_cap", 120):
            raise ApplicationError("The reviewed level exceeds the same copy's level cap.")
        used_crops.update(sources)
        reviewed[proposal_id] = replace(
            template,
            id=proposal_id,
            observations=tuple(sources.values()),
            values=values,
            conflicts={},
        )
    result = {row.id: row for row in rows}
    result.update(reviewed)
    return tuple(result.values()), frozenset(reviewed)


def _apply_stat_labels(rows: list[Sighting], labels: tuple[StatLabel, ...]) -> list[Sighting]:
    targets = {row.crop: row for row in rows}
    seen: set[tuple[str, str]] = set()
    for label in labels:
        row = targets.get(label.crop)
        key = (label.crop, label.field)
        if (
            row is None
            or not row.identity
            or row.identity != label.catalog_id
            or row.screen != SERVANT_STAT_SCREENS.get(label.field)
            or not 1 <= label.value <= 99999
            or key in seen
        ):
            raise ApplicationError(
                "A reviewed stat does not match a unique crop, identity and screen."
            )
        verified = Token(label.field, f"{label.value:,}", label.value, reviewed=True)
        targets[label.crop] = replace(row, fields=(*row.fields, verified))
        seen.add(key)
    return [targets[row.crop] for row in rows]


class VisionJobs:
    def __init__(
        self,
        recordings: RecordingFolder,
        work: Path,
        catalog: LocalVisionCatalog,
        accounts: AccountService,
        importer: AccountVisionImport,
        outfits: OutfitIndex,
    ) -> None:
        self.recordings = recordings
        self.work = work
        self.catalog = catalog
        self.accounts = accounts
        self.importer = importer
        self.outfits = outfits
        self._lock = Lock()
        self._active: Job | None = None
        self._cancel = Event()

    def files(self) -> tuple[Recording, ...]:
        return tuple(recording for recording, _ in self.recordings.scan().values())

    def _job_path(self, ident: UUID) -> Path:
        return self.work / "jobs" / f"{ident}.json"

    def _put(self, job: Job) -> None:
        path = self._job_path(job.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        pending = path.with_suffix(".tmp")
        pending.write_bytes(_JOB.dump_json(job))
        pending.replace(path)

    def get(self, account_id: UUID, ident: UUID) -> Job:
        with self._lock:
            job = self._active
            if job is None or job.id != ident:
                path = self._job_path(ident)
                if not path.is_file():
                    raise NotFound("The local scan job does not exist.")
                try:
                    job = _JOB.validate_json(path.read_bytes())
                except (OSError, ValidationError) as exc:
                    raise ApplicationError("The private scan report is unavailable.") from exc
                if job.stage not in _FINISHED:
                    job = replace(
                        job,
                        stage="cancelled",
                        error="Server stopped. Start again to reuse completed recordings.",
                    )
            if job.account_id != account_id:
                raise NotFound("The local scan job does not exist for this account.")
            return job

    def latest(self, account_id: UUID) -> Job | None:
        self.accounts.get(account_id)
        directory = self.work / "jobs"
        paths = sorted(
            directory.glob("*.json"), key=lambda path: path.stat().st_mtime_ns, reverse=True
        )
        for path in paths:
            try:
                ident = UUID(path.stem)
            except ValueError:
                continue
            try:
                return self.get(account_id, ident)
            except NotFound:
                continue
        return None

    def start(self, account_id: UUID, ids: tuple[str, ...], calibration: tuple[str, ...]) -> Job:
        profile = self.accounts.get(account_id).profile
        if profile.region != Region.NA:
            raise ApplicationError(
                "The local visual reference library currently covers NA accounts."
            )
        found = self.recordings.scan()
        if (
            not ids
            or len(set(ids)) != len(ids)
            or not set(ids) <= found.keys()
            or not set(calibration) <= set(ids)
        ):
            raise ApplicationError("Select valid recordings from the private folder.")
        if sum(found[key][0].bytes for key in ids) > 8 * 1024**3:
            raise ApplicationError("Choose a batch under the 8 GiB input limit.")
        with self._lock:
            if self._active is not None and self._active.stage not in _FINISHED:
                raise Conflict("A local vision job is already running.")
            job = Job(
                uuid4(),
                account_id,
                profile.region,
                tuple(RecordingResult(found[key][0]) for key in ids),
            )
            self._put(job)
            self._active = job
            self._cancel = Event()
            Thread(
                target=self._run, args=(job, found, set(calibration), self._cancel), daemon=True
            ).start()
        return job

    def cancel(self, account_id: UUID, ident: UUID) -> Job:
        job = self.get(account_id, ident)
        with self._lock:
            if self._active and self._active.id == job.id and self._active.stage not in _FINISHED:
                self._cancel.set()
        return job

    def _state(self, job: Job, *, save: bool = False) -> None:
        with self._lock:
            if save:
                self._put(job)
            self._active = job

    def _progress(self, job: Job, phase: str, done: int, total: int) -> None:
        self._state(replace(job, stage=phase, frames_done=done, frames_total=total))

    def _cache_key(self, revision: str, media_digest: str, is_reference: bool) -> str:
        suffix = f"{revision}-{media_digest}-{int(is_reference)}"
        key = f"{ANALYSIS_VERSION}-{suffix}"
        if ANALYSIS_VERSION != "v5" or (self.work / "captures" / key / "analysis.json").is_file():
            return key
        compatible = f"v4-{suffix}"
        path = self.work / "captures" / compatible / "analysis.json"
        try:
            prior = _ANALYSIS.validate_json(path.read_bytes())
        except (OSError, ValidationError):
            return key
        # v5 changes the HP and ATK bands only. Reuse other completed analyses.
        return compatible if {Screen.HP, Screen.ATK}.isdisjoint(prior.screens) else key

    def _run(
        self,
        queued: Job,
        found: dict[str, tuple[Recording, Path]],
        calibration: set[str],
        cancel: Event,
    ) -> None:
        job = replace(queued, stage="indexing")
        self._state(job)
        results = list(job.files)
        try:
            catalog = self.catalog.build(job.region)
            revision = catalog.snapshot.upstream_version or ""
            job = replace(job, revision=revision)
            for index, item in enumerate(job.files):
                if cancel.is_set():
                    raise Cancelled
                job = replace(
                    job,
                    files=tuple(results),
                    current=index,
                    stage="inspecting",
                    frames_done=0,
                    frames_total=0,
                )
                self._state(job, save=True)
                _, source = found[item.recording.id]
                try:
                    self.recordings.verify(source)
                    before = source.stat()
                    media = inspect(source, cancel)
                    is_reference = (
                        item.recording.id in calibration or item.recording.hint == "calibration"
                    )
                    key = self._cache_key(revision, media.digest, is_reference)
                    folder = self.work / "captures" / key
                    report = folder / "analysis.json"
                    if not report.exists():
                        extracted = analyze(
                            source,
                            media,
                            catalog,
                            folder,
                            cancel,
                            partial(self._progress, job),
                            reference_only=is_reference,
                        )
                        self.recordings.verify(source)
                        after = source.stat()
                        if (before.st_size, before.st_mtime_ns) != (
                            after.st_size,
                            after.st_mtime_ns,
                        ):
                            raise ApplicationError("The recording changed during analysis.")
                        temporary = report.with_suffix(".tmp")
                        temporary.write_bytes(_ANALYSIS.dump_json(extracted))
                        temporary.replace(report)
                    results[index] = replace(item, cached=key)
                except (ApplicationError, OSError) as exc:
                    results[index] = replace(
                        item,
                        error=str(exc)
                        if isinstance(exc, ApplicationError)
                        else "The local file could not be processed.",
                    )
            usable = any(result.cached for result in results)
            job = replace(
                job,
                stage="ready" if usable else "failed",
                current=len(results),
                error="" if usable else "No recordings could be processed.",
            )
        except Cancelled:
            job = replace(job, stage="cancelled")
        except ApplicationError as exc:
            job = replace(job, stage="failed", error=str(exc))
        except Exception:
            job = replace(
                job, stage="failed", error="The local worker stopped while analyzing recordings."
            )
        self._state(replace(job, files=tuple(results), frames_done=0, frames_total=0), save=True)

    def _sources(self, job: Job) -> tuple[Analysis, ...]:
        paths = dict.fromkeys(item.cached for item in job.files if _CACHE.fullmatch(item.cached))
        # Identical video bytes contribute once even if found under several names.
        unique: dict[str, Analysis] = {}
        for name in paths:
            try:
                analysis = _ANALYSIS.validate_json(
                    (self.work / "captures" / name / "analysis.json").read_bytes()
                )
            except (OSError, ValidationError) as exc:
                raise ApplicationError(
                    "A private evidence cache is unavailable. Reprocess the source files."
                ) from exc
            key = analysis.media.digest
            if key not in unique or name.endswith("-1"):
                unique[key] = analysis
        return tuple(unique.values())

    def _stat_review_path(self, ident: UUID) -> Path:
        return self.work / "stat-reviews" / f"{ident}.json"

    def _compatible_stat_review(self, job: Job) -> Path | None:
        return self._compatible_review(job, self._stat_review_path(job.id))

    def _compatible_review(self, job: Job, direct: Path) -> Path | None:
        if direct.is_file():
            return direct
        if job.stage != "ready":
            return None
        cache_keys = {item.cached for item in job.files if item.cached}
        if not cache_keys:
            return None
        # Only reuse transcriptions for this account and the identical analyzed inputs.
        for path in sorted(
            direct.parent.glob("*.json"), key=lambda item: item.stat().st_mtime_ns, reverse=True
        ):
            try:
                previous = self.get(job.account_id, UUID(path.stem))
            except (ValueError, NotFound):
                continue
            if (
                previous.stage == "ready"
                and previous.region == job.region
                and previous.revision == job.revision
                and {item.cached for item in previous.files if item.cached} == cache_keys
            ):
                return path
        return None

    def _copy_review_path(self, ident: UUID) -> Path:
        return self.work / "copy-reviews" / f"{ident}.json"

    def stage_essence_review(self, account_id: UUID, ident: UUID, payload: bytes) -> int:
        job = self.get(account_id, ident)
        if job.stage != "ready":
            raise Conflict("Finish local analysis before staging Craft Essence readings.")
        try:
            labels = _ESSENCE_LABELS.validate_json(payload, strict=True)
        except ValidationError as exc:
            raise ApplicationError("Use JSON with a crop, catalog ID and reviewed fields.") from exc
        if not labels or len(labels) > 4000:
            raise ApplicationError("Stage from one to 4,000 Craft Essence readings.")
        _essence_recovery_rows(
            proposals([s for src in self._sources(job) for s in src.sightings]), labels
        )
        for label in labels:
            self.crop(account_id, ident, label.crop)
        self._save_review(
            self.work / "essence-reviews" / f"{ident}.json", _ESSENCE_LABELS.dump_json(labels)
        )
        return len(labels)

    def _timeline_root(self, job: Job) -> Path:
        return self.work / "essence-timelines" / str(job.id)

    @staticmethod
    def _timeline_duration(submission: TimelineSubmission, sources: tuple[Analysis, ...]) -> int:
        for source in sources:
            if source.media.digest == submission.recording and any(
                row.screen == Screen.ESSENCE for row in source.sightings
            ):
                return source.media.duration_ms
        raise ApplicationError("The timeline must refer to a Craft Essence recording in this scan.")

    def stage_essence_timeline(
        self,
        account_id: UUID,
        ident: UUID,
        payload: bytes,
        crops: Path,
    ) -> int:
        job = self.get(account_id, ident)
        if job.stage != "ready" or job.region != Region.NA:
            raise Conflict("Select a completed NA scan before staging a Craft Essence timeline.")
        try:
            submission = TimelineSubmission.model_validate_json(payload)
        except ValidationError as exc:
            raise ApplicationError(
                "Use the private timeline format with reviewed video positions."
            ) from exc
        catalog = self.catalog.build(job.region, revision=job.revision)
        submission.proposals(
            catalog.entries, self._timeline_duration(submission, self._sources(job))
        )
        root = self._timeline_root(job)
        manifest = root / "timeline.json"
        if manifest.is_file():
            previous = TimelineReview.model_validate_json(manifest.read_bytes())
            if previous.submission == submission:
                return len(submission.copies)
            raise Conflict("This scan already has a different reviewed timeline.")
        baseline = TimelineReview.owned(self.accounts.get(account_id), submission.prior_counts)
        if {key: len(ids) for key, ids in baseline.items()} != submission.prior_counts:
            raise Conflict("The account differs from the reviewed timeline copy counts.")
        for row in submission.copies:
            crop = crops / f"{row.image_sha256}.png"
            with crop.open("rb") as handle:
                content = handle.read(MAX_TIMELINE_CROP_BYTES + 1)
            verify_timeline_crop(content, row.image_sha256)
            self._save_review(root / f"{row.crop(submission.recording)}.png", content)
        review = TimelineReview(submission=submission, baseline=baseline)
        self._save_review(manifest, review.model_dump_json().encode())
        return len(submission.copies)

    def _save_review(self, target: Path, data: bytes) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, delete=False) as handle:
            pending = Path(handle.name)
            handle.write(data)
        try:
            pending.replace(target)
        finally:
            pending.unlink(missing_ok=True)

    def stage_stat_review(self, account_id: UUID, ident: UUID, payload: bytes) -> int:
        job = self.get(account_id, ident)
        if job.stage != "ready":
            raise Conflict("Finish local analysis before staging reviewed stats.")
        try:
            labels = _STAT_LABELS.validate_json(payload, strict=True)
        except ValidationError as exc:
            raise ApplicationError(
                "Use a JSON array of reviewed crop, catalog ID, field and value."
            ) from exc
        if not labels or len(labels) > 4000:
            raise ApplicationError("Stage from one to 4,000 reviewed crop readings.")
        _apply_stat_labels([s for source in self._sources(job) for s in source.sightings], labels)
        for key in {label.crop for label in labels}:
            self.crop(account_id, ident, key)
        self._save_review(self._stat_review_path(ident), _STAT_LABELS.dump_json(labels))
        return len(labels)

    def stage_copy_review(self, account_id: UUID, ident: UUID, payload: bytes) -> int:
        job = self.get(account_id, ident)
        if job.stage != "ready":
            raise Conflict("Finish local analysis before staging separate copies.")
        try:
            labels = _COPY_LABELS.validate_json(payload, strict=True)
        except ValidationError as exc:
            raise ApplicationError(
                "Use a JSON array of reviewed copies and their readings."
            ) from exc
        if not labels or len(labels) > 400:
            raise ApplicationError("Stage from one to 400 separately reviewed copies.")
        raw = proposals([s for source in self._sources(job) for s in source.sightings])
        _apply_copy_labels(raw, labels)
        for key in {
            crop for label in labels for crop in (label.anchor, *(f.crop for f in label.fields))
        }:
            self.crop(account_id, ident, key)
        self._save_review(self._copy_review_path(ident), _COPY_LABELS.dump_json(labels))
        return len(labels)

    def review(self, account_id: UUID, ident: UUID) -> Review:
        job = self.get(account_id, ident)
        if job.stage not in {"ready", "cancelled"}:
            raise Conflict("Wait until processing finishes to open the proposal.")
        sources = self._sources(job)
        rows = [sighting for source in sources for sighting in source.sightings]
        path = self._compatible_stat_review(job)
        if path is not None:
            try:
                labels = _STAT_LABELS.validate_json(path.read_bytes(), strict=True)
                rows = _apply_stat_labels(rows, labels)
            except (OSError, ValidationError) as exc:
                raise ApplicationError("The private stat review could not be read.") from exc
        copies = proposals(rows)
        path = self._compatible_review(job, self.work / "essence-reviews" / f"{job.id}.json")
        if path is not None:
            try:
                recovery = _essence_recovery_rows(
                    copies, _ESSENCE_LABELS.validate_json(path.read_bytes(), strict=True)
                )
            except (OSError, ValidationError) as exc:
                raise ApplicationError(
                    "The private Craft Essence review could not be read."
                ) from exc
            copies = (*copies, *recovery)
        reviewed_ids: frozenset[str] = frozenset()
        path = self._compatible_review(job, self._copy_review_path(ident))
        if path is not None:
            try:
                copies, reviewed_ids = _apply_copy_labels(
                    copies, _COPY_LABELS.validate_json(path.read_bytes(), strict=True)
                )
            except (OSError, ValidationError) as exc:
                raise ApplicationError("The private copy review could not be read.") from exc
        account = self.accounts.get(account_id)
        timeline_path = self._timeline_root(job) / "timeline.json"
        if timeline_path.is_file():
            try:
                timeline = TimelineReview.model_validate_json(timeline_path.read_bytes())
            except (OSError, ValidationError) as exc:
                raise ApplicationError(
                    "The private Craft Essence timeline could not be read."
                ) from exc
            catalog = self.catalog.build(job.region, revision=job.revision)
            duration = self._timeline_duration(timeline.submission, sources)
            timeline_rows = timeline.submission.proposals(catalog.entries, duration)
            copies = (*copies, *timeline.available(account, catalog.entries, timeline_rows))
        return Review(job, roster_revision(account), copies, sources, reviewed_ids)

    def crop(self, account_id: UUID, ident: UUID, key: str) -> Path:
        if not _CROP.fullmatch(key):
            raise NotFound("The requested evidence crop does not exist.")
        job = self.get(account_id, ident)
        timeline = self._timeline_root(job)
        path = timeline / (key + ".png")
        if (
            (timeline / "timeline.json").is_file()
            and path.is_file()
            and path.resolve().is_relative_to(self.work.resolve())
            and not path.is_symlink()
        ):
            return path
        for line in job.files:
            if _CACHE.fullmatch(line.cached):
                root = self.work / "captures" / line.cached
                path = root / (key + ".png")
                if (
                    path.is_file()
                    and path.resolve().is_relative_to(self.work.resolve())
                    and not path.is_symlink()
                ):
                    return path
        raise NotFound("The requested evidence crop does not exist.")

    def review_outfits(self, account_id: UUID, job_id: UUID) -> OutfitReview:
        job = self.get(account_id, job_id)
        if job.stage != "ready" or not job.revision:
            raise Conflict("Finish local analysis before opening Mystic Code review.")
        options, _ = self.outfits.load(job.revision)
        samples = []
        for source in self._sources(job):
            for sample in source.reviews:
                if sample.screen == Screen.OUTFIT:
                    path = self.crop(account_id, job_id, sample.crop)
                    samples.append((sample.crop, sample.raw, path))
        return OutfitReview(options, self.outfits.hints(job.revision, samples))

    def confirm_outfit(
        self,
        account_id: UUID,
        job_id: UUID,
        crop: str | None,
        catalog_id: int,
        available: bool,
        level: int | None,
        *,
        overwrite: bool,
    ) -> MasterProfile:
        job = self.get(account_id, job_id)
        if job.stage != "ready" or not job.revision:
            raise Conflict("Finish local analysis before confirming a Mystic Code.")
        options, _ = self.outfits.load(job.revision)
        definition = next((option for option in options if option.id == catalog_id), None)
        if definition is None or (level is not None and not 1 <= level <= definition.max_level):
            raise ApplicationError(
                "Select a Mystic Code and a level from the installed regional definition."
            )
        if crop and not any(
            sample.crop == crop and sample.screen == Screen.OUTFIT
            for source in self._sources(job)
            for sample in source.reviews
        ):
            raise NotFound("The requested Mystic Code evidence does not exist for this job.")
        source = Provenance(
            SourceType.MANUAL, datetime.now(UTC), job_id, observation_reference=crop
        )
        capability = MysticCodeCapability(
            catalog_id,
            job.revision,
            Evidence(available, EvidenceStatus.CONFIRMED, source),
            Evidence(level, EvidenceStatus.CONFIRMED, source) if level is not None else Evidence(),
        )
        return self.accounts.record_mystic_code(
            account_id, job.region, capability, overwrite=overwrite
        )

    def attribute_draft(
        self, account_id: UUID, ident: UUID, *, stats_only: bool = False
    ) -> AttributeDraft:
        review = self.review(account_id, ident)
        catalog = self.catalog.build(review.job.region, revision=review.job.revision)
        return suggest_servant_attributes(
            self.accounts.get(account_id), catalog.entries, review.proposals, stats_only=stats_only
        )

    def missing_copy_draft(self, account_id: UUID, ident: UUID) -> AttributeDraft:
        review = self.review(account_id, ident)
        catalog = self.catalog.build(review.job.region, revision=review.job.revision)
        return suggest_reviewed_copies(
            self.accounts.get(account_id), catalog.entries, review.proposals, review.reviewed_copies
        )

    def essence_recovery_draft(self, account_id: UUID, ident: UUID) -> AttributeDraft:
        review = self.review(account_id, ident)
        catalog = self.catalog.build(review.job.region, revision=review.job.revision)
        return suggest_essence_recovery(
            self.accounts.get(account_id), catalog.entries, review.proposals
        )

    def import_roster(
        self,
        account_id: UUID,
        ident: UUID,
        choices: tuple[ImportChoice, ...],
        expected: str,
        *,
        commit: bool,
    ) -> tuple[ImportChange, ...]:
        review = self.review(account_id, ident)
        requested = {
            row.proposal_id
            for row in choices
            if row.proposal_id.startswith(ESSENCE_TIMELINE_PREFIX)
        }
        if requested:
            root = self._timeline_root(review.job)
            if not (root / "timeline.json").is_file():
                raise Conflict("The reviewed timeline is unavailable.")
            timeline = TimelineReview.model_validate_json((root / "timeline.json").read_bytes())
            recording = timeline.submission.recording
            for row in timeline.submission.copies:
                if f"{ESSENCE_TIMELINE_PREFIX}{recording}/{row.position()}" in requested:
                    path = self.crop(account_id, ident, row.crop(recording))
                    with path.open("rb") as handle:
                        verify_timeline_crop(
                            handle.read(MAX_TIMELINE_CROP_BYTES + 1), row.image_sha256
                        )
        catalog = self.catalog.build(review.job.region, revision=review.job.revision)
        return self.importer.apply(
            account_id,
            ident,
            catalog.snapshot,
            catalog.entries,
            review.proposals,
            choices,
            expected,
            commit=commit,
        )
