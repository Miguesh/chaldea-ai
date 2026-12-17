"""Analyze the private recordings without opening or modifying an account."""

import argparse
import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from threading import Event
from time import perf_counter

from pydantic import TypeAdapter

from chaldea_ai.application.contracts import ApplicationError
from chaldea_ai.bootstrap import create_runtime
from chaldea_ai.domain.catalog import Region
from chaldea_ai.domain.vision import proposals
from chaldea_ai.infrastructure.vision_analysis import ANALYSIS_VERSION, Analysis, analyze
from chaldea_ai.infrastructure.vision_video import inspect


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--refresh-id", action="append", default=[], help="Rescan this opaque recording ID."
    )
    args = parser.parse_args()
    runtime = create_runtime()
    vision = runtime.vision
    catalog = vision.catalog.build(Region.NA)
    adapter = TypeAdapter(Analysis)
    cancel = Event()
    metrics = []
    analyses: dict[str, Analysis] = {}
    started = perf_counter()
    for recording, path in vision.recordings.scan().values():
        before = perf_counter()
        try:
            vision.recordings.verify(path)
            media = inspect(path, cancel)
            reference_only = recording.hint == "calibration"
            ident = f"{ANALYSIS_VERSION}-{catalog.snapshot.upstream_version}-{media.digest}"
            folder = vision.work / "captures" / f"{ident}-{int(reference_only)}"
            report = folder / "analysis.json"
            cached = report.is_file() and recording.id not in args.refresh_id
            if cached:
                result = adapter.validate_json(report.read_bytes())
            else:
                result = analyze(
                    path,
                    media,
                    catalog,
                    folder,
                    cancel,
                    lambda *_: None,
                    reference_only=reference_only,
                )
                pending = report.with_suffix(".tmp")
                pending.write_bytes(adapter.dump_json(result))
                pending.replace(report)
            if reference_only or media.digest not in analyses:
                analyses[media.digest] = result
            row = {
                "hint": recording.hint,
                "cached": cached,
                "media": asdict(result.media),
                "screens": result.screens,
                "samples": result.sampled,
                "cells": result.cells,
                "matches": result.matched,
                "supplemental_crops": len(result.reviews),
                "observations": len(result.sightings),
            }
        except (ApplicationError, OSError) as exc:
            row = {"hint": recording.hint, "error": str(exc)}
        row["seconds"] = round(perf_counter() - before, 2)
        metrics.append(row)
        print({key: value for key, value in row.items() if key != "media"}, flush=True)
    rows = [item for result in analyses.values() for item in result.sightings]
    roster = proposals(rows)
    counts = Counter()
    for row in roster:
        counts[f"{row.kind}_{'identity' if row.catalog_id else 'uncertain'}"] += 1
        counts[f"{row.kind}_duplicate"] += row.duplicate
        counts["cross_recording"] += len({item.recording for item in row.observations}) > 1
        counts["numeric_conflicts"] += bool(row.conflicts)
    field_tokens: Counter[str] = Counter()
    for item in rows:
        for token in item.fields:
            state = (
                "value"
                if token.value is not None
                else "hyphen"
                if token.raw == "-"
                else "unresolved"
            )
            field_tokens[f"{token.field}:{state}"] += 1
    outputs = {
        "engine": ANALYSIS_VERSION,
        "revision": catalog.snapshot.upstream_version,
        "elapsed_seconds": round(perf_counter() - started, 2),
        "proposals": dict(counts),
        "distinct_recordings": len(analyses),
        "visible_field_tokens": dict(field_tokens),
        "recordings": metrics,
    }
    work = Path(vision.work)
    work.mkdir(parents=True, exist_ok=True)
    (work / f"audit-{ANALYSIS_VERSION}.json").write_text(
        json.dumps(outputs, indent=2), encoding="utf-8"
    )
    print(
        {key: outputs[key] for key in ("engine", "revision", "elapsed_seconds", "proposals")},
        flush=True,
    )


if __name__ == "__main__":
    main()
