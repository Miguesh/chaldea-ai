from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import UUID

from chaldea_ai.application.contracts import ApplicationError
from chaldea_ai.application.intelligence import explain
from chaldea_ai.application.planning import RankingObjective
from chaldea_ai.bootstrap import Runtime
from chaldea_ai.domain.account import (
    AppendProgress,
    AppendState,
    ClassScoreEffect,
    EssenceStat,
    ServantStat,
    SpoilerPreference,
)
from chaldea_ai.domain.battle import np_readiness
from chaldea_ai.domain.catalog import CatalogKind, Region
from chaldea_ai.domain.evidence import Evidence
from chaldea_ai.domain.mechanics import MECHANICS_SOURCES, MECHANICS_VERSION
from chaldea_ai.domain.progression import DevelopmentFocus, Objective, ServantRole
from chaldea_ai.infrastructure.ollama import OllamaExplanation
from chaldea_ai.infrastructure.planning_data import (
    demo_data,
    encode_data,
    read_data,
    read_guidance_request,
    read_verified_scenario,
)
from chaldea_ai.infrastructure.video import Crop, evaluate_manifest, sample_video
from chaldea_ai.interfaces.console_io import emit, write_output
from chaldea_ai.interfaces.dashboard import render_dashboard

type Subcommands = argparse._SubParsersAction[argparse.ArgumentParser]


def _decimal(value: str) -> Decimal:
    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("Expected a decimal value.") from exc


