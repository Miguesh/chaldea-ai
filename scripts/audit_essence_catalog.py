"""Audit each installed Craft Essence dossier and both local artwork purposes."""

import argparse
import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from PIL import Image

from chaldea_ai.application.contracts import NotFound
from chaldea_ai.bootstrap import create_runtime
from chaldea_ai.infrastructure.atlas_local_art import AtlasLocalArt


def audit(db: Path | None) -> dict[str, object]:
    runtime = create_runtime(db)
    release, records = runtime.essences.read()
    art = AtlasLocalArt(runtime.atlas_exports.root)
    counts: Counter[str] = Counter()
    categories: Counter[str] = Counter()
    rows = []
    for ident in sorted(records):
        _, record = runtime.essences.record(ident, release.revision)
        categories[record.card.category] += 1
        assert record.card.name.strip() and record.card.id == ident
        dimensions: dict[str, tuple[int, int] | None] = {}
        for purpose in ("thumbnail", "full"):
            try:
                path = art.essence(release.revision, ident, purpose)
                with Image.open(path) as image:
                    dimensions[purpose] = image.size
                counts[purpose] += 1
            except (NotFound, OSError):
                dimensions[purpose] = None
        counts["effects"] += bool(record.effects)
        counts["lore"] += bool(record.lore)
        rows.append(asdict(record.card) | dimensions)
    return {
        "release": release.revision,
        "total": len(records),
        "categories": categories,
        "coverage": counts,
        "records": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.db)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "records"}, indent=2))


if __name__ == "__main__":
    main()
