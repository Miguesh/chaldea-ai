"""Loopback API for the private recording and roster-review workflow."""

from hmac import compare_digest, digest
from secrets import token_bytes
from uuid import UUID

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse
from pydantic import Field, StrictBool, StrictInt

from chaldea_ai.application.account_vision import AttributeDraft, ImportChange, ImportChoice
from chaldea_ai.application.accounts import AccountService
from chaldea_ai.application.contracts import Conflict
from chaldea_ai.application.story_setup import StoryRelease, StorySetup
from chaldea_ai.domain.account import MasterProfile
from chaldea_ai.domain.catalog import CatalogKind
from chaldea_ai.domain.story import ChapterState
from chaldea_ai.domain.vision import Candidate
from chaldea_ai.infrastructure.atlas_story import AtlasStory
from chaldea_ai.infrastructure.vision_jobs import Job, OutfitReview, VisionJobs
from chaldea_ai.infrastructure.vision_video import Recording
from chaldea_ai.interfaces.web_models import Input


class ScanInput(Input):
    recording_ids: tuple[str, ...] = Field(min_length=1, max_length=40)
    calibration_ids: tuple[str, ...] = Field(default=(), max_length=40)


class ChoiceInput(Input):
    proposal_id: str = Field(min_length=1, max_length=160)
    catalog_id: str = Field(min_length=1, max_length=120)
    target: UUID | None = None
    add_separate_copy: bool = False
    overwrite: bool = False
    fields: dict[str, StrictInt] = Field(default_factory=dict, max_length=13)


class ImportInput(Input):
    roster_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    choices: tuple[ChoiceInput, ...] = Field(min_length=1, max_length=1200)
    approval: str = Field(default="", max_length=64)


class StoryInput(Input):
    revision: str = Field(max_length=64)
    chapters: dict[int, ChapterState] = Field(default_factory=dict, max_length=200)
    master_level: StrictInt | None = Field(default=None, ge=1, le=500)
    team_cost: StrictInt | None = Field(default=None, ge=1, le=1000)


class OutfitInput(Input):
    catalog_id: StrictInt = Field(ge=1)
    level: StrictInt | None = Field(default=None, ge=1)
    available: StrictBool
    crop: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    overwrite: StrictBool = False


def story_routes(
    api: APIRouter, accounts: AccountService, story: StorySetup, source: AtlasStory
) -> None:
    base = "/accounts/{account_id}/story"

    @api.get(base)
    def get_story(account_id: UUID) -> StoryRelease:
        return source.load(accounts.get(account_id).profile.region)

    @api.patch(base)
    def save_story(account_id: UUID, body: StoryInput) -> MasterProfile:
        return story.save(
            account_id, body.revision, body.chapters, body.master_level, body.team_cost
        )

    @api.get(base + "/{chapter_id}/art", response_class=FileResponse)
    def story_art(account_id: UUID, chapter_id: int) -> FileResponse:
        region = accounts.get(account_id).profile.region
        return FileResponse(source.image(region, chapter_id), media_type="image/png")


