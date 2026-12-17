import json
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from uuid import UUID, uuid4

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from chaldea_ai.application.account_vision import (
    ImportChoice,
    VisionEntry,
    roster_revision,
    suggest_essence_recovery,
    suggest_reviewed_copies,
    suggest_servant_attributes,
)
from chaldea_ai.application.contracts import ApplicationError, CatalogRelease, Conflict
from chaldea_ai.application.story_setup import Chapter, StoryRelease
from chaldea_ai.bootstrap import create_runtime
from chaldea_ai.domain.account import EssenceStat, ServantStat
from chaldea_ai.domain.catalog import (
    CatalogEntry,
    CatalogKind,
    CatalogReference,
    CatalogSnapshot,
    Region,
)
from chaldea_ai.domain.essence import EssenceGrowth
from chaldea_ai.domain.evidence import EvidenceStatus
from chaldea_ai.domain.story import ChapterState
from chaldea_ai.domain.vision import Candidate, Screen, Sighting, Token, proposals
from chaldea_ai.infrastructure import vision_jobs
from chaldea_ai.infrastructure.vision_analysis import Analysis
from chaldea_ai.infrastructure.vision_catalog import PortraitIndex, VisionCatalog, _skill_ids
from chaldea_ai.infrastructure.vision_outfits import OutfitDefinition
from chaldea_ai.infrastructure.vision_video import Cancelled, Media
from chaldea_ai.interfaces.web import create_web_app

_WRITE = {"X-Chaldea-Request": "1"}
_CROP = "1" * 32
_DIGEST = "2" * 64
_SERVANT = CatalogKind.SERVANT


def catalog() -> VisionCatalog:
    snapshot = CatalogSnapshot(
        Region.NA, "local-vision", "fixture", datetime.now(UTC), 1, True, "abc123"
    )
    entry = CatalogEntry(
        CatalogReference(Region.NA, snapshot.snapshot_id, _SERVANT, "42"),
        "Fixture Servant",
        "fixture:42",
    )
    return VisionCatalog(
        snapshot,
        {(_SERVANT, "42"): VisionEntry(entry, ("11", None, "13"), ("21", "22", "23", "24", "25"))},
        {},
    )


def sighting(
    field: str, value: int, *, recording: str = _DIGEST, frame: int = 400, col: int = 1
) -> Sighting:
    return Sighting(
        recording,
        frame,
        0,
        col,
        Screen.LEVEL,
        _CROP,
        (0.1, 0.2, 0.1, 0.1),
        (Candidate("42", "Fixture Servant", 0.97),),
        True,
        (Token(field, str(value), value),),
    )


def test_reconcile_complementary_fields_and_preserve_duplicate_conflict() -> None:
    level = sighting("level", 50)
    hp = sighting("hp", 5000, recording="hp")
    atk = sighting("atk", 6500, recording="atk")
    hp2 = sighting("hp", 4900, recording="hp", frame=800)
    (inferred,) = proposals([level, hp, atk, hp2])
    assert inferred.values == {"level": 50, "atk": 6500}
    assert inferred.conflicts == {"hp": (4900, 5000)}
    second = sighting("level", 1, col=2)
    first_copy, second_copy = proposals([level, second, hp, atk])
    assert first_copy.id != second_copy.id
    assert first_copy.duplicate and second_copy.duplicate
    assert not first_copy.values and not second_copy.values
    assert hp in first_copy.observations


