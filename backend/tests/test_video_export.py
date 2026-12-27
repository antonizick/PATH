"""Video export's per-lesson encode against the installed ffmpeg (hotfix 2026-12-24).

ffmpeg 9 removed `-vsync`, so every export failed with "exit status 8" while
nothing ran the real command. These run it; no browser, no database.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import video_export as ve

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def test_the_encode_holds_each_frame_for_its_narration(tmp_path: Path) -> None:
    durations = [1.0, 2.0]
    frames, audio = [], []
    for i, (colour, d) in enumerate(zip(["red", "blue"], durations)):
        png, mp3 = tmp_path / f"f{i}.png", tmp_path / f"a{i}.mp3"
        _ffmpeg("-f", "lavfi", "-i", f"color=c={colour}:s=320x240", "-frames:v", "1", str(png))
        _ffmpeg("-f", "lavfi", "-i", f"sine=d={d}", str(mp3))
        frames.append(png)
        audio.append(mp3)
    frames_list, audio_list = tmp_path / "frames.txt", tmp_path / "audio.txt"
    lines = [f"file '{f.name}'\nduration {d}\n" for f, d in zip(frames, durations)]
    frames_list.write_text("".join(lines) + f"file '{frames[-1].name}'\n")
    audio_list.write_text("".join(f"file '{a}'\n" for a in audio))
    out = tmp_path / "part.mp4"

    ve._encode_stills(frames_list, audio_list, out)

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(out)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert float(json.loads(probe.stdout)["format"]["duration"]) == pytest.approx(3.0, abs=0.25)


def test_the_vfr_flag_is_one_this_ffmpeg_accepts() -> None:
    flag = ve._vfr_flag()
    assert flag in {"-fps_mode", "-vsync"}
    _ffmpeg("-f", "lavfi", "-i", "color=d=0.2", flag, "vfr", "-f", "null", "-")


def test_a_failed_command_names_ffmpegs_own_reason() -> None:
    with pytest.raises(RuntimeError, match=r"ffmpeg failed \(exit \d+\): .*no-such-option"):
        ve._run(["ffmpeg", "-hide_banner", "-no-such-option", "x"])


def _fake_deck(root: Path, narrated: list[int], slides: int = 3) -> Path:
    """index.html with `slides` sections (the first is the intro) and narration
    for the slide numbers in `narrated` (2-based, as deck_build names them)."""
    deck_dir, audio = root / "deck", root / "deck" / "audio"
    audio.mkdir(parents=True)
    sections = "".join(
        f'<section class="slide" style="height:100vh">Slide {n}</section>'
        for n in range(1, slides + 1)
    )
    (deck_dir / "index.html").write_text(f"<!DOCTYPE html><html><body>{sections}</body></html>")
    segments = []
    for n in [1, *narrated]:
        sid = f"slide.{n:02d}"
        _ffmpeg(
            "-f", "lavfi", "-i", "sine=d=1.5", "-ar", "22050", "-ac", "1", str(audio / f"{sid}.mp3")
        )
        segments.append({"id": sid, "duration_s": ve._mp3_duration(audio / f"{sid}.mp3")})
    (audio / "audio_meta.json").write_text(json.dumps({"segments": segments}))
    return deck_dir


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def _duration(path: Path) -> float:
    return ve._mp3_duration(path)  # ffprobe's format duration; works for mp4 too


@pytest.mark.browser
def test_a_slide_without_narration_is_held_in_silence(tmp_path: Path, browser) -> None:
    """Lesson 11 of KAPE (2026-12-24): one slide's narration was empty, so tts
    skipped it and the export refused the whole course (13 slides, 12 segments)."""
    deck_dir = _fake_deck(tmp_path, narrated=[3], slides=4)  # slides 2 and 4 are silent
    out = tmp_path / "lesson.mp4"

    ve._render_one_lesson(browser, deck_dir, out)

    expected = 1.5 + 2 * ve._SILENT_HOLD_S
    assert _duration(out) == pytest.approx(expected, abs=0.4)


@pytest.mark.browser
def test_a_segment_with_no_slide_still_refuses(tmp_path: Path, browser) -> None:
    deck_dir = _fake_deck(tmp_path, narrated=[2, 3, 4], slides=3)  # slide.04 has no slide
    with pytest.raises(RuntimeError, match="rebuild the presentation"):
        ve._render_one_lesson(browser, deck_dir, tmp_path / "lesson.mp4")
