"""Stage transcribed Craft Essence readings for a signed preview in the local console."""

import argparse
from pathlib import Path
from uuid import UUID

from chaldea_ai.bootstrap import create_runtime


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("readings", type=Path)
    parser.add_argument("--account", required=True, type=UUID)
    parser.add_argument("--job", required=True, type=UUID)
    args = parser.parse_args()
    with args.readings.open("rb") as handle:
        payload = handle.read(512 * 1024 + 1)
    if len(payload) > 512 * 1024:
        parser.error("Use a private review file under 512 KiB.")
    count = create_runtime().vision.stage_essence_review(args.account, args.job, payload)
    print(f"Staged {count} crop readings. Open Craft Essence recovery to preview the updates.")


if __name__ == "__main__":
    main()
