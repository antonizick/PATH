"""Layout mix and visible words per slide for deck spec.json files (Phase 16f).

Run from backend/:
  .venv/bin/python scripts/deck_stats.py media/decks/*/*/spec.json [--json]

For each deck: teaching slides, distinct layouts, the most-used layout and its
share, median visible words per teaching slide (heading, subtitle and every
field the echo check reads), and how many slides carry a picture. A final line
sums every deck given. Read-only; touches nothing but the files named.
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.deck_spec import _slide_text  # noqa: E402
from app.deck_template import TEACHING_TYPES  # noqa: E402


def visible_words(slide: dict[str, Any]) -> int:
    text = " ".join([str(slide.get("heading") or ""), str(slide.get("subtitle") or "")])
    return len((text + " " + _slide_text(slide)).split())


def deck_stats(spec: dict[str, Any]) -> dict[str, Any]:
    teaching = [s for s in spec.get("slides", []) if s.get("type") in TEACHING_TYPES]
    mix = Counter(s["type"] for s in teaching)
    top, top_n = mix.most_common(1)[0] if mix else ("-", 0)
    words = [visible_words(s) for s in teaching]
    return {
        "teaching": len(teaching),
        "distinct": len(mix),
        "top": top,
        "top_share": round(top_n / len(teaching), 3) if teaching else 0.0,
        "median_words": statistics.median(words) if words else 0,
        "words": words,
        "images": sum(1 for s in teaching if s.get("image")),
        "mix": dict(mix.most_common()),
    }


def main(argv: list[str]) -> None:
    as_json = "--json" in argv
    paths = [Path(a) for a in argv if a != "--json"]
    rows, all_words, all_mix = [], [], Counter()
    for p in paths:
        st = deck_stats(json.loads(p.read_text(encoding="utf-8")))
        rows.append({"deck": str(p), **st})
        all_words += st["words"]
        all_mix.update(st["mix"])
    total = sum(all_mix.values())
    summary = {
        "decks": len(rows),
        "teaching": total,
        "median_words": statistics.median(all_words) if all_words else 0,
        "top_share": round(max(all_mix.values()) / total, 3) if total else 0.0,
        "mix": dict(all_mix.most_common()),
    }
    if as_json:
        print(json.dumps({"decks": rows, "all": summary}, indent=2))
        return
    for r in rows:
        print(
            f"{r['deck']}: {r['teaching']} teaching, {r['distinct']} layouts, "
            f"top {r['top']} {r['top_share']:.0%}, median {r['median_words']} words, "
            f"{r['images']} pictures | {r['mix']}"
        )
    print(
        f"ALL: {summary['decks']} decks, {total} teaching slides, median "
        f"{summary['median_words']} words, top share {summary['top_share']:.0%} | {summary['mix']}"
    )


if __name__ == "__main__":
    main(sys.argv[1:])
