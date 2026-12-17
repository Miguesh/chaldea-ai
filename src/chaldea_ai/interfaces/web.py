import re
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from importlib.metadata import version
from pathlib import Path
from threading import BoundedSemaphore
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles

from chaldea_ai.application.contracts import (
    ApplicationError,
    Conflict,
    MissingEvidence,
    NotFound,
)
from chaldea_ai.application.guidance import Guidance
from chaldea_ai.application.planning import NurturingGoal, StrategyReport
from chaldea_ai.application.verified_planning import VerifiedAssessment
from chaldea_ai.bootstrap import Runtime
from chaldea_ai.domain.account import (
    AppendProgress,
    AppendState,
    ClassScoreEffect,
    MasterProfile,
    OwnedCraftEssence,
    OwnedServant,
    SpoilerPreference,
)
from chaldea_ai.domain.battle import UnsupportedMechanic
from chaldea_ai.domain.catalog import CatalogKind, CatalogSnapshot, Region
from chaldea_ai.domain.essence import EssenceCategory
from chaldea_ai.domain.evidence import DomainError, Evidence
from chaldea_ai.domain.mechanics import MECHANICS_VERSION
from chaldea_ai.infrastructure.artwork_catalog import (
    GalleryFilters,
    GalleryOwnership,
    GalleryPage,
    GalleryRecord,
    GallerySort,
)
from chaldea_ai.infrastructure.atlas_exports import AtlasExportStatus, AtlasRefresh
from chaldea_ai.infrastructure.atlas_local_art import AtlasLocalArt, EssenceArtPurpose, LocalArtKind
from chaldea_ai.infrastructure.codec import decode_backup, encode_backup
from chaldea_ai.infrastructure.database import SCHEMA_VERSION
from chaldea_ai.infrastructure.essence_catalog import EssencePage
from chaldea_ai.infrastructure.planning_data import demo_planning_data
from chaldea_ai.interfaces.web_advanced_quests import advanced_quest_routes
from chaldea_ai.interfaces.web_exhibition import exhibition_routes
from chaldea_ai.interfaces.web_models import (
    AccountDetail,
    AdviceInput,
    CatalogPage,
    DevelopmentInput,
    EditAccount,
    EditEssence,
    EditServant,
    EditSkill,
    NewAccount,
    NewOwned,
    OperationInput,
    ScoreInput,
    SystemStatus,
    VerifiedOperationInput,
)
from chaldea_ai.interfaces.web_vision import story_routes, vision_routes