def vision_routes(api: APIRouter, vision: VisionJobs) -> None:
    base = "/accounts/{account_id}/vision"
    approval_key = token_bytes(32)

    def approval_for(account_id: UUID, job_id: UUID, body: ImportInput) -> str:
        contents = body.model_dump_json(exclude={"approval"})
        return digest(approval_key, f"{account_id}/{job_id}/{contents}".encode(), "sha256").hex()

    @api.get(base + "/recordings")
    def recordings(account_id: UUID) -> tuple[Recording, ...]:
        vision.accounts.get(account_id)
        return vision.files()

    @api.post(base + "/jobs", status_code=202)
    def create_job(account_id: UUID, body: ScanInput) -> Job:
        return vision.start(account_id, body.recording_ids, body.calibration_ids)

    @api.get(base + "/jobs/latest")
    def latest_job(account_id: UUID) -> Job | None:
        return vision.latest(account_id)

    @api.get(base + "/jobs/{job_id}")
    def get_job(account_id: UUID, job_id: UUID) -> Job:
        return vision.get(account_id, job_id)

    @api.post(base + "/jobs/{job_id}/cancel")
    def cancel_job(account_id: UUID, job_id: UUID) -> Job:
        return vision.cancel(account_id, job_id)

    @api.get(base + "/jobs/{job_id}/review")
    def review_job(account_id: UUID, job_id: UUID) -> dict[str, object]:
        review = vision.review(account_id, job_id)
        return {
            "job": review.job,
            "roster_revision": review.roster_revision,
            "proposals": review.proposals,
            "sources": [
                {
                    "media": source.media,
                    "sampled": source.sampled,
                    "screens": source.screens,
                    "reviews": source.reviews,
                    "cells": source.cells,
                    "matched": source.matched,
                }
                for source in review.sources
            ],
        }

    @api.get(base + "/jobs/{job_id}/crop/{crop_id}", response_class=FileResponse)
    def vision_crop(account_id: UUID, job_id: UUID, crop_id: str) -> FileResponse:
        return FileResponse(
            vision.crop(account_id, job_id, crop_id),
            media_type="image/png",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    @api.get(base + "/jobs/{job_id}/attributes")
    def attribute_draft(account_id: UUID, job_id: UUID, stats_only: bool = False) -> AttributeDraft:
        return vision.attribute_draft(account_id, job_id, stats_only=stats_only)

    @api.get(base + "/jobs/{job_id}/missing-copies")
    def missing_copies(account_id: UUID, job_id: UUID) -> AttributeDraft:
        return vision.missing_copy_draft(account_id, job_id)

    @api.get(base + "/jobs/{job_id}/essence-recovery")
    def essence_recovery(account_id: UUID, job_id: UUID) -> AttributeDraft:
        return vision.essence_recovery_draft(account_id, job_id)

    @api.get(base + "/jobs/{job_id}/outfits")
    def review_outfits(account_id: UUID, job_id: UUID) -> OutfitReview:
        return vision.review_outfits(account_id, job_id)

    @api.post(base + "/jobs/{job_id}/outfits")
    def confirm_outfit(account_id: UUID, job_id: UUID, body: OutfitInput) -> MasterProfile:
        return vision.confirm_outfit(
            account_id,
            job_id,
            body.crop,
            body.catalog_id,
            body.available,
            body.level,
            overwrite=body.overwrite,
        )

    @api.get(base + "/jobs/{job_id}/identities")
    def search_identity(
        account_id: UUID,
        job_id: UUID,
        kind: CatalogKind,
        name: str = Query(min_length=1, max_length=120),
    ) -> tuple[Candidate, ...]:
        job = vision.get(account_id, job_id)
        catalog = vision.catalog.build(job.region, revision=job.revision)
        term = name.strip().casefold()
        return tuple(
            Candidate(ident, match.entry.name, 0)
            for (scope, ident), match in catalog.entries.items()
            if scope == kind and (term in match.entry.name.casefold() or term == ident)
        )[:30]

    @api.post(base + "/jobs/{job_id}/preview")
    def preview(account_id: UUID, job_id: UUID, body: ImportInput) -> dict[str, object]:
        changes = vision.import_roster(
            account_id,
            job_id,
            tuple(ImportChoice(**item.model_dump()) for item in body.choices),
            body.roster_revision,
            commit=False,
        )
        return {"approval": approval_for(account_id, job_id, body), "changes": changes}

    @api.post(base + "/jobs/{job_id}/confirm")
    def confirm(account_id: UUID, job_id: UUID, body: ImportInput) -> tuple[ImportChange, ...]:
        if not compare_digest(approval_for(account_id, job_id, body), body.approval):
            raise Conflict("Preview the proposed changes before confirming the import.")
        return vision.import_roster(
            account_id,
            job_id,
            tuple(ImportChoice(**item.model_dump()) for item in body.choices),
            body.roster_revision,
            commit=True,
        )
