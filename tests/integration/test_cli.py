import json
import subprocess
import sys
from importlib.metadata import entry_points
from pathlib import Path

from chaldea_ai.infrastructure.database import SCHEMA_VERSION
from chaldea_ai.interfaces.cli import main


def test_console_entry_point_is_registered() -> None:
    (launcher,) = entry_points(group="console_scripts", name="chaldea")
    assert launcher.load() is main


def test_cli_slice_survives_restarts_and_restores(tmp_path: Path) -> None:
    db = tmp_path / "demo database.sqlite3"
    restored = tmp_path / "restored.sqlite3"
    backup = tmp_path / "demo.json"

    def cli(*args: str, path: Path = db, ok: bool = True) -> str:
        result = subprocess.run(
            [sys.executable, "-m", "chaldea_ai", "--db", str(path), *args],
            text=True,
            capture_output=True,
            check=False,
            timeout=15,
        )
        if ok:
            assert result.returncode == 0, result.stderr
            return result.stdout
        assert result.returncode == 1
        return result.stderr

    assert "usage: chaldea" in cli("--help")
    assert "Schema 0" in cli("doctor")
    assert not db.exists()
    assert "db init" in cli("account", "list", ok=False)
    cli("db", "init")
    assert f"Schema {SCHEMA_VERSION} ready" in cli("doctor")
    assert "synthetic" in cli("catalog", "seed-demo", "--region", "NA")
    name = "Synthetic Master マスター"
    profile = json.loads(cli("account", "create", "--name", name, "--region", "NA"))
    assert profile["display_name"] == name
    account_id = profile["id"]
    assert json.loads(cli("account", "list")) == [profile]
    args = (
        "servant",
        "add",
        account_id,
        "--catalog-id",
        "demo-servant-001",
        "--snapshot",
        "synthetic-v1",
    )
    first = json.loads(cli(*args, "--level", "20", "--unknown-append", "append-demo"))
    second = json.loads(cli(*args))
    assert first["id"] != second["id"]
    assert first["append_skills"][0]["progress"]["status"] == "unknown"
    cli("servant", "set-level", account_id, first["id"], "--level", "30")
    view = json.loads(cli("account", "show", account_id))
    assert view["servants"][0]["level"]["value"] == 30
    assert view["servants"][1] == second
    cli("account", "export", account_id, "--output", str(backup))
    exported = backup.read_bytes()
    assert "exists" in cli("account", "export", account_id, "--output", str(backup), ok=False)
    assert backup.read_bytes() == exported
    assert json.loads(exported)["schema_version"] == 1
    cli("db", "init", path=restored)
    cli("account", "restore", str(backup), path=restored)
    assert json.loads(cli("account", "show", account_id, path=restored)) == view
