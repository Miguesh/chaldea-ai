"""Bounded offline decoding of recordings beneath the configured private root."""

import json
import os
import re
import stat
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import file_digest, sha256
from pathlib import Path
from threading import Event

from chaldea_ai.application.contracts import ApplicationError
from chaldea_ai.infrastructure.video import _executable, _run

_MOV = {".mov", ".mp4"}
MAX_BYTES = 2 * 1024**3
MAX_SECONDS = 240
MAX_RECORDINGS = 40
FRAME_MS = 400


class Cancelled(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Recording:
    id: str
    name: str
    bytes: int
    hint: str


@dataclass(frozen=True, slots=True)
class Media:
    digest: str
    duration_ms: int
    width: int
    height: int
    rotation: int
    codec: str
    average_rate: str


def file_hint(filename: str) -> str:
    name = re.sub(r"[^a-z0-9]+", " ", Path(filename).stem.casefold())
    if "calibra" in name or name.startswith("00 "):
        return "calibration"
    if "class score" in name:
        return "class_score"
    if "mystic" in name or "outfit" in name:
        return "mystic_code"
    if "essence" in name:
        return "craft_essence"
    for token, category in (
        ("append", "servant_np_append"),
        ("skill", "servant_skills"),
        ("level", "servant_level"),
        ("hp", "servant_hp"),
        ("atk", "servant_atk"),
    ):
        if re.search(rf"\b{token}s?\b", name):
            return category
    return "unknown"


def _linked(path: Path) -> bool:
    info = path.lstat()
    return path.is_symlink() or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


class RecordingFolder:
    def __init__(self, root: Path) -> None:
        self.root = root.absolute()

    def scan(self) -> dict[str, tuple[Recording, Path]]:
        self.root.mkdir(parents=True, exist_ok=True)
        if _linked(self.root):
            raise ApplicationError("The private recording folder must be a real directory.")
        found: dict[str, tuple[Recording, Path]] = {}
        for parent, directories, files in os.walk(self.root, followlinks=False):
            directories[:] = sorted(
                name for name in directories if not _linked(Path(parent) / name)
            )
            for name in sorted(files):
                file = Path(parent) / name
                if file.suffix.casefold() not in _MOV or _linked(file) or not file.is_file():
                    continue
                if len(found) >= MAX_RECORDINGS:
                    raise ApplicationError(
                        f"Keep at most {MAX_RECORDINGS} MOV or MP4 recordings in the scan folder."
                    )
                relative = file.relative_to(self.root).as_posix()
                ident = sha256(relative.encode()).hexdigest()[:24]
                found[ident] = (
                    Recording(ident, relative, file.stat().st_size, file_hint(relative)),
                    file,
                )
        return found

    def verify(self, file: Path) -> None:
        if not file.resolve().is_relative_to(self.root.resolve()) or not file.is_file():
            raise ApplicationError(
                "A selected recording is outside the private folder or was moved."
            )
        if any(_linked(item) for item in (file, *file.parents) if item.is_relative_to(self.root)):
            raise ApplicationError("Recording paths must be free of links and junctions.")


def inspect(file: Path, cancelled: Event) -> Media:
    info = file.stat()
    if not 1 <= info.st_size <= MAX_BYTES:
        raise ApplicationError("The recording exceeds the 2 GiB input limit or is empty.")
    request = _run(
        [
            _executable("ffprobe"),
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-f",
            "mov",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height,avg_frame_rate,codec_name:stream_side_data=rotation:format=duration",
            "-of",
            "json",
            str(file),
        ],
        12,
    )
    try:
        payload = json.loads(request)
        stream = payload["streams"][0]
        width, height = int(stream["width"]), int(stream["height"])
        duration = round(float(payload["format"]["duration"]) * 1000)
        rotation = int(
            next(
                (
                    item["rotation"]
                    for item in stream.get("side_data_list", ())
                    if "rotation" in item
                ),
                0,
            )
        )
        if not (
            0 < duration <= MAX_SECONDS * 1000
            and 0 < width * height <= 10_000_000
            and rotation % 90 == 0
        ):
            raise ValueError
    except (IndexError, KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ApplicationError(
            "Invalid MOV or MP4, unsupported orientation, or duration exceeds four minutes."
        ) from exc
    if cancelled.is_set():
        raise Cancelled
    with file.open("rb") as stream_file:
        digest = file_digest(stream_file, "sha256").hexdigest()
    after = file.stat()
    if (info.st_mtime_ns, info.st_size) != (after.st_mtime_ns, after.st_size):
        raise ApplicationError("The recording changed during analysis.")
    return Media(
        digest,
        duration,
        width,
        height,
        rotation,
        str(stream["codec_name"]),
        str(stream.get("avg_frame_rate", "")),
    )


def decode(
    file: Path,
    folder: Path,
    cancelled: Event,
    progress: Callable[[int], None],
    *,
    frame_ms: int = FRAME_MS,
) -> list[Path]:
    if not 200 <= frame_ms <= 2000:
        raise ApplicationError("The requested sample interval is outside 200 to 2,000 ms.")
    fps = f"1000/{frame_ms}"
    command = [
        _executable("ffmpeg"),
        "-v",
        "error",
        "-nostdin",
        "-protocol_whitelist",
        "file,pipe",
        "-threads",
        "2",
        "-f",
        "mov",
        "-i",
        str(file),
        "-map",
        "0:v:0",
        "-an",
        "-sn",
        "-dn",
        "-filter_threads",
        "1",
        "-vf",
        f"fps={fps}:start_time=0,scale=1600:1600:force_original_aspect_ratio=decrease:force_divisible_by=2",
        "-frames:v",
        str(MAX_SECONDS * 1000 // frame_ms),
        "-q:v",
        "3",
        "-threads",
        "1",
        "-start_number",
        "0",
        str(folder / "%04d.jpg"),
    ]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with subprocess.Popen(
        command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags
    ) as process:
        deadline = time.monotonic() + 150
        try:
            while process.poll() is None:
                if cancelled.wait(0.25):
                    raise Cancelled
                images = list(folder.glob("*.jpg"))
                if (
                    time.monotonic() >= deadline
                    or sum(path.stat().st_size for path in images)
                    > 180 * 1024**2 * max(FRAME_MS, frame_ms) // frame_ms
                ):
                    raise ApplicationError(
                        "Recording decoding reached a time or temporary storage limit."
                    )
                progress(len(images))
        finally:
            if process.poll() is None:
                process.kill()
        if process.returncode:
            raise ApplicationError("FFmpeg could not decode the local recording.")
    return sorted(folder.glob("*.jpg"))
