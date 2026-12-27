"""Regenerate backend/app/deck_icons.json: the Lucide icons decks may draw (ADR-0043, Phase 16f).

A curated subset (teaching subjects: science, tech, people, time, money, documents,
nature, arrows, shapes, checks and warnings) of one pinned `lucide-static` release.
The archive's SHA-256 is checked before anything is read from it, and every icon is
re-serialised from an allowlist of SVG shape elements and geometry attributes, so
the JSON can only ever hold plain line drawings (no script, style, href or event
attribute can survive, whatever the archive contains).

Run from backend/:
  .venv/bin/python scripts/build_deck_icons.py                # downloads the pinned archive
  .venv/bin/python scripts/build_deck_icons.py --tarball F    # uses a local copy of it
Writes app/deck_icons.json and app/deck_icons.LICENSE (Lucide's ISC + Feather MIT text).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import tarfile
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

VERSION = "1.96.0"
URL = f"https://registry.npmjs.org/lucide-static/-/lucide-static-{VERSION}.tgz"
SHA256 = "55faf332b704730797ac13af8158324f35ac6e700076f9850c537d342a21ee58"

APP = Path(__file__).resolve().parents[1] / "app"

# Grouped only for the reader; the JSON is sorted by name.
NAMES = """
atom beaker flask-conical microscope dna test-tube magnet zap flame droplet thermometer
telescope orbit rocket satellite globe earth leaf sprout tree-pine trees flower bug bird
fish paw-print mountain sun moon cloud cloud-rain snowflake wind waves recycle
cpu server database hard-drive monitor laptop smartphone wifi network router cable code
terminal binary bot brain-circuit circuit-board git-branch git-merge lock lock-open key
shield shield-check fingerprint eye eye-off scan-search search link
user users user-check person-standing graduation-cap school book book-open library
notebook-pen pencil pen-tool file-text folder folder-open clipboard-list clipboard-check
list-checks list-ordered scroll newspaper mail message-circle message-square
messages-square megaphone mic headphones speech languages quote
clock hourglass timer calendar calendar-days history
coins dollar-sign wallet banknote piggy-bank credit-card chart-line chart-bar chart-pie
trending-up trending-down percent calculator scale landmark building building-2 factory
briefcase handshake gavel house map map-pin compass route flag milestone car truck plane
ship train-front footprints heart heart-pulse activity stethoscope pill syringe hospital
wheat music palette camera image paintbrush puzzle lightbulb sparkles target crosshair
award trophy star arrow-right arrow-up-right arrow-down-right refresh-cw repeat rotate-cw
git-compare split merge layers layout-grid grid-2x2 boxes box package component shapes
circle square triangle hexagon diamond infinity sigma variable ruler check circle-check
circle-x x triangle-alert circle-alert octagon-alert info circle-help ban thumbs-up
thumbs-down hand-heart cog settings wrench hammer sliders-horizontal filter funnel gauge
plug-zap anchor bookmark tag tags hash send share-2 download upload trash-2 goal
list-tree workflow waypoints blocks construction
""".split()

ELEMENTS = {"path", "circle", "rect", "line", "polyline", "polygon", "ellipse"}
ATTRS = {
    "d",
    "cx",
    "cy",
    "r",
    "rx",
    "ry",
    "x",
    "y",
    "x1",
    "y1",
    "x2",
    "y2",
    "width",
    "height",
    "points",
}
_VALUE = re.compile(r"^[0-9a-zA-Z.,\- ]*$")  # numbers, path commands, separators


def _inner(svg: str, name: str) -> str:
    """The icon's shapes, rebuilt from the allowlist; raises on anything else."""
    root = ET.fromstring(re.sub(r"<!--.*?-->", "", svg, flags=re.S))
    parts = []
    for el in root:
        tag = el.tag.rsplit("}", 1)[-1]
        if tag not in ELEMENTS or len(el):
            raise SystemExit(f"{name}: unexpected <{tag}> (only plain shapes are bundled)")
        attrs = []
        for key, value in el.attrib.items():
            if key in ("fill", "stroke") and value in ("none", "currentColor"):
                attrs.append(f'{key}="{value}"')  # dots drawn solid in the text colour
                continue
            if key not in ATTRS or not _VALUE.match(value):
                raise SystemExit(f"{name}: unexpected attribute {key}={value!r}")
            attrs.append(f'{key}="{value}"')
        parts.append(f"<{tag} {' '.join(attrs)}/>")
    if not parts:
        raise SystemExit(f"{name}: no shapes")
    return "".join(parts)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tarball", help="a local copy of the pinned lucide-static archive")
    args = ap.parse_args()
    if args.tarball:
        raw = Path(args.tarball).read_bytes()
    else:
        with urllib.request.urlopen(URL, timeout=60) as resp:  # noqa: S310 (fixed https URL)
            raw = resp.read()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != SHA256:
        raise SystemExit(f"checksum mismatch: {digest} (expected {SHA256} for {VERSION})")

    names = sorted(set(NAMES))
    icons: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tf:
        licence = tf.extractfile("package/LICENSE").read().decode()  # type: ignore[union-attr]
        for name in names:
            try:
                member = tf.extractfile(f"package/icons/{name}.svg")
            except KeyError:
                raise SystemExit(f"{name}: not in lucide-static {VERSION}") from None
            icons[name] = _inner(member.read().decode(), name)  # type: ignore[union-attr]

    (APP / "deck_icons.json").write_text(
        json.dumps(icons, indent=0, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8"
    )
    (APP / "deck_icons.LICENSE").write_text(
        f"Icons in deck_icons.json: lucide-static {VERSION} (https://lucide.dev),\n"
        f"archive sha256 {SHA256}, generated by backend/scripts/build_deck_icons.py.\n\n" + licence,
        encoding="utf-8",
    )
    print(f"deck_icons.json: {len(icons)} icons from lucide-static {VERSION}", file=sys.stderr)


if __name__ == "__main__":
    main()