def test_essence_recovery_signed_payload_reconciles_and_derives(tmp_path: Path) -> None:
    runtime = create_runtime(tmp_path / "essences.sqlite3")
    runtime.database.initialize()
    profile = runtime.accounts.create("Fixture", Region.NA)
    snapshot = catalog().snapshot
    kind = CatalogKind.CRAFT_ESSENCE
    entry = CatalogEntry(
        CatalogReference(Region.NA, snapshot.snapshot_id, kind, "42"),
        "Fixture Craft Essence",
        "fixture:42",
    )
    growth = EssenceGrowth("standard", (20, 30, 40, 50, 60), (0, 0), (50, 100))
    entries = {(kind, "42"): VisionEntry(entry, essence_growth=growth)}
    runtime.accounts.import_catalog(CatalogRelease(snapshot, (entry,)))
    copy = runtime.accounts.add_craft_essence(profile.id, "42", snapshot.snapshot_id)
    observed = replace(sighting("level", 2), screen=Screen.ESSENCE)
    labels = (
        vision_jobs.EssenceLabel(_CROP, "42", {"level": 2, "level_cap": 20, "limit_break": 0}),
    )
    rows = vision_jobs._essence_recovery_rows(proposals([observed]), labels)
    with pytest.raises(ApplicationError, match="unique, identified crop"):
        vision_jobs._essence_recovery_rows(
            proposals([observed, replace(observed, column=2)]), labels
        )
    before = runtime.accounts.get(profile.id)
    draft = suggest_essence_recovery(before, entries, rows)
    (choice,) = draft.choices
    assert choice.target == copy.id
    assert choice.fields == {"level": 2, "level_cap": 20, "limit_break": 0, "atk": 0, "hp": 100}
    special = {(kind, "42"): VisionEntry(entry, essence_growth=replace(growth, category="gift"))}
    assert "hp" not in suggest_essence_recovery(before, special, rows).choices[0].fields
    job = uuid4()

    def apply(selected: ImportChoice, *, commit: bool) -> None:
        result = runtime.vision.importer.apply(
            profile.id,
            job,
            snapshot,
            entries,
            rows,
            (selected,),
            draft.roster_revision,
            commit=commit,
        )
        assert result[0].action == "update"

    with pytest.raises(Conflict, match="verified Craft Essence"):
        apply(replace(choice, fields={**choice.fields, "atk": 1}), commit=False)
    apply(choice, commit=False)
    assert runtime.accounts.get(profile.id) == before
    apply(choice, commit=True)
    (saved,) = runtime.accounts.get(profile.id).craft_essences
    assert saved.limit_break.value == 0
    assert saved.atk.value == 0 and saved.atk.status == EvidenceStatus.DERIVED
    assert saved.hp.value == 100 and saved.hp.provenance
    assert (
        saved.hp.provenance.observation_reference == f"fixture:42@local-vision|level=2|crop={_CROP}"
    )
    edited = runtime.accounts.edit_essence(profile.id, copy.id, {EssenceStat.LEVEL: 1})
    assert edited.atk.value is None and edited.hp.value is None


def test_verified_simultaneous_essences_add_distinct_copies(tmp_path: Path) -> None:
    runtime = create_runtime(tmp_path / "separate.sqlite3")
    runtime.database.initialize()
    profile = runtime.accounts.create("Fixture", Region.NA)
    snapshot = catalog().snapshot
    kind = CatalogKind.CRAFT_ESSENCE
    entry = CatalogEntry(
        CatalogReference(Region.NA, snapshot.snapshot_id, kind, "42"), "Fixture", "fixture:42"
    )
    entries = {
        (kind, "42"): VisionEntry(
            entry,
            essence_growth=EssenceGrowth(
                "gift",
                (20, 35, 50, 65, 80),
                (),
                (),
            ),
        )
    }
    seen = replace(sighting("level", 2), screen=Screen.ESSENCE)
    other = replace(seen, column=2, crop="b" * 32)
    detected = proposals([seen, other, replace(seen, frame_ms=800, crop="c" * 32)])
    labels = (
        vision_jobs.EssenceLabel(seen.crop, "42", {"level": 2, "level_cap": 20}),
        vision_jobs.EssenceLabel(other.crop, "42", {"level": 7, "level_cap": 20}),
    )
    with pytest.raises(ApplicationError, match="each visible copy"):
        vision_jobs._essence_recovery_rows(detected, labels[:1])
    recovered = vision_jobs._essence_recovery_rows(detected, labels)
    before = runtime.accounts.get(profile.id)
    draft = suggest_essence_recovery(before, entries, recovered)
    assert all(choice.add_separate_copy and choice.target is None for choice in draft.choices)
    changes = runtime.vision.importer.apply(
        profile.id,
        uuid4(),
        snapshot,
        entries,
        recovered,
        draft.choices,
        draft.roster_revision,
        commit=True,
    )
    assert [change.action for change in changes] == ["add", "add"]
    after = runtime.accounts.get(profile.id)
    assert sorted(copy.level.value for copy in after.craft_essences if copy.level.value) == [2, 7]
    assert len({copy.id for copy in after.craft_essences}) == 2
    assert not suggest_essence_recovery(after, entries, recovered).choices


