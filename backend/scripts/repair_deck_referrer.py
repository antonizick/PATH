#!/usr/bin/env python3
"""One-off: retrofit referrer protection into decks already written to disk.

Decks built before 2026-07-29 carry `rel="noopener"` on citation links but not
`noreferrer`, so a single click on a citation leaked the deck's own (secret,
unguessable) URL to the third-party site via the Referer header.

Rebuilding every deck would cost hours of GPU narration for a two-attribute
fix, so this patches the HTML in place. Idempotent.

Run: cd backend && .venv/bin/python scripts/repair_deck_referrer.py [--dry-run]
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.routers.learn import MEDIA_ROOT  # noqa: E402

DRY = "--dry-run" in sys.argv
META = '<meta name="referrer" content="no-referrer">'

patched = skipped = 0
for index in sorted((MEDIA_ROOT / "decks").rglob("index.html")):
    html = index.read_text(encoding="utf-8")
    original = html
    html = html.replace('rel="noopener"', 'rel="noopener noreferrer"')
    if META not in html:
        html = html.replace(
            '<meta name="viewport" content="width=device-width, initial-scale=1.0">',
            '<meta name="viewport" content="width=device-width, initial-scale=1.0">\n' + META,
            1,
        )
    if html == original:
        skipped += 1
        continue
    if not DRY:
        index.write_text(html, encoding="utf-8")
    patched += 1
    print(f"  patched {index.relative_to(MEDIA_ROOT)}")

print(f"{'would patch' if DRY else 'patched'} {patched} deck(s), {skipped} already clean")
