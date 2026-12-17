"""Create a blind local worksheet or score it after independent annotation."""

import argparse
import csv
import json
from pathlib import Path
from random import Random

from pydantic import TypeAdapter

from chaldea_ai.bootstrap import create_runtime
from chaldea_ai.domain.vision import Sighting
from chaldea_ai.infrastructure.vision_analysis import ANALYSIS_VERSION, Analysis

_COLUMNS = ("session", "recording", "timestamp_ms", "crop", "catalog_id", "field", "raw", "value")


def _crops(root: Path) -> dict[str, tuple[Sighting, Path]]:
    adapter = TypeAdapter(Analysis)
    result = {}
    for path in sorted(root.glob(f"{ANALYSIS_VERSION}-*/analysis.json")):
        source = adapter.validate_json(path.read_bytes())
        for row in source.sightings:
            result[row.crop] = row, path.with_name(f"{row.crop}.png")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "score"))
    parser.add_argument("--sample-per-recording", type=int, default=12, choices=range(1, 101))
    args = parser.parse_args()
    work = create_runtime().vision.work
    cases = work / f"annotation-{ANALYSIS_VERSION}.csv"
    rows = _crops(work / "captures")
    if args.action == "prepare":
        rng = Random(275)
        groups: dict[str, dict[int, list[tuple[Sighting, Path]]]] = {}
        for row, crop in rows.values():
            groups.setdefault(row.recording, {}).setdefault(row.frame_ms // 1500, []).append(
                (row, crop)
            )
        with cases.open("x", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(_COLUMNS)
            for frames in groups.values():
                windows = rng.sample(list(frames), min(args.sample_per_recording, len(frames)))
                for window in sorted(windows):
                    row, crop = rng.choice(frames[window])
                    writer.writerow(
                        ("", row.recording, row.frame_ms, crop.relative_to(work), "", "", "", "")
                    )
        print(f"Private annotation worksheet created. Review {len(groups)} recording groups.")
        return

    labeled, accepted = set(), set()
    top_one = top_four = correct_accepted = field_total = field_exact = raw_total = raw_exact = 0
    sessions = set()
    with cases.open(newline="", encoding="utf-8-sig") as handle:
        for label in csv.DictReader(handle):
            if not label["session"].strip():
                continue
            ident = Path(label["crop"]).stem
            if ident not in rows:
                raise ValueError("An annotated crop is outside the chosen engine's local cache.")
            row = rows[ident][0]
            sessions.add(label["session"].strip())
            expected = label["catalog_id"].strip()
            if ident not in labeled and expected:
                ranked = [candidate.catalog_id for candidate in row.candidates]
                labeled.add(ident)
                top_one += bool(ranked and ranked[0] == expected)
                top_four += expected in ranked
                if row.clear:
                    accepted.add(ident)
                    correct_accepted += row.identity == expected
            token = next(
                (item for item in row.fields if item.field == label["field"].strip()), None
            )
            if label["raw"].strip():
                raw_total += 1
                raw_exact += bool(token and token.raw == label["raw"].strip())
            if label["value"].strip():
                field_total += 1
                field_exact += bool(token and token.value == int(label["value"]))
    report = {
        "session_groups": len(sessions),
        "labeled_crops": len(labeled),
        "top_1_matches": top_one,
        "top_4_matches": top_four,
        "passed_portrait_gate": len(accepted),
        "correct_among_passed": correct_accepted,
        "raw_tokens": raw_total,
        "raw_matches": raw_exact,
        "numeric_fields": field_total,
        "numeric_exact_matches": field_exact,
    }
    (work / f"evaluation-{ANALYSIS_VERSION}.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(report)


if __name__ == "__main__":
    main()