def test_reviewed_timeline_imports_only_distinct_new_copies(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = create_runtime(tmp_path / "timeline.sqlite3")
    runtime.database.initialize()
    profile = runtime.accounts.create("Fixture", Region.NA)
    snapshot = catalog().snapshot
    kind = CatalogKind.CRAFT_ESSENCE
    entry = CatalogEntry(
        CatalogReference(Region.NA, snapshot.snapshot_id, kind, "42"), "Fixture", "fixture:42"
    )
    growth = EssenceGrowth("standard", (20, 30, 40, 50, 60), (1, 2), (0, 0))
    source = VisionCatalog(snapshot, {(kind, "42"): VisionEntry(entry, essence_growth=growth)}, {})
    runtime.accounts.import_catalog(CatalogRelease(snapshot, (entry,)))
    original = runtime.accounts.add_craft_essence(profile.id, "42", snapshot.snapshot_id)
    before = runtime.accounts.get(profile.id)
    job = vision_jobs.Job(uuid4(), profile.id, Region.NA, (), stage="ready", revision="abc123")
    runtime.vision._put(job)
    media = Media(_DIGEST, 4000, 960, 540, 0, "h264", "30/1")
    analysis = Analysis(
        media, 1, {}, (replace(sighting("level", 1), screen=Screen.ESSENCE),), (), 1, 1
    )
    monkeypatch.setattr(runtime.vision, "_sources", lambda _: (analysis,))
    monkeypatch.setattr(runtime.vision.catalog, "build", lambda *_a, **_k: source)
    handle = BytesIO()
    Image.new("RGB", (24, 24), "red").save(handle, "PNG")
    crop = handle.getvalue()
    checksum = sha256(crop).hexdigest()
    (tmp_path / f"{checksum}.png").write_bytes(crop)
    common = {
        "catalog_id": "42",
        "section": 1,
        "column": 1,
        "bounds": [0.1, 0.2, 0.1, 0.1],
        "level_cap": 20,
        "image_sha256": checksum,
    }
    submission = json.dumps(
        {
            "recording": _DIGEST,
            "prior_counts": {"42": 1},
            "copies": [
                common | {"row": 12, "frame_ms": 100, "level": 1},
                common | {"row": 19, "frame_ms": 900, "level": 2},
            ],
        }
    ).encode()
    assert runtime.vision.stage_essence_timeline(profile.id, job.id, submission, tmp_path) == 2
    route = f"/api/v1/accounts/{profile.id}/vision/jobs/{job.id}"
    with TestClient(create_web_app(runtime), base_url="http://127.0.0.1") as client:
        draft = client.get(route + "/essence-recovery").raise_for_status().json()
        payload = {"roster_revision": draft["roster_revision"], "choices": draft["choices"]}
        assert len(payload["choices"]) == 2
        preview = (
            client.post(route + "/preview", json=payload, headers=_WRITE).raise_for_status().json()
        )
        assert [row["action"] for row in preview["changes"]] == ["add", "add"]
        assert runtime.accounts.get(profile.id) == before
        altered = payload | {"choices": [payload["choices"][0] | {"target": str(original.id)}]}
        assert client.post(route + "/preview", json=altered, headers=_WRITE).status_code == 409
        signed = payload | {"approval": preview["approval"]}
        assert (
            len(
                client.post(route + "/confirm", json=signed, headers=_WRITE)
                .raise_for_status()
                .json()
            )
            == 2
        )
        assert client.post(route + "/confirm", json=signed, headers=_WRITE).status_code == 409
        assert client.get(route + "/essence-recovery").raise_for_status().json()["choices"] == []
    after = runtime.accounts.get(profile.id)
    copies = {copy.id: copy for copy in after.craft_essences}
    assert len(copies) == 3 and copies.pop(original.id) == original
    assert {copy.level.value for copy in copies.values()} == {1, 2}
    assert all(copy.limit_break.value is None and copy.level.provenance for copy in copies.values())


def test_import_conflicts_rollback_copies_and_reprocessing(tmp_path: Path) -> None:
    runtime = create_runtime(tmp_path / "app.sqlite3")
    runtime.database.initialize()
    profile = runtime.accounts.create("Player", Region.NA)
    vision = runtime.vision.importer
    source = catalog()
    rows = proposals([sighting("level", 50), sighting("level", 1, col=2)])
    select_first = ImportChoice(
        rows[0].id, "42", add_separate_copy=True, fields={"level": 50, "append_5": 3}
    )
    select_second = ImportChoice(rows[1].id, "42", add_separate_copy=True, fields={"level": 1})
    empty = roster_revision(runtime.accounts.get(profile.id))
    job = uuid4()

    def apply(
        choices: tuple[ImportChoice, ...], expected: str, commit: bool = True
    ) -> tuple[str, ...]:
        return tuple(
            result.action
            for result in vision.apply(
                profile.id,
                job,
                source.snapshot,
                source.entries,
                rows,
                choices,
                expected,
                commit=commit,
            )
        )

    with pytest.raises(Conflict, match="separate copy"):
        apply((select_first, replace(select_second, add_separate_copy=False)), empty)
    assert runtime.accounts.get(profile.id).owned == ()
    assert runtime.accounts.catalog_snapshots(Region.NA) == ()
    assert apply((select_first, select_second), empty, commit=False) == ("add", "add")
    assert runtime.accounts.get(profile.id).owned == ()
    assert apply((select_first, select_second), empty) == ("add", "add")
    account = runtime.accounts.get(profile.id)
    assert [copy.level.value for copy in account.servants] == [50, 1]
    first = account.servants[0]
    assert first.id != account.servants[1].id
    assert first.append_progress("25").value is not None
    assert (
        first.level.provenance is not None and first.level.provenance.observation_reference == _CROP
    )
    actual = roster_revision(account)
    assert apply((select_first, select_second), actual) == ("unchanged", "unchanged")
    with pytest.raises(Conflict, match="roster changed"):
        apply((select_first,), empty)
    with pytest.raises(Conflict, match="confirmed value"):
        apply((replace(select_first, fields={"level": 15}),), actual)
    assert [copy.level.value for copy in runtime.accounts.get(profile.id).servants] == [50, 1]
    assert apply((replace(select_first, overwrite=True, fields={"level": 15}),), actual) == (
        "update",
    )


def test_attribute_batch_updates_missing_fields_of_one_matching_owned_copy(tmp_path: Path) -> None:
    runtime = create_runtime(tmp_path / "attributes.sqlite3")
    runtime.database.initialize()
    profile = runtime.accounts.create("Fixture", Region.NA)
    source = catalog()
    entry = source.entries[_SERVANT, "42"]
    runtime.accounts.import_catalog(CatalogRelease(source.snapshot, (entry.entry,)))
    copy = runtime.accounts.add_servant(profile.id, "42", source.snapshot.snapshot_id)
    runtime.accounts.edit_servant(profile.id, copy.id, {ServantStat.ATK: 4300})
    rows = proposals(
        [
            sighting("level", 50),
            replace(
                sighting("hp", 8120, recording="hp"),
                screen=Screen.HP,
                fields=(Token("hp", "8,120", 8120, reviewed=True),),
            ),
            replace(
                sighting("atk", 5000, recording="atk"),
                screen=Screen.ATK,
                fields=(Token("atk", "5,000", 5000, reviewed=True),),
            ),
            replace(sighting("atk", 500, recording="atk", frame=800), screen=Screen.ATK),
            replace(sighting("np_level", 2, recording="np"), screen=Screen.APPEND),
            replace(sighting("skill_1", 6, recording="skills"), screen=Screen.SKILLS),
            replace(sighting("skill_2", 8, recording="skills", frame=800), screen=Screen.SKILLS),
            replace(sighting("append_5", 3, recording="np", frame=800), screen=Screen.APPEND),
            sighting("append_4", 3, recording="wrong screen"),
        ]
    )
    before = runtime.accounts.get(profile.id)
    draft = suggest_servant_attributes(before, source.entries, rows)
    assert draft.coverage["atk"].saved == 1 and draft.coverage["atk"].proposed == 0
    assert draft.coverage["append_5"].proposed == 1
    assert [(row.field, row.saved, row.detected) for row in draft.disagreements] == [
        ("atk", 4300, 5000)
    ]
    stat_choice = suggest_servant_attributes(before, source.entries, rows, stats_only=True).choices
    assert stat_choice == (
        ImportChoice(
            rows[0].id, "42", target=copy.id, overwrite=True, fields={"hp": 8120, "atk": 5000}
        ),
    )
    assert draft.choices == (
        ImportChoice(
            rows[0].id,
            "42",
            target=copy.id,
            fields={
                "level": 50,
                "hp": 8120,
                "np_level": 2,
                "skill_1": 6,
                "append_5": 3,
            },
        ),
    )
    session = uuid4()
    preview = runtime.vision.importer.apply(
        profile.id,
        session,
        source.snapshot,
        source.entries,
        rows,
        draft.choices,
        draft.roster_revision,
        commit=False,
    )
    assert preview[0].action == "update" and preview[0].copy_id == copy.id
    assert runtime.accounts.get(profile.id) == before
    runtime.vision.importer.apply(
        profile.id,
        session,
        source.snapshot,
        source.entries,
        rows,
        draft.choices,
        draft.roster_revision,
        commit=True,
    )
    (updated,) = runtime.accounts.get(profile.id).servants
    assert (updated.level.value, updated.hp.value, updated.atk.value, updated.np_level.value) == (
        50,
        8120,
        4300,
        2,
    )
    assert updated.active_skills[0].level.value == 6
    assert updated.append_progress("25").value is not None
    assert updated.hp.provenance and updated.hp.provenance.observation_reference == _CROP
    assert (
        suggest_servant_attributes(runtime.accounts.get(profile.id), source.entries, rows).choices
        == ()
    )
    assert _skill_ids(
        {"appendPassive": [{"num": 100 + i, "skill": {"id": i + 20}} for i in range(5)]},
        append=True,
    ) == ("20", "21", "22", "23", "24")
    # A newer catalog reader can associate the same progress with several legitimate skill variants.
    # The existing variant key keeps its saved level, while a newly observed slot uses its slot key.
    revised = {
        (CatalogKind.SERVANT, "42"): replace(
            entry, active_variants=(("11", "110"), ("12", "120"), ())
        )
    }
    current = runtime.accounts.get(profile.id)
    slot_draft = suggest_servant_attributes(current, revised, rows)
    assert slot_draft.coverage["skill_1"].saved == 1
    assert slot_draft.choices[0].fields == {"skill_2": 8}
    runtime.vision.importer.apply(
        profile.id,
        session,
        source.snapshot,
        revised,
        rows,
        slot_draft.choices,
        slot_draft.roster_revision,
        commit=True,
    )
    (slot_updated,) = runtime.accounts.get(profile.id).servants
    assert {skill.skill_id: skill.level.value for skill in slot_updated.active_skills} == {
        "11": 6,
        "2": 8,
    }


def test_outline_consensus_counts_distinct_frames_and_keeps_close_conflicts() -> None:
    strong = replace(
        sighting("hp", 8120), screen=Screen.HP, fields=(Token("hp", "8,120", 8120, 52),)
    )
    weaker = replace(strong, frame_ms=800, fields=(Token("hp", "8,128", 8128, 48),))
    assert proposals([strong])[0].values == {}
    assert proposals([strong, weaker])[0].conflicts == {"hp": (8120, 8128)}
    assert proposals([strong, replace(strong, frame_ms=1200), weaker])[0].values == {"hp": 8120}


def test_reviewed_duplicate_copies_apply_individually_and_are_not_readded(tmp_path: Path) -> None:
    runtime = create_runtime(tmp_path / "copies.sqlite3")
    runtime.database.initialize()
    profile = runtime.accounts.create("Copy fixture", Region.NA)
    source = catalog()
    primary = sighting("level", 50)
    secondary = replace(sighting("level", 1, col=2), crop="3" * 32)
    verified = replace(sighting("hp", 640, frame=800), crop="4" * 32, screen=Screen.HP)
    raw = proposals([primary, secondary, verified])
    labels = (
        vision_jobs.CopyLabel(
            "42", primary.crop, (vision_jobs.CopyFieldLabel(verified.crop, "hp", 8400),)
        ),
        vision_jobs.CopyLabel(
            "42", secondary.crop, (vision_jobs.CopyFieldLabel(secondary.crop, "level", 1),)
        ),
    )
    with pytest.raises(ApplicationError, match="cannot be assigned"):
        vision_jobs._apply_copy_labels(
            raw, (labels[0], replace(labels[1], fields=labels[0].fields))
        )
    rows, ids = vision_jobs._apply_copy_labels(raw, labels)
    batch = suggest_reviewed_copies(runtime.accounts.get(profile.id), source.entries, rows, ids)
    assert len(batch.choices) == 2 and all(choice.add_separate_copy for choice in batch.choices)
    session = uuid4()
    runtime.vision.importer.apply(
        profile.id,
        session,
        source.snapshot,
        source.entries,
        rows,
        batch.choices[:1],
        batch.roster_revision,
        commit=True,
    )
    account = runtime.accounts.get(profile.id)
    hp = account.servants[0].hp
    assert hp.value == 8400 and hp.provenance.observation_reference == verified.crop
    remaining = suggest_reviewed_copies(account, source.entries, rows, ids)
    assert len(remaining.choices) == 1 and remaining.choices[0].fields == {"level": 1}
    runtime.vision.importer.apply(
        profile.id,
        session,
        source.snapshot,
        source.entries,
        rows,
        remaining.choices,
        remaining.roster_revision,
        commit=True,
    )
    complete = runtime.accounts.get(profile.id)
    assert len(complete.servants) == 2
    assert suggest_reviewed_copies(complete, source.entries, rows, ids).choices == ()


def test_private_jobs_review_approval_and_story_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "cuenta_mia"
    root.mkdir()
    recording = root / "custom recording 2.MP4"
    recording.write_bytes(b"fixture")
    runtime = create_runtime(tmp_path / "app.sqlite3", recordings_root=root)
    runtime.database.initialize()
    account = runtime.accounts.create("Vision fixture", Region.NA)
    other = runtime.accounts.create("Separate account", Region.NA)
    jp = runtime.accounts.create("JP fixture", Region.JP)
    source = catalog()
    media = Media(_DIGEST, 4000, 1640, 2360, 90, "fixture", "30/1")
    monkeypatch.setattr(runtime.vision.catalog, "build", lambda *_a, **_k: source)
    outfits = (OutfitDefinition(20, "Fixture outfit", 10),)
    monkeypatch.setattr(
        runtime.vision.outfits,
        "load",
        lambda _revision: (outfits, PortraitIndex((), np.zeros((0, 0), np.float32))),
    )

    def analyze_stub(path, meta, references, folder, cancelled, callback, *, reference_only):
        folder.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (16, 16)).save(folder / (_CROP + ".png"))
        hp_crop = "8" * 32
        Image.new("RGB", (16, 16)).save(folder / (hp_crop + ".png"))
        callback("recognizing", 1, 1)
        hp = replace(sighting("hp", 120), screen=Screen.HP, crop=hp_crop, frame_ms=800)
        return Analysis(
            meta, 2, {Screen.LEVEL: 1, Screen.HP: 1}, (sighting("level", 50), hp), (), 2, 2
        )

    monkeypatch.setattr(vision_jobs, "inspect", lambda *_: media)
    monkeypatch.setattr(vision_jobs, "analyze", analyze_stub)
    chapter = Chapter(
        100, "Singularities", "Fixture chapter", "Singularity F", 100, False, 1000000, False
    )
    monkeypatch.setattr(
        runtime.story_source,
        "load",
        lambda region: (
            StoryRelease(region, "abc123", (chapter,))
            if region == Region.NA
            else StoryRelease(region, "", ())
        ),
    )
    with TestClient(create_web_app(runtime), base_url="http://127.0.0.1") as client:
        base = f"/api/v1/accounts/{account.id}"
        vision = base + "/vision"
        found = client.get(vision + "/recordings").json()
        assert [row["name"] for row in found] == [recording.name]
        start = {"recording_ids": [found[0]["id"]]}
        assert client.post(vision + "/jobs", json=start).status_code == 403
        assert (
            client.post(
                vision + "/jobs", headers=_WRITE, json={"recording_ids": ["../outside.mp4"]}
            ).status_code
            == 422
        )
        job = client.post(vision + "/jobs", headers=_WRITE, json=start)
        assert job.status_code == 202
        job_path = vision + "/jobs/" + job.json()["id"]
        deadline = monotonic() + 8
        while client.get(job_path).json()["stage"] != "ready":
            assert monotonic() < deadline
            sleep(0.015)
        review = client.get(job_path + "/review").json()
        assert client.get(vision + "/jobs/latest").json()["id"] == job.json()["id"]
        assert (
            client.get(vision.replace(str(account.id), str(other.id)) + "/jobs/latest").json()
            is None
        )
        assert review["sources"][0]["media"]["rotation"] == 90
        assert client.get(job_path + "/crop/" + _CROP).headers["cache-control"] == "no-store"
        assert (
            client.get(job_path.replace(str(account.id), str(other.id)) + "/review").status_code
            == 404
        )
        assert client.get(job_path + "/crop/analysis.json").status_code == 404
        assert runtime.accounts.get(account.id).owned == ()
        proposal_id = review["proposals"][0]["id"]
        selected = {
            "roster_revision": review["roster_revision"],
            "choices": [{"proposal_id": proposal_id, "catalog_id": "42", "fields": {"level": 50}}],
        }
        assert client.post(job_path + "/confirm", headers=_WRITE, json=selected).status_code == 409
        preview = client.post(job_path + "/preview", headers=_WRITE, json=selected).json()
        assert preview["changes"][0]["action"] == "add"
        assert runtime.accounts.get(account.id).owned == ()
        confirmed = client.post(
            job_path + "/confirm",
            headers=_WRITE,
            json={**selected, "approval": preview["approval"]},
        )
        assert confirmed.status_code == 200
        assert len(runtime.accounts.get(account.id).owned) == 1
        stats_path = job_path + "/attributes?stats_only=true"
        assert client.get(stats_path).json()["choices"] == []
        label = b'[{"crop":"' + (b"8" * 32) + b'","catalog_id":"42","field":"hp","value":8120}]'
        ident = UUID(job.json()["id"])
        with pytest.raises(ApplicationError, match="unique crop"):
            runtime.vision.stage_stat_review(account.id, ident, label.replace(b'"hp"', b'"atk"'))
        assert runtime.vision.stage_stat_review(account.id, ident, label) == 1
        assert client.get(stats_path).json()["choices"][0]["fields"] == {"hp": 8120}
        assert runtime.accounts.get(account.id).servants[0].hp.value is None
        rerun = client.post(vision + "/jobs", headers=_WRITE, json=start).raise_for_status().json()
        rerun_path = vision + "/jobs/" + rerun["id"]
        deadline = monotonic() + 8
        while client.get(rerun_path).json()["stage"] != "ready":
            assert monotonic() < deadline
            sleep(0.015)
        assert rerun["id"] != job.json()["id"]
        review_stat = client.get(rerun_path + "/attributes?stats_only=true").json()
        assert review_stat["choices"][0]["fields"] == {"hp": 8120}
        assert client.get(rerun_path + "/crop/" + ("8" * 32)).status_code == 200
        rerun_job = runtime.vision.get(account.id, UUID(rerun["id"]))
        assert (
            runtime.vision._compatible_stat_review(replace(rerun_job, account_id=other.id)) is None
        )
        assert runtime.vision._compatible_stat_review(replace(rerun_job, revision="def456")) is None
        stat_body = {k: review_stat[k] for k in ("choices", "roster_revision")}
        allowed = client.post(rerun_path + "/preview", headers=_WRITE, json=stat_body).json()
        response = client.post(
            rerun_path + "/confirm",
            headers=_WRITE,
            json={**stat_body, "approval": allowed["approval"]},
        )
        assert response.status_code == 200
        hp = runtime.accounts.get(account.id).servants[0].hp
        assert hp.value == 8120 and hp.provenance.observation_reference == "8" * 32
        assert hp.provenance.import_session_id == UUID(rerun["id"])
        story = client.get(base + "/story").json()
        assert story["chapters"][0]["id"] == 100
        assert client.get(f"/api/v1/accounts/{jp.id}/story").json()["chapters"] == []
        assert (
            client.patch(
                base + "/story",
                headers=_WRITE,
                json={"revision": "abc123", "chapters": {"999": "completed"}},
            ).status_code
            == 409
        )
        updated = client.patch(
            base + "/story",
            headers=_WRITE,
            json={"revision": "abc123", "chapters": {"100": "in_progress"}, "master_level": 155},
        )
        assert updated.status_code == 200
        assert updated.json()["story_chapters"][0]["state"]["value"] == ChapterState.IN_PROGRESS
        outfit_path = job_path + "/outfits"
        assert client.get(outfit_path).json()["options"][0]["max_level"] == 10
        outfit = {"catalog_id": 20, "available": True, "level": 7}
        assert client.post(outfit_path, headers=_WRITE, json=outfit).status_code == 200
        assert (
            client.post(outfit_path, headers=_WRITE, json={**outfit, "level": 11}).status_code
            == 422
        )
        assert (
            client.post(outfit_path, headers=_WRITE, json={**outfit, "level": 8}).status_code == 409
        )
        assert (
            client.post(outfit_path, headers=_WRITE, json={**outfit, "crop": _CROP}).status_code
            == 404
        )
        restored = create_runtime(tmp_path / "restored.sqlite3")
        restored.database.initialize()
        restored.accounts.restore(runtime.accounts.export(account.id))
        assert restored.accounts.get(account.id).profile.master_level.value == 155
        assert restored.accounts.get(account.id).profile.mystic_codes[0].level.value == 7


def test_job_cancellation_does_not_change_account(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "recordings"
    root.mkdir()
    (root / "clip.mov").touch()
    runtime = create_runtime(tmp_path / "app.sqlite3", recordings_root=root)
    runtime.database.initialize()
    account = runtime.accounts.create("Fixture", Region.NA)
    arrived = Event()

    def inspect_until_cancel(file: Path, cancel: Event) -> Media:
        arrived.set()
        assert cancel.wait(5)
        raise Cancelled

    monkeypatch.setattr(runtime.vision.catalog, "build", lambda *_: catalog())
    monkeypatch.setattr(vision_jobs, "inspect", inspect_until_cancel)
    job = runtime.vision.start(account.id, (runtime.vision.files()[0].id,), ())
    assert arrived.wait(5)
    with pytest.raises(Conflict, match="already running"):
        runtime.vision.start(account.id, (runtime.vision.files()[0].id,), ())
    runtime.vision.cancel(account.id, job.id)
    deadline = monotonic() + 5
    while runtime.vision.get(account.id, job.id).stage != "cancelled":
        assert monotonic() < deadline
        sleep(0.015)
    assert runtime.accounts.get(account.id).owned == ()
