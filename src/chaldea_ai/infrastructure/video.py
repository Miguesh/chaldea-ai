import csv
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory

from chaldea_ai.application.contracts import ApplicationError
from chaldea_ai.domain.scanner import LevelObservation, ScanEvaluation, evaluate_levels


@dataclass(frozen=True, slots=True)
class Crop:
    x: float
    y: float
    width: float
    height: float

    def __post_init__(self) -> None:
        if not (
            0 <= self.x < 1
            and 0 <= self.y < 1
            and 0 < self.width <= 1 - self.x + 1e-9
            and 0 < self.height <= 1 - self.y + 1e-9
        ):
            raise ApplicationError("Crop x,y,width,height must fit inside a normalized frame.")

    @classmethod
    def parse(cls, text: str) -> "Crop":
        try:
            x, y, width, height = map(float, text.split(","))
        except ValueError as exc:
            raise ApplicationError("Use a crop in x,y,width,height format.") from exc
        return cls(x, y, width, height)

    def filter(self) -> str:
        return f"crop=iw*{self.width:.9f}:ih*{self.height:.9f}:iw*{self.x:.9f}:ih*{self.y:.9f}"


def _run(command: list[str], timeout: int) -> str:
    try:
        completed = subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        name = Path(command[0]).stem
        raise ApplicationError(f"{name} could not process the local scan.") from exc
    return completed.stdout


def _executable(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise ApplicationError(f"Install {name} on PATH for video scanning.")
    return path


def parse_tesseract(tsv: str) -> tuple[int, float] | None:
    words = [
        row
        for row in csv.DictReader(tsv.splitlines(), delimiter="\t")
        if (row.get("text") or "").strip()
    ]
    if len(words) != 1:
        return None
    match = re.fullmatch(r"[0-9]{1,3}", words[0]["text"].strip())
    if match is None:
        return None
    try:
        confidence = float(words[0]["conf"]) / 100
    except (KeyError, ValueError):
        return None
    value = int(match[0])
    return (value, confidence) if value >= 1 and 0 <= confidence <= 1 else None


def _recognizer() -> Callable[[Path], tuple[int, float] | None]:
    tesseract = _executable("tesseract")

    def recognize(image: Path) -> tuple[int, float] | None:
        return parse_tesseract(
            _run(
                [
                    tesseract,
                    str(image),
                    "stdout",
                    "--psm",
                    "7",
                    "-c",
                    "tessedit_char_whitelist=0123456789",
                    "-c",
                    "tessedit_create_tsv=1",
                ],
                timeout=15,
            )
        )

    return recognize


def sample_video(
    video: Path,
    crop: Crop,
    *,
    interval_ms: int = 500,
    max_frames: int = 12,
    recognize: Callable[[Path], tuple[int, float] | None] | None = None,
) -> tuple[LevelObservation, ...]:
    if video.suffix.casefold() not in {".mp4", ".mov"} or not video.is_file():
        raise ApplicationError("Select an existing local MOV or MP4 recording.")
    if not 200 <= interval_ms <= 5000 or not 1 <= max_frames <= 60:
        raise ApplicationError("Choose a 200-5000 ms interval and 1-60 frames.")
    ffmpeg = _executable("ffmpeg")
    recognize_frame = recognize if recognize is not None else _recognizer()
    filter_chain = (
        f"{crop.filter()},fps=1000/{interval_ms}:start_time=0:round=up,"
        "scale=640:160:force_original_aspect_ratio=decrease,format=gray"
    )
    with TemporaryDirectory(prefix="chaldea-scan-") as directory:
        folder = Path(directory)
        _run(
            [
                ffmpeg,
                "-v",
                "error",
                "-nostdin",
                "-protocol_whitelist",
                "file,pipe",
                "-i",
                str(video.resolve()),
                "-map",
                "0:v:0",
                "-an",
                "-sn",
                "-dn",
                "-filter_threads",
                "1",
                "-vf",
                filter_chain,
                "-frames:v",
                str(max_frames),
                "-threads",
                "1",
                str(folder / "%04d.png"),
            ],
            timeout=90,
        )
        observations = []
        for index, image in enumerate(sorted(folder.glob("*.png"))):
            match = recognize_frame(image)
            offset = index * interval_ms
            observations.append(
                LevelObservation(offset, *match) if match else LevelObservation(offset)
            )
    if not observations:
        raise ApplicationError("No video frames were sampled. Try a shorter frame interval.")
    return tuple(observations)


def evaluate_manifest(manifest: Path) -> ScanEvaluation:
    with manifest.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not {"video", "level", "crop"}.issubset(reader.fieldnames or ()):
            raise ApplicationError("Evaluation CSV needs video, level and crop columns.")
        rows = list(islice(reader, 101))
    if len(rows) > 100:
        raise ApplicationError("Evaluate at most 100 clips per manifest.")
    clips = []
    for index, row in enumerate(rows, start=2):
        try:
            video = manifest.parent / row["video"]
            level = int(row["level"])
            crop = Crop.parse(row["crop"])
            if level < 1:
                raise ValueError("Level must be positive.")
        except (ValueError, TypeError) as exc:
            raise ApplicationError(
                f"Invalid evaluation label or clip on CSV line {index}."
            ) from exc
        clips.append((level, sample_video(video, crop)))
    return evaluate_levels(tuple(clips))