_BODY_MAX = 8_000_000
_APPROVED_MEDIA = re.compile(r"/approved-media/[0-9a-f]{64}\.(webp|avif|png|jpg)")
_CAPABILITIES = (
    "account-backup-v1",
    "regional-catalog",
    "material-planning",
    "synthetic-np-replay",
    MECHANICS_VERSION,
    "deterministic-guidance",
)


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def create_web_app(runtime: Runtime, *, frontend: Path | None = None) -> FastAPI:
    app = FastAPI(
        title="CHALDE.AI Local API",
        version=version("chaldea-ai"),
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json",
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    api = APIRouter(prefix="/api/v1")
    vision_routes(api, runtime.vision)
    story_routes(api, runtime.accounts, runtime.story, runtime.story_source)
    exhibition_routes(api, runtime.exhibition, runtime.essences)
    advanced_quest_routes(api, runtime.accounts, runtime.advanced_quests, runtime.quest_model)
    accounts = runtime.accounts
    artwork = runtime.atlas_exports.gallery
    local_art = AtlasLocalArt(runtime.atlas_exports.root)
    jobs = BoundedSemaphore(2)

    @app.middleware("http")
    async def local_boundary(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if request.url.path.startswith("/api/"):
            if request.headers.get("sec-fetch-site") == "cross-site":
                return _error(403, "cross-origin", "Use the local CHALDE.AI origin.")
            supplied_origin = request.headers.get("origin")
            origin = f"{request.url.scheme}://{request.url.netloc}"
            if supplied_origin is not None and supplied_origin != origin:
                return _error(403, "cross-origin", "Use the local CHALDE.AI origin.")
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                if request.headers.get("x-chaldea-request") != "1":
                    return _error(403, "write-header-required", "Missing local write header.")
                if "transfer-encoding" in request.headers:
                    return _error(411, "body-length-required", "Send a fixed-length request body.")
                length = request.headers.get("content-length", "")
                if request.method == "DELETE" and not length:
                    length = "0"
                if not length.isascii() or not length.isdecimal() or len(length) > 12:
                    return _error(411, "body-length-required", "Send a bounded request body.")
                if int(length) > _BODY_MAX:
                    return _error(413, "body-too-large", "Request exceeds the 8 MB limit.")
                if (
                    int(length)
                    and request.headers.get("content-type", "").split(";")[0].strip().lower()
                    != "application/json"
                ):
                    return _error(415, "json-required", "Send an application/json body.")
        response: Response = await call_next(request)
        path = request.url.path
        if path.startswith("/api/v1/private-art/media/"):
            response.headers["Cache-Control"] = "private, no-store"
        elif path.startswith("/api/") or path == "/approved-media/manifest.json":
            response.headers["Cache-Control"] = "no-store"
        elif response.status_code in {200, 304} and _APPROVED_MEDIA.fullmatch(path):
            response.headers["Cache-Control"] = "private, max-age=86400, immutable"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; img-src 'self' data:; "
            "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, error: RequestValidationError) -> JSONResponse:
        fields = ", ".join(".".join(map(str, item["loc"])) for item in error.errors()[:4])
        return _error(422, "invalid-input", f"Check the input fields ({fields}).")

    @app.exception_handler(DomainError)
    @app.exception_handler(ApplicationError)
    async def application_error(_request: Request, error: Exception) -> JSONResponse:
        if isinstance(error, NotFound):
            return _error(404, "not-found", str(error))
        if isinstance(error, Conflict):
            return _error(409, "conflict", str(error))
        if isinstance(error, MissingEvidence):
            return _error(422, "missing-data", str(error))
        if isinstance(error, UnsupportedMechanic):
            return _error(422, "unsupported-mechanics", str(error))
        return _error(422, "invalid-operation", str(error))

    @app.exception_handler(sqlite3.Error)
    @app.exception_handler(OSError)
    async def storage_error(_request: Request, _exc: Exception) -> JSONResponse:
        return _error(
            503, "storage-unavailable", "Local storage is unavailable. Check the database."
        )

    def status() -> SystemStatus:
        state: Literal["ready", "uninitialized", "upgrade-required", "unavailable"]
        snapshots: tuple[CatalogSnapshot, ...]
        try:
            installed = runtime.database.installed_version()
            if installed is None:
                state = "uninitialized"
                snapshots = ()
            elif installed != SCHEMA_VERSION:
                state = "upgrade-required"
                snapshots = ()
            else:
                state = "ready"
                snapshots = (
                    *accounts.catalog_snapshots(Region.NA),
                    *accounts.catalog_snapshots(Region.JP),
                )
        except (ApplicationError, OSError, sqlite3.Error):
            state, installed, snapshots = "unavailable", None, ()
        return SystemStatus(
            version=app.version,
            database=state,
            schema_version=installed,
            expected_schema_version=SCHEMA_VERSION,
            snapshots=snapshots,
            capabilities=_CAPABILITIES,
        )

    @api.get("/system")
    def system() -> SystemStatus:
        return status()

    @api.post("/system/initialize")
    def initialize() -> SystemStatus:
        runtime.database.initialize()
        return status()

    @api.get("/accounts")
    def list_accounts() -> tuple[MasterProfile, ...]:
        return accounts.list_profiles()

    @api.post("/accounts", status_code=201)
    def create_account(data: NewAccount) -> MasterProfile:
        return accounts.create(data.name, data.region, spoilers=data.spoilers)

    @api.post("/accounts/restore", status_code=201)
    async def restore_account(request: Request) -> MasterProfile:
        backup = decode_backup(await request.body())
        return await run_in_threadpool(accounts.restore, backup)

    @api.get("/accounts/{account_id}")
    def account_detail(account_id: UUID) -> AccountDetail:
        content = accounts.export(account_id)
        return AccountDetail(
            account=content.account,
            catalog=content.catalog,
            pending_scan_count=runtime.scanner.pending_count(account_id),
        )

    @api.patch("/accounts/{account_id}")
    def edit_account(account_id: UUID, data: EditAccount) -> MasterProfile:
        return accounts.edit_profile(
            account_id,
            name=data.name,
            story=data.story,
            cost_limit=data.team_cost,
            spoilers=data.spoilers,
            preferences=data.preferences,
            objectives=data.objectives,
        )

    @api.get("/accounts/{account_id}/backup")
    def backup_account(account_id: UUID) -> Response:
        return Response(
            encode_backup(accounts.export(account_id)),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="chaldea-account.json"'},
        )

    @api.post("/accounts/{account_id}/servants", status_code=201)
    def new_servant(account_id: UUID, data: NewOwned) -> OwnedServant:
        return accounts.add_servant(account_id, data.catalog_id, data.snapshot_id, level=data.level)

    @api.patch("/accounts/{account_id}/servants/{owned_id}")
    def edit_servant(account_id: UUID, owned_id: UUID, data: EditServant) -> OwnedServant:
        return accounts.edit_servant(
            account_id, owned_id, data.stats, expected_updated_at=data.expected_updated_at
        )

    @api.put("/accounts/{account_id}/servants/{owned_id}/skill")
    def edit_skill(account_id: UUID, owned_id: UUID, data: EditSkill) -> OwnedServant:
        progress: int | AppendProgress
        if data.kind == "append":
            progress = (
                AppendProgress(AppendState.LOCKED)
                if data.level is None
                else AppendProgress(AppendState.UNLOCKED, data.level)
            )
        elif data.level is None:
            raise DomainError("Enter the confirmed active skill level.")
        else:
            progress = data.level
        return accounts.edit_skill(
            account_id,
            owned_id,
            data.skill_id,
            progress,
            expected_updated_at=data.expected_updated_at,
        )

    @api.delete("/accounts/{account_id}/servants/{owned_id}", status_code=204)
    def remove_servant(account_id: UUID, owned_id: UUID) -> Response:
        accounts.remove_owned(account_id, owned_id, CatalogKind.SERVANT)
        return Response(status_code=204)

    @api.post("/accounts/{account_id}/essences", status_code=201)
    def new_essence(account_id: UUID, data: NewOwned) -> OwnedCraftEssence:
        return accounts.add_craft_essence(
            account_id, data.catalog_id, data.snapshot_id, level=data.level
        )

    @api.patch("/accounts/{account_id}/essences/{owned_id}")
    def edit_essence(account_id: UUID, owned_id: UUID, data: EditEssence) -> OwnedCraftEssence:
        return accounts.edit_essence(
            account_id, owned_id, data.stats, expected_updated_at=data.expected_updated_at
        )

    @api.delete("/accounts/{account_id}/essences/{owned_id}", status_code=204)
    def remove_essence(account_id: UUID, owned_id: UUID) -> Response:
        accounts.remove_owned(account_id, owned_id, CatalogKind.CRAFT_ESSENCE)
        return Response(status_code=204)

    @api.put("/accounts/{account_id}/class-score")
    def class_score(account_id: UUID, data: ScoreInput) -> ClassScoreEffect:
        try:
            magnitude = (
                Evidence.confirmed(Decimal(data.value), datetime.now(UTC))
                if data.value is not None
                else Evidence()
            )
        except InvalidOperation as exc:
            raise DomainError("Enter a valid decimal Class Score value.") from exc
        effect = ClassScoreEffect(data.effect_id, data.unit, magnitude)
        accounts.set_class_score_effect(account_id, data.class_id, effect)
        return effect

    @api.get("/catalog/{region}/snapshots")
    def snapshots(region: Region) -> tuple[CatalogSnapshot, ...]:
        return accounts.catalog_snapshots(region)

    @api.get("/atlas/exports")
    def atlas_exports() -> AtlasExportStatus:
        return runtime.atlas_exports.status()

    @api.post("/atlas/exports/refresh")
    def refresh_atlas_exports(media: bool = False) -> AtlasRefresh:
        return runtime.atlas_exports.refresh(download_media=media)

    @api.post("/catalog/{region}/demo")
    def demo_catalog(region: Region) -> CatalogSnapshot:
        return accounts.load_catalog(runtime.demo_catalog, region).snapshot

    @api.post("/catalog/{region}/sync")
    def sync_catalog(region: Region) -> CatalogSnapshot:
        return accounts.load_catalog(runtime.atlas_catalog, region).snapshot

    @api.get("/catalog/{region}/entries")
    def catalog_entries(
        region: Region,
        snapshot: Annotated[str, Query(min_length=1, max_length=160)],
        name: Annotated[str, Query(max_length=120)] = "",
        kind: CatalogKind | None = None,
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 30,
    ) -> CatalogPage:
        entries = accounts.catalog_entries(region, snapshot, kind=kind, name=name.strip())
        return CatalogPage(items=entries[offset : offset + limit], total=len(entries))

    def gallery_spoilers(region: Region, account_id: UUID | None) -> bool:
        profile = (
            next((item for item in accounts.list_profiles() if item.id == account_id), None)
            if account_id
            else None
        )
        allowed = profile is not None and profile.spoiler_preference == SpoilerPreference.SHOW
        if region == Region.JP and not (allowed or (profile and profile.region == Region.JP)):
            raise NotFound("JP artwork requires a JP profile or enabled regional spoilers.")
        return allowed

    def local_previews(request: Request, region: Region, revision: str) -> bool:
        return (
            region == Region.NA
            and request.client is not None
            and request.client.host in {"127.0.0.1", "::1"}
            and local_art.inventory(revision) is not None
        )

    @api.get("/gallery/{region}/servants")
    def gallery(
        request: Request,
        region: Region,
        name: Annotated[str, Query(max_length=120)] = "",
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=60)] = 24,
        account_id: UUID | None = None,
        class_name: Annotated[str, Query(max_length=40)] = "",
        rarity: Annotated[int | None, Query(ge=0, le=5)] = None,
        ownership: GalleryOwnership = "all",
        sort: GallerySort = "number",
    ) -> GalleryPage:
        gallery_spoilers(region, account_id)
        owned: tuple[int, ...] = ()
        if ownership != "all":
            if account_id is None:
                raise DomainError("Select an account to filter by ownership.")
            owned = tuple(
                {
                    int(item.reference.catalog_id)
                    for item in accounts.get(account_id).servants
                    if item.reference.region == region
                    and item.reference.catalog_id.isascii()
                    and item.reference.catalog_id.isdecimal()
                }
            )
        result = artwork.page(
            region,
            name,
            offset,
            limit,
            filters=GalleryFilters(class_name, rarity, ownership, owned, sort),
        )
        return replace(
            result,
            local_previews=bool(
                result.release and local_previews(request, region, result.release.revision)
            ),
        )

    @api.get("/gallery/{region}/servants/{catalog_id}")
    def gallery_record(
        request: Request,
        region: Region,
        catalog_id: int,
        account_id: UUID | None = None,
    ) -> GalleryRecord:
        result = artwork.record(region, catalog_id, spoilers=gallery_spoilers(region, account_id))
        return replace(
            result, local_previews=local_previews(request, region, result.release.revision)
        )

    @api.get("/gallery/{region}/servants/{catalog_id}/art/{kind}/{variant}")
    def gallery_local_art(
        request: Request,
        region: Region,
        catalog_id: int,
        kind: LocalArtKind,
        variant: str,
        account_id: UUID | None = None,
    ) -> FileResponse:
        if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
            raise NotFound("Local artwork is available on the loopback console.")
        record = artwork.record(region, catalog_id, spoilers=gallery_spoilers(region, account_id))
        return FileResponse(local_art.resolve(record, kind, variant), media_type="image/png")

    @api.get("/gallery/NA/essences")
    def essence_gallery(
        name: Annotated[str, Query(max_length=120)] = "",
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=60)] = 24,
        category: EssenceCategory | None = None,
        rarity: Annotated[int | None, Query(ge=0, le=5)] = None,
    ) -> EssencePage:
        return runtime.essences.page(name.strip(), offset, limit, category, rarity)

    @api.get("/gallery/NA/essences/{catalog_id}")
    def essence_record(
        catalog_id: int, revision: Annotated[str | None, Query(pattern=r"^[a-f0-9]{6,64}$")] = None
    ) -> dict[str, object]:
        release, record = runtime.essences.record(catalog_id, revision)
        return {"release": release, "record": record}

    @api.get("/gallery/NA/essences/{catalog_id}/art")
    def gallery_essence_art(
        request: Request,
        catalog_id: int,
        purpose: EssenceArtPurpose = "thumbnail",
        revision: Annotated[str | None, Query(pattern=r"^[a-f0-9]{6,64}$")] = None,
    ) -> FileResponse:
        installed = runtime.atlas_exports.installed(revision)
        release = (
            installed[1]
            if installed
            else (
                artwork.page(Region.NA, "", 0, 1).release
                if revision is None and purpose == "thumbnail"
                else None
            )
        )
        if not release or not local_previews(request, Region.NA, release.revision):
            raise NotFound("Local artwork is unavailable for this Atlas release.")
        return FileResponse(
            local_art.essence(release.revision, catalog_id, purpose), media_type="image/png"
        )

    @api.post("/accounts/{account_id}/development")
    def development(account_id: UUID, data: DevelopmentInput) -> tuple[NurturingGoal, ...]:
        servant, snapshot = accounts.servant_snapshot(account_id, data.servant_id)
        if snapshot.synthetic:
            planning = demo_planning_data()
            if snapshot.region != planning.region:
                raise MissingEvidence("The synthetic development example is available in NA.")
        else:
            planning = runtime.atlas_catalog.upgrade_data(
                servant.reference, snapshot, offline=not data.fetch_atlas
            )
        return runtime.planning.nurture(
            account_id,
            planning,
            data.track,
            data.target,
            servant_id=data.servant_id,
            objective=data.objective,
            focus=data.focus,
        )

    def run_operation[T](work: Callable[[], T]) -> T | JSONResponse:
        if not jobs.acquire(blocking=False):
            return _error(429, "operations-busy", "Wait for a running operation to finish.")
        try:
            return work()
        finally:
            jobs.release()

    @api.post("/accounts/{account_id}/operations/demo", response_model=StrategyReport)
    def demo_operation(account_id: UUID, data: OperationInput) -> StrategyReport | JSONResponse:
        return run_operation(
            lambda: runtime.planning.rank(
                account_id,
                demo_planning_data(),
                "demo-field",
                objective=data.objective,
                top=data.top,
                max_teams=1_000,
                state_budget=25_000,
            )
        )

    @api.post("/accounts/{account_id}/operations/verified", response_model=VerifiedAssessment)
    def verified_operation(
        account_id: UUID, data: VerifiedOperationInput
    ) -> VerifiedAssessment | JSONResponse:
        return run_operation(
            lambda: runtime.verified_planning.analyze(
                account_id,
                data.scenario,
                offline=True,
                top=data.top,
                objective=data.objective,
            )
        )

    @api.post("/accounts/{account_id}/guidance", response_model=Guidance)
    def guidance(account_id: UUID, data: AdviceInput) -> Guidance | JSONResponse:
        if data.use_demo and data.planning is not None:
            raise DomainError("Select the demo or provide planning data.")
        planning = demo_planning_data() if data.use_demo else data.planning
        return run_operation(lambda: runtime.guidance.analyze(account_id, data.objective, planning))

    app.include_router(api)
    if frontend is not None:
        app.mount("/", StaticFiles(directory=frontend, html=True), name="console")
    return app
