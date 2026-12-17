"""Attach a privately reviewed Craft Essence timeline to a completed scan."""

import argparse
from pathlib import Path
from uuid import UUID

from chaldea_ai.bootstrap import create_runtime


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("timeline", type=Path)
    parser.add_argument("--crops", type=Path, required=True)
    parser.add_argument("--account", required=True, type=UUID)
    parser.add_argument("--job", required=True, type=UUID)
    args = parser.parse_args()
    with args.timeline.open("rb") as handle:
        payload = handle.read(512 * 1024 + 1)
    if len(payload) > 512 * 1024:
        parser.error("Use a private timeline file under 512 KiB.")
    staged = create_runtime().vision.stage_essence_timeline(
        args.account, args.job, payload, args.crops
    )
    print(
        f"Staged {staged} reviewed positions. Open Craft Essence recovery for the signed preview."
    )


if __name__ == "__main__":
    main()
