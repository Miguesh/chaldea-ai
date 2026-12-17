"""Stage visually reviewed Servant copies without modifying the roster."""

import argparse
from pathlib import Path
from uuid import UUID

from chaldea_ai.bootstrap import create_runtime


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("copies", type=Path, help="Private JSON array of reviewed copies.")
    parser.add_argument("--account", required=True, type=UUID)
    parser.add_argument("--job", required=True, type=UUID)
    args = parser.parse_args()
    limit = 512 * 1024
    with args.copies.open("rb") as handle:
        payload = handle.read(limit + 1)
    if len(payload) > limit:
        parser.error("Use a copy review file under 512 KiB.")
    count = create_runtime().vision.stage_copy_review(args.account, args.job, payload)
    print(f"Staged {count} copies. Open Review missing Servants to preview the import.")


if __name__ == "__main__":
    main()
