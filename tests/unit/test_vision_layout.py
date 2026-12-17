import shutil
import subprocess
from pathlib import Path
from threading import Event

import numpy as np
import pytest
from PIL import Image, ImageDraw

from chaldea_ai.domain.vision import Screen, Token
from chaldea_ai.infrastructure.vision_catalog import PortraitIndex, descriptor
from chaldea_ai.infrastructure.vision_layout import canonical, grid_cells, parse_tokens
from chaldea_ai.infrastructure.vision_numbers import _glyph, read_outlined
from chaldea_ai.infrastructure.vision_video import RecordingFolder, decode, inspect


def test_ocr_slots_preserve_displayed_hyphens_and_invalid_values() -> None:
    expected = tuple(Token(f"append_{n}", "-") for n in range(1, 6))
    assert parse_tokens("appends", "-/-/-/-/-") == expected
    assert parse_tokens("skills", "10/-/4") == (
        Token("skill_1", "10", 10),
        Token("skill_2", "-"),
        Token("skill_3", "4", 4),
    )
    assert parse_tokens("appends", "1/2/3") == (Token("appends", "1/2/3"),)
    assert parse_tokens("np", "6/5") == (Token("np_level", "6/5"),)
    assert parse_tokens("hp", "13,208") == (Token("hp", "13,208", 13208),)
    assert all(token.value is None for token in parse_tokens("levels", "90/80"))


def test_outlined_append_reader_keeps_all_five_visible_dash_positions() -> None:
    image = Image.new("L", (184, 34), 155)
    for index in range(9):
        center = 174 - 16 * index
        glyph = _glyph("/" if index % 2 else "-", "arialbd.ttf", 20)
        ImageDraw.Draw(image).rectangle((center - 7, 6, center + 7, 24), fill=30)
        image.paste(235, (center - 6, 7), glyph)
    readings = read_outlined("appends", image)
    assert [(item.field, item.raw, item.value) for item in readings] == [
        (f"append_{index}", "-", None) for index in range(1, 6)
    ]
    assert not any(
        token.value is not None
        for token in read_outlined("appends", Image.new("L", image.size, 120))
    )


def test_full_catalog_rank_distinguishes_identities_and_normalizes_display() -> None:
    red = Image.new("RGB", (120, 120), (158, 30, 20))
    blue = Image.new("RGB", (120, 120), (20, 30, 158))
    ImageDraw.Draw(red).line((26, 30, 100, 80), fill="white", width=6)
    ImageDraw.Draw(blue).line((26, 80, 100, 30), fill="white", width=6)
    index = PortraitIndex(
        ("20", "21", "20"), np.stack([descriptor(red), descriptor(blue), descriptor(red)])
    )
    (ranks,) = index.rank(
        [red.resize((82, 82))], {"20": "Same costume identity", "21": "Different identity"}
    )
    assert [item.catalog_id for item in ranks] == ["20", "21"]
    assert ranks[0].score > 0.98
    pad = Image.new("RGB", (1200, 834), "black")
    pane = Image.new("RGB", (1200, 675), "white")
    pad.paste(pane, (0, 79))
    image = canonical(pad)
    assert image.size == (960, 668)
    assert image.getpixel((105, 180)) == (255, 255, 255)


def test_detect_anchored_cells_in_multiple_rows_without_partial_bottom() -> None:
    frame = Image.new("RGB", (960, 668), "black")
    for column in range(8):
        left = 62 + column * 105
        for top in (227, 339, 451, 563):
            draw = ImageDraw.Draw(frame)
            for stripe in range(0, 92, 4):
                draw.rectangle(
                    (left + stripe, top, left + stripe + 1, min(597, top + 101)), fill="white"
                )
    cells = grid_cells(frame, Screen.LEVEL)
    assert len(cells) == 24
    assert len({cell.column for cell in cells}) == 8
    assert all(cell.card[3] <= 600 for cell in cells)
    assert grid_cells(frame, Screen.UNKNOWN) == []


def test_media_discovery_and_real_ffmpeg_sample(tmp_path: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and ffprobe are optional tools for the scanner.")
    root = tmp_path / "private"
    parts = root / "Second Part"
    parts.mkdir(parents=True)
    path = parts / "Without category.MOV"
    encoded = tmp_path / "test.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=blue:size=180x320:rate=10",
            "-t",
            "1.6",
            "-threads",
            "1",
            "-c:v",
            "mpeg4",
            str(encoded),
        ],
        check=True,
        timeout=20,
    )
    options = subprocess.run(
        [ffmpeg, "-hide_banner", "-h", "full"],
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    ).stdout
    input_rotation = ["-display_rotation", "90"] if "-display_rotation" in options else []
    output_rotation = [] if input_rotation else ["-metadata:s:v:0", "rotate=90"]
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            *input_rotation,
            "-i",
            str(encoded),
            "-c",
            "copy",
            *output_rotation,
            str(path),
        ],
        check=True,
        timeout=20,
    )
    (root / "not a video.txt").touch()
    scanner = RecordingFolder(root)
    info, source = next(iter(scanner.scan().values()))
    assert info.hint == "unknown" and info.name == "Second Part/Without category.MOV"
    scanner.verify(source)
    private = inspect(source, Event())
    assert private.rotation == 90 and private.duration_ms == 1600
    assert inspect(source, Event()).digest == private.digest
    outputs = tmp_path / "frames"
    outputs.mkdir()
    images = decode(source, outputs, Event(), lambda _: None)
    assert len(images) == 4
    with Image.open(images[0]) as first:
        assert first.width > first.height
    dense_outputs = tmp_path / "dense-frames"
    dense_outputs.mkdir()
    assert len(decode(source, dense_outputs, Event(), lambda _: None, frame_ms=200)) == 8