def _region(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--region", type=Region, choices=list(Region), required=True)


def _stats(parser: argparse.ArgumentParser, fields: type[ServantStat] | type[EssenceStat]) -> None:
    parser.add_argument("account_id", type=UUID)
    parser.add_argument("owned_id", type=UUID)
    for field in fields:
        parser.add_argument(f"--{field.value.replace('_', '-')}", type=int)


def _account_commands(
    groups: Subcommands, account: Subcommands, servant: Subcommands, catalog: Subcommands
) -> None:
    sync = catalog.add_parser("sync-atlas", help="Fetch a pinned regional Atlas Academy index.")
    _region(sync)
    sync.add_argument(
        "--offline-snapshot", metavar="SNAPSHOT", help="Import from the local archive."
    )
    catalog.add_parser("verify-archive", help="Verify local Atlas manifests and payload hashes.")
    exports = catalog.add_parser("atlas-exports", help="Refresh the local Atlas NA data library.")
    export_mode = exports.add_mutually_exclusive_group()
    export_mode.add_argument("--status", action="store_true", help="Read the installed revision.")
    export_mode.add_argument(
        "--media", action="store_true", help="Download missing NA media references."
    )
    quests = catalog.add_parser(
        "atlas-quests", help="Install or inspect local NA Advanced Quest data."
    )
    quest_source = quests.add_mutually_exclusive_group()
    quest_source.add_argument(
        "--fetch", action="store_true", help="Download the current phase structures from Atlas."
    )
    quest_source.add_argument(
        "--manifest", type=Path, metavar="FILE", help="Import an authorized local manifest."
    )
    quests.add_argument(
        "--profiles",
        type=Path,
        metavar="FILE",
        help="Import local replay profiles matching phase digests.",
    )
    evidence = catalog.add_parser("evidence", help="Normalize and archive pinned Atlas evidence.")
    _region(evidence)
    evidence.add_argument("--snapshot", required=True)
    evidence.add_argument("--offline", action="store_true")
    kinds = evidence.add_mutually_exclusive_group(required=True)
    kinds.add_argument("--rules", action="store_true")
    kinds.add_argument("--servant", metavar="ATLAS_ID")
    kinds.add_argument("--quest", type=int)
    kinds.add_argument("--materials", action="store_true")
    evidence.add_argument("--phase", type=int, default=1)
    kinds.add_argument("--essence", metavar="ATLAS_ID")
    snapshots = catalog.add_parser("snapshots", help="List regional catalog snapshots.")
    _region(snapshots)
    entries = catalog.add_parser("search", help="Search a pinned local catalog.")
    _region(entries)
    entries.add_argument("--snapshot", required=True)
    entries.add_argument("--kind", type=CatalogKind, choices=list(CatalogKind))
    entries.add_argument("--name", default="")

    edit = account.add_parser("edit", help="Edit selected profile fields.")
    edit.add_argument("account_id", type=UUID)
    edit.add_argument("--name")
    edit.add_argument("--story")
    edit.add_argument("--team-cost", type=int)
    edit.add_argument("--spoilers", type=SpoilerPreference, choices=list(SpoilerPreference))
    edit.add_argument("--preference", action="append")
    edit.add_argument("--objective", action="append")
    dashboard = account.add_parser("dashboard", help="Export a private, offline roster dashboard.")
    dashboard.add_argument("account_id", type=UUID)
    dashboard.add_argument("--output", type=Path, required=True)
    score = account.add_parser("class-score", help="Set one Class Score effect.")
    score.add_argument("account_id", type=UUID)
    score.add_argument("class_id")
    score.add_argument("effect_id")
    score.add_argument("--unit", required=True)
    score.add_argument("--value", type=_decimal, help="Leave absent to record unknown.")

    _stats(servant.add_parser("edit", help="Set selected Servant attributes."), ServantStat)
    skill = servant.add_parser("set-skill", help="Record an active or Append Skill.")
    skill.add_argument("account_id", type=UUID)
    skill.add_argument("owned_id", type=UUID)
    skill.add_argument("skill_id")
    skill.add_argument("--append", action="store_true")
    progress = skill.add_mutually_exclusive_group(required=True)
    progress.add_argument("--level", type=int)
    progress.add_argument("--locked", action="store_true")

    essence = groups.add_parser("essence", help="Manage owned Craft Essences.")
    actions = essence.add_subparsers(dest="action", required=True)
    add = actions.add_parser("add", help="Add a distinct owned Craft Essence copy.")
    add.add_argument("account_id", type=UUID)
    add.add_argument("--snapshot", required=True)
    add.add_argument("--catalog-id", required=True)
    add.add_argument("--level", type=int)
    _stats(actions.add_parser("edit", help="Set selected Craft Essence attributes."), EssenceStat)


def _scanner_commands(groups: Subcommands) -> None:
    scan = groups.add_parser("scan", help="Review local Servant level video observations.")
    actions = scan.add_subparsers(dest="action", required=True)
    evaluate = actions.add_parser("evaluate", help="Measure level OCR on labeled local recordings.")
    evaluate.add_argument("manifest", type=Path)
    record = actions.add_parser("capture", help="OCR an existing Servant's current level.")
    record.add_argument("account_id", type=UUID)
    record.add_argument("servant_id", type=UUID)
    record.add_argument("video", type=Path)
    record.add_argument("--crop", required=True, metavar="X,Y,WIDTH,HEIGHT")
    record.add_argument("--interval-ms", type=int, default=500)
    record.add_argument("--max-frames", type=int, default=12)
    for action, help_text in (
        ("show", "View observations and the proposed level."),
        ("apply", "Confirm the proposed or corrected level."),
        ("dismiss", "Dismiss this session without changing the roster."),
    ):
        command = actions.add_parser(action, help=help_text)
        command.add_argument("account_id", type=UUID)
        command.add_argument("scan_id", type=UUID)
        if action == "apply":
            command.add_argument("--level", type=int, help="Correct the OCR result.")
            command.add_argument("--replace-confirmed", action="store_true")


def _strategy_commands(groups: Subcommands) -> None:
    strategy = groups.add_parser("strategy", help="Evaluate pinned progression and battle data.")
    actions = strategy.add_subparsers(dest="action", required=True)
    demo = actions.add_parser("demo-data", help="Write a synthetic planning input.")
    demo.add_argument("--output", type=Path)
    upgrades = actions.add_parser(
        "atlas-upgrades", help="Fetch upgrade costs for a pinned Atlas Servant."
    )
    upgrades.add_argument("account_id", type=UUID)
    upgrades.add_argument("servant_id", type=UUID)
    upgrades.add_argument("--output", type=Path, required=True)
    upgrades.add_argument("--offline", action="store_true")
    advise = actions.add_parser("advise", help="Route a typed objective to a deterministic tool.")
    advise.add_argument("account_id", type=UUID)
    advise.add_argument("request", type=Path)
    advise.add_argument(
        "--data", type=Path, help="Pinned planning input for team, farm or development objectives."
    )
    np = actions.add_parser("np", help="Evaluate verified NA NP activation and gauge capacity.")
    _region(np)
    np.add_argument("--np-level", type=int, required=True)
    np.add_argument("--gauge", type=int, required=True)
    verified = actions.add_parser(
        "verified-plan", help="Rank a pinned NA NP scenario from archived game data."
    )
    verified.add_argument("account_id", type=UUID)
    verified.add_argument("data", type=Path)
    verified.add_argument("--top", type=int, default=5)
    verified.add_argument(
        "--fetch",
        action="store_true",
        help="Retrieve missing Atlas evidence at the pinned revision.",
    )
    verified.add_argument(
        "--objective",
        type=RankingObjective,
        choices=list(RankingObjective),
        default=RankingObjective.MINIMUM_ACTIONS,
    )
    for action, help_text in (
        ("plan", "Rank valid teams and emit deterministic replay traces."),
        ("farm", "Estimate AP efficiency using supplied drop observations."),
        ("nurture", "Calculate upgrades for one Servant or a roster."),
    ):
        command = actions.add_parser(action, help=help_text)
        command.add_argument("account_id", type=UUID)
        command.add_argument("data", type=Path)
        if action == "plan":
            command.add_argument("quest")
            command.add_argument("--top", type=int, default=5)
            command.add_argument("--ollama-model", help="Optional installed local model.")
            command.add_argument(
                "--objective",
                type=RankingObjective,
                choices=list(RankingObjective),
                default=RankingObjective.MINIMUM_ACTIONS,
            )
        else:
            command.add_argument("--accessible", action="append", metavar="QUEST_ID")
        if action == "farm":
            command.add_argument("material")
        if action == "nurture":
            command.add_argument("--servant", type=UUID)
            command.add_argument("--track", required=True)
            command.add_argument("--target", type=int, required=True)
            command.add_argument(
                "--objective", type=Objective, choices=list(Objective), default=Objective.CUSTOM
            )
            command.add_argument("--role", type=ServantRole, choices=list(ServantRole))
            command.add_argument("--target-source")
    future = actions.add_parser(
        "jp-differences", help="Show JP-only catalog entries when spoilers are enabled."
    )
    future.add_argument("account_id", type=UUID)
    future.add_argument("--na", required=True, metavar="SNAPSHOT")
    future.add_argument("--jp", required=True, metavar="SNAPSHOT")


def register(
    groups: Subcommands, account: Subcommands, servant: Subcommands, catalog: Subcommands
) -> None:
    _account_commands(groups, account, servant, catalog)
    _scanner_commands(groups)
    _strategy_commands(groups)


def _changes[T: (ServantStat, EssenceStat)](
    args: argparse.Namespace, enum: type[T]
) -> dict[T, int]:
    return {field: value for field in enum if (value := getattr(args, field.value)) is not None}


def _scan(args: argparse.Namespace, runtime: Runtime) -> None:
    scanner = runtime.scanner
    match args.action:
        case "evaluate":
            emit(evaluate_manifest(args.manifest))
        case "capture":
            crop = Crop.parse(args.crop)
            scan = scanner.capture(
                args.account_id,
                args.servant_id,
                lambda: sample_video(
                    args.video, crop, interval_ms=args.interval_ms, max_frames=args.max_frames
                ),
            )
            emit({"scan": scan, "proposal": scan.proposal()})
        case "show":
            scan = scanner.get(args.account_id, args.scan_id)
            emit({"scan": scan, "proposal": scan.proposal()})
        case "apply":
            emit(
                scanner.apply(
                    args.account_id,
                    args.scan_id,
                    corrected_level=args.level,
                    replace_confirmed=args.replace_confirmed,
                )
            )
        case "dismiss":
            emit(scanner.dismiss(args.account_id, args.scan_id))


def _strategy(args: argparse.Namespace, runtime: Runtime) -> None:
    match args.action:
        case "demo-data":
            write_output(demo_data(), args.output)
        case "atlas-upgrades":
            servant, snapshot = runtime.accounts.servant_snapshot(args.account_id, args.servant_id)
            data = runtime.atlas_catalog.upgrade_data(
                servant.reference, snapshot, offline=args.offline
            )
            write_output(encode_data(data), args.output)
        case "np":
            emit(np_readiness(args.np_level, args.gauge, args.region))
        case "verified-plan":
            _verified_plan(args, runtime)
        case "advise":
            request, request_digest = read_guidance_request(args.request)
            guidance_data, digest = read_data(args.data) if args.data is not None else (None, None)
            emit(
                {
                    "guidance": runtime.guidance.analyze(args.account_id, request, guidance_data),
                    "request_sha256": request_digest,
                    "input_sha256": digest,
                }
            )
        case "jp-differences":
            emit(runtime.intelligence.compare(args.account_id, args.na, args.jp))
        case "plan":
            data, digest = read_data(args.data)
            report = runtime.planning.rank(
                args.account_id, data, args.quest, top=args.top, objective=args.objective
            )
            commentary = explain(report)
            if args.ollama_model:
                try:
                    commentary = explain(report, OllamaExplanation(args.ollama_model))
                except ApplicationError as exc:
                    print(f"chaldea: {exc} Using deterministic explanation.", file=sys.stderr)
            emit({"report": report, "input_sha256": digest, "explanation": commentary})
        case "farm" | "nurture":
            data, digest = read_data(args.data)
            accessible = frozenset(args.accessible) if args.accessible is not None else None
            result: object
            if args.action == "farm":
                result = runtime.planning.farm(
                    args.account_id, data, args.material, accessible=accessible
                )
            else:
                if (args.role is None) != (args.target_source is None):
                    raise ApplicationError("Provide --role and --target-source together.")
                focus = (
                    DevelopmentFocus(args.role, args.target_source)
                    if args.role is not None
                    else None
                )
                result = runtime.planning.nurture(
                    args.account_id,
                    data,
                    args.track,
                    args.target,
                    servant_id=args.servant,
                    objective=args.objective,
                    accessible=accessible,
                    focus=focus,
                )
            emit(
                {
                    "scope": data.scope,
                    "region": data.region,
                    "snapshot_id": data.snapshot_id,
                    "input_sha256": digest,
                    "results": result,
                }
            )


def _verified_plan(args: argparse.Namespace, runtime: Runtime) -> None:
    request, digest = read_verified_scenario(args.data)
    result = runtime.verified_planning.analyze(
        args.account_id,
        request,
        offline=not args.fetch,
        top=args.top,
        objective=args.objective,
    )
    emit(
        {
            "outcome": result.outcome,
            "detail": result.detail,
            "mechanics_version": MECHANICS_VERSION,
            "mechanics_sources": MECHANICS_SOURCES,
            "input_sha256": digest,
            "atlas_evidence": result.atlas_evidence,
            "evaluated_builds": result.evaluated_builds,
            "conditions": request.conditions,
            "phase": result.phase,
            "enemy_hash": result.enemy_hash,
            "report": result.report,
            "explanation": explain(result.report) if result.report is not None else (),
        }
    )


def dispatch(args: argparse.Namespace, runtime: Runtime) -> None:
    service = runtime.accounts
    match args.group, args.action:
        case "catalog", "sync-atlas":
            if args.offline_snapshot:
                release = service.import_catalog(
                    runtime.atlas_catalog.load_archived(args.region, args.offline_snapshot)
                )
            else:
                release = service.load_catalog(runtime.atlas_catalog, args.region)
            emit({"snapshot": release.snapshot, "entries": len(release.entries)})
        case "catalog", "verify-archive":
            emit(runtime.atlas_archive.verify())
        case "catalog", "atlas-exports":
            emit(
                runtime.atlas_exports.status()
                if args.status
                else runtime.atlas_exports.refresh(download_media=args.media)
            )
        case "catalog", "atlas-quests":
            if args.fetch and args.profiles:
                raise ApplicationError(
                    "Install fetched structures and local replay profiles separately."
                )
            emit(
                runtime.advanced_quests.install_data(
                    download=args.fetch,
                    manifest=args.manifest,
                    profiles=args.profiles,
                )
            )
        case "catalog", "evidence":
            snapshot = service.catalog_snapshot(args.region, args.snapshot)
            provider = runtime.atlas_catalog
            if args.rules:
                emit(provider.rules(snapshot, offline=args.offline))
            elif args.servant:
                emit(provider.servant_facts(snapshot, args.servant, offline=args.offline))
            elif args.quest is not None:
                emit(provider.quest_facts(snapshot, args.quest, args.phase, offline=args.offline))
            elif args.essence:
                emit(provider.essence_facts(snapshot, args.essence, offline=args.offline))
            else:
                materials, source = provider.materials(snapshot, offline=args.offline)
                emit({"materials": materials, "source": source})
        case "catalog", "snapshots":
            emit(service.catalog_snapshots(args.region))
        case "catalog", "search":
            emit(
                service.catalog_entries(args.region, args.snapshot, kind=args.kind, name=args.name)
            )
        case "account", "edit":
            emit(
                service.edit_profile(
                    args.account_id,
                    name=args.name,
                    story=args.story,
                    cost_limit=args.team_cost,
                    spoilers=args.spoilers,
                    preferences=tuple(args.preference) if args.preference else None,
                    objectives=tuple(args.objective) if args.objective else None,
                )
            )
        case "account", "dashboard":
            write_output(render_dashboard(service.export(args.account_id)), args.output)
        case "account", "class-score":
            magnitude = (
                Evidence.confirmed(args.value, datetime.now(UTC))
                if args.value is not None
                else Evidence()
            )
            effect = ClassScoreEffect(args.effect_id, args.unit, magnitude)
            service.set_class_score_effect(args.account_id, args.class_id, effect)
            emit(effect)
        case "servant", "edit":
            emit(service.edit_servant(args.account_id, args.owned_id, _changes(args, ServantStat)))
        case "servant", "set-skill":
            if args.locked and not args.append:
                raise ApplicationError("Use --append to mark a locked Append Skill.")
            progress = args.level
            if args.append:
                progress = AppendProgress(
                    AppendState.LOCKED if args.locked else AppendState.UNLOCKED, args.level
                )
            emit(service.edit_skill(args.account_id, args.owned_id, args.skill_id, progress))
        case "essence", "add":
            emit(
                service.add_craft_essence(
                    args.account_id, args.catalog_id, args.snapshot, level=args.level
                )
            )
        case "essence", "edit":
            emit(service.edit_essence(args.account_id, args.owned_id, _changes(args, EssenceStat)))
        case "scan", _:
            _scan(args, runtime)
        case "strategy", _:
            _strategy(args, runtime)
