"""Stage manually transcribed HP and ATK readings for review in the local console."""

import argparse
from pathlib import Path
from uuid import UUID

from chaldea_ai.bootstrap import create_runtime


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("readings", type=Path, help="Private JSON array of reviewed crop readings.")
    parser.add_argument("--account", required=True, type=UUID)
    parser.add_argument("--job", required=True, type=UUID)
    args = parser.parse_args()
    limit = 512 * 1024
    with args.readings.open("rb") as handle:
        payload = handle.read(limit + 1)
    if len(payload) > limit:
        parser.error("Use a stat review file under 512 KiB.")
    count = create_runtime().vision.stage_stat_review(args.account, args.job, payload)
    print(f"Staged {count} reviewed readings. Open the HP and ATK review to import changes.")


if __name__ == "__main__":
    main()
