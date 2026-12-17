import argparse
import logging
import sqlite3
import sys
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from uuid import UUID

from chaldea_ai.application.contracts import ApplicationError
from chaldea_ai.bootstrap import Runtime, create_runtime
from chaldea_ai.domain.account import SpoilerPreference
from chaldea_ai.domain.catalog import Region
from chaldea_ai.domain.evidence import DomainError
from chaldea_ai.infrastructure.codec import decode_backup, encode_backup
from chaldea_ai.infrastructure.database import SCHEMA_VERSION, Database
from chaldea_ai.interfaces import commands
from chaldea_ai.interfaces.console_io import emit, write_output

_log = logging.getLogger(__name__)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="chaldea", description="CHALDE.AI local account tools.")
    parser.add_argument("--db", type=Path, help="SQLite file (overrides CHALDEA_DB).")
    parser.add_argument("--verbose", action="store_true", help="Log operation status to stderr.")
    groups = parser.add_subparsers(dest="group", required=True)
    groups.add_parser("doctor", help="Check the local environment and database configuration.")
    server = groups.add_parser("serve", help="Serve the local API and console on 127.0.0.1.")
    server.add_argument(
        "--host",
        choices=("127.0.0.1", "0.0.0.0"),
        default="127.0.0.1",
        help="Use 0.0.0.0 only inside a container published on host loopback.",
    )
    server.add_argument(
        "--port", type=int, default=8765, choices=range(1024, 65536), metavar="PORT"
    )
    server.add_argument("--frontend", type=Path, default=Path("frontend/dist"))
    server.add_argument("--api-only", action="store_true")

    db = groups.add_parser("db", help="Manage the database.")
    db.add_subparsers(dest="action", required=True).add_parser("init", help="Apply migrations.")

    catalog = groups.add_parser("catalog", help="Manage the local catalog.")
    catalog_commands = catalog.add_subparsers(dest="action", required=True)
    seed = catalog_commands.add_parser("seed-demo", help="Install explicitly synthetic data.")
    seed.add_argument("--region", type=Region, choices=list(Region), required=True)

    account = groups.add_parser("account", help="Manage local Master accounts.")
    account_commands = account.add_subparsers(dest="action", required=True)
    create = account_commands.add_parser("create", help="Create an account.")
    create.add_argument("--name", required=True)
    create.add_argument("--region", type=Region, choices=list(Region), required=True)
    create.add_argument("--spoilers", type=SpoilerPreference, choices=list(SpoilerPreference))
    account_commands.add_parser("list", help="List account profiles.")
    show = account_commands.add_parser("show", help="Show an account and its owned items.")
    show.add_argument("account_id", type=UUID)
    export = account_commands.add_parser("export", help="Export a versioned account backup.")
    export.add_argument("account_id", type=UUID)
    export.add_argument("--output", type=Path, help="New file to write. Defaults to stdout.")
    restore = account_commands.add_parser("restore", help="Restore a versioned account backup.")
    restore.add_argument("file", type=Path)

    servant = groups.add_parser("servant", help="Manage owned Servants.")
    servant_commands = servant.add_subparsers(dest="action", required=True)
    add = servant_commands.add_parser("add", help="Add a distinct owned copy.")
    add.add_argument("account_id", type=UUID)
    add.add_argument("--catalog-id", required=True)
    add.add_argument("--snapshot", required=True)
    add.add_argument("--level", type=int)
    add.add_argument("--unknown-append", action="append", default=[], metavar="SKILL_ID")
    level = servant_commands.add_parser("set-level", help="Update just one owned copy's level.")
    level.add_argument("account_id", type=UUID)
    level.add_argument("servant_id", type=UUID)
    level.add_argument("--level", required=True, type=int)
    commands.register(groups, account_commands, servant_commands, catalog_commands)
    return parser


def _doctor(database: Database) -> None:
    version = database.installed_version()
    if version is None:
        parent = next((path for path in database.path.parents if path.exists()), None)
        if parent is None or not parent.is_dir():
            raise ApplicationError("The configured database has no accessible parent directory.")
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("SELECT json_valid('{}')").fetchone()
    print(f"Python {sys.version.split()[0]} | SQLite {sqlite3.sqlite_version}")
    print(f"Database {database.path}")
    if version == SCHEMA_VERSION:
        print(f"Schema {version} ready.")
    else:
        print(f"Schema {version or 0}. Run 'chaldea db init' to apply migrations.")


def _dispatch(args: argparse.Namespace, runtime: Runtime) -> None:
    accounts = runtime.accounts
    match args.group, getattr(args, "action", None):
        case "doctor", _:
            _doctor(runtime.database)
        case "serve", _:
            from uvicorn import run

            from chaldea_ai.interfaces.web import create_web_app

            frontend = None if args.api_only else args.frontend.resolve()
            if frontend is not None and not (frontend / "index.html").is_file():
                raise ApplicationError("Build the frontend first or use --api-only.")
            run(
                create_web_app(runtime, frontend=frontend),
                host=args.host,
                port=args.port,
                proxy_headers=False,
                access_log=False,
                server_header=False,
            )
        case "db", "init":
            print(f"Database ready at schema {runtime.database.initialize()}.")
        case "catalog", "seed-demo":
            release = accounts.load_catalog(runtime.demo_catalog, args.region)
            print(f"Installed synthetic catalog {args.region}/{release.snapshot.snapshot_id}.")
        case "account", "create":
            emit(
                accounts.create(
                    args.name,
                    args.region,
                    spoilers=args.spoilers or SpoilerPreference.HIDE,
                )
            )
        case "account", "list":
            emit(accounts.list_profiles())
        case "account", "show":
            emit(accounts.get(args.account_id))
        case "account", "export":
            write_output(encode_backup(accounts.export(args.account_id)), args.output)
        case "account", "restore":
            emit(accounts.restore(decode_backup(args.file.read_bytes())))
        case "servant", "add":
            emit(
                accounts.add_servant(
                    args.account_id,
                    args.catalog_id,
                    args.snapshot,
                    level=args.level,
                    unknown_append_ids=tuple(args.unknown_append),
                )
            )
        case "servant", "set-level":
            emit(accounts.set_servant_level(args.account_id, args.servant_id, args.level))
        case _:
            commands.dispatch(args, runtime)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.verbose:
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    operation = ".".join(part for part in (args.group, getattr(args, "action", None)) if part)
    try:
        _dispatch(args, create_runtime(args.db))
    except (ApplicationError, DomainError, OSError, sqlite3.Error) as exc:
        _log.info("operation=%s status=failed", operation)
        print(f"chaldea: {exc}", file=sys.stderr)
        return 1
    _log.info("operation=%s status=ok", operation)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
