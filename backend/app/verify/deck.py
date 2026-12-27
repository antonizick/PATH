"""A narrated deck built with Piper and played offline in Chromium.

Shared by verify check 11 and ``tests/test_deck_browser.py`` (Phase 08), so the
installer's end-to-end check and the test suite prove the same pipeline:
narrate with the real Piper voice, render, open the page with name resolution
switched off and count failed requests.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

SPEC = {
    "version": 1,
    "title": "Firewall Rule Order",
    "subtitle": "Module 1 · Lesson 1",
    "author": "PATH",
    "date": "22 December 2026",
    "animation_speed": "default",
    "slides": [
        {
            "type": "title",
            "heading": "Firewall Rule Order",
            "subtitle": "How a packet finds its verdict",
            "lede": "Every packet is tested against an ordered list of rules.",
            "tags": ["Networking"],
            "audio": "audio/slide.02.mp3",
            "narration": "In this lesson we work out what happens to a packet. "
            "The rules are checked in order, from the top of the table.",
        },
        {
            "type": "content-list",
            "heading": "First match wins",
            "subtitle": "The evaluation loop",
            "items": [
                "Rules are read top down",
                "The first match decides",
                "Later rules never run",
            ],
            "audio": "audio/slide.03.mp3",
            "narration": "A firewall does not weigh your rules against each other. "
            "The first rule that fits decides the packet, and nothing after it is consulted.",
        },
    ],
}
PLAY_SECONDS = 3
SILENCE_DB = -45.0  # mean volume below this is (nearly) silent


class NoChromium(AssertionError):
    """The venv's Playwright has no Chromium to launch."""


def _env() -> None:
    # The venv's own Chromium, not a machine-wide cache (deps.sh installs it this way).
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "0")


def play(index: Path, seconds: float = PLAY_SECONDS) -> dict:
    """Open a deck from disk with the network switched off; report what the page did.

    A Chromium that cannot start raises NoChromium (an AssertionError: a failure,
    never a skip).
    """
    _env()
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(
                args=[
                    "--autoplay-policy=no-user-gesture-required",
                    "--host-resolver-rules=MAP * ~NOTFOUND",  # no name resolves: fully offline
                ]
            )
        except Exception as exc:  # noqa: BLE001 - whatever playwright raises, it is a failure
            raise NoChromium(
                "Chromium is not installed for the venv's Playwright, so the deck cannot be "
                "played. Run: PLAYWRIGHT_BROWSERS_PATH=0 backend/.venv/bin/playwright install "
                f"chromium ({str(exc).splitlines()[0][:100]})"
            ) from None
        try:
            page = browser.new_page()
            failed: list[str] = []
            requested: list[str] = []
            page.on("request", lambda r: requested.append(r.url))
            page.on("requestfailed", lambda r: failed.append(r.url))
            page.on("pageerror", lambda e: failed.append(f"page error: {e}"))
            page.goto(index.as_uri())
            page.wait_for_timeout(int(seconds * 1000))
            audio = page.evaluate(
                """() => { const a = document.querySelector('audio');
                    return a ? {paused: a.paused, time: a.currentTime, duration: a.duration || 0} : null; }"""
            )
            slides = len(page.query_selector_all("section.slide"))
        finally:
            browser.close()
    return {"slides": slides, "audio": audio, "failed": failed, "requested": requested}


def mean_volume_db(audio: Path) -> float:
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(audio), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    ).stderr  # fmt: skip
    m = re.search(r"mean_volume: (-?[\d.]+) dB", out)
    if not m:
        raise ValueError(f"ffmpeg reported no volume for {audio.name}: {out[-200:]}")
    return float(m.group(1))


def build_deck(dest: Path, voice: str | None = None) -> dict:
    """The deck pipeline from `deck_build.build_slides` after the model: narrate, then render."""
    from .. import deck_build, tts
    from ..deck_template import render_deck

    (dest / "audio").mkdir(parents=True)
    segments = [{"id": "slide.01", "text": deck_build._intro_narration(SPEC)}]
    for i, slide in enumerate(SPEC["slides"], start=2):
        segments.append({"id": f"slide.{i:02d}", "text": slide["narration"]})
    manifest = tts.synthesize(
        segments, dest / "audio", engine="piper", voice=f"piper:{voice}" if voice else None
    )
    (dest / "index.html").write_text(render_deck(SPEC), encoding="utf-8")
    return manifest
