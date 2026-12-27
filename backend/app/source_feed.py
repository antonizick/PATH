"""Content-feeding strategy for document -> curriculum synthesis (Phase 3).

A source document can dwarf the local model's context window. This module decides
HOW to present a set of sources' extracted text to the synthesis model:

- Small enough to fit the char budget -> feed the full text verbatim.
- Too large -> map step: summarize each oversize source into a faithful outline
  (chunk -> summarize -> stitch), then feed the outlines. The reduce step (the
  actual curriculum synthesis) happens in the caller against these outlines.

The budget is in characters (~4 chars/token) so we never need a tokenizer here.

# lucent: char-budget + per-source-summary ceiling. Upgrades when quality demands:
#   (1) real tokenizer for exact budgeting; (2) embed-rank chunks and summarize only
#   the most representative ones instead of a linear scan; (3) hierarchical reduce
#   for very large corpora. Current linear summarize is faithful but O(chunks) LLM
#   calls on huge docs — fine for typical uploads, slow for whole books.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Optional

from .chunking import chunk_text

log = logging.getLogger("path.source_feed")

# ~12k tokens of source budget, leaving headroom for the prompt + generation in a
# typical local context window. Conservative on purpose.
CHAR_BUDGET = 48_000

# How much of an oversize source to scan when building its outline. Caps LLM calls
# so one giant upload can't run for minutes; the tail is noted as omitted.
MAX_SUMMARY_CHARS_PER_SOURCE = 60_000

_SUMMARIZE_SYSTEM = (
    "You are a precise summarizer. Produce a faithful, structured outline of the "
    "text below: the main topics and sub-topics in the order presented, with enough "
    "specificity that a curriculum could be built from the outline alone. Preserve "
    "key terminology verbatim. Do NOT add information not present in the text. "
    "Output a nested bullet outline only — no preamble."
)


@dataclass
class FedSource:
    source_id: int
    title: str
    text: str  # full text or generated outline
    char_count: int  # length of the ORIGINAL extracted text
    summarized: bool  # True if `text` is an outline, not the raw text
    truncated: bool  # True if original was truncated before summarizing


def _summarize_source(
    text: str,
    title: str,
    summarize: Callable[[str], str],
) -> tuple[str, bool]:
    """Reduce one oversize source to a faithful outline. Returns (outline, truncated)."""
    truncated = len(text) > MAX_SUMMARY_CHARS_PER_SOURCE
    scan = text[:MAX_SUMMARY_CHARS_PER_SOURCE]
    chunks = chunk_text(scan, chunk_size=12_000, overlap=500)

    partials: list[str] = []
    for i, chunk in enumerate(chunks):
        out = summarize(f"[{title} — part {i + 1}/{len(chunks)}]\n\n{chunk}").strip()
        if out:
            partials.append(out)

    return "\n".join(partials), truncated


def prepare_sources(
    sources: list[tuple[int, str, str]],
    summarize: Optional[Callable[[str], str]] = None,
    *,
    char_budget: int = CHAR_BUDGET,
    on_source_progress: Optional[Callable[[int, int, str], None]] = None,
) -> list[FedSource]:
    """Decide feed mode per source so the combined text fits the budget.

    Args:
        sources: list of (source_id, title, extracted_text), only non-empty texts.
        summarize: callable(text)->summary used for the map step. If None, oversize
            sources are hard-truncated instead of summarized (offline/degraded path).
        char_budget: total character budget across all fed sources.

    Strategy: if the combined raw text fits the budget, feed everything verbatim.
    Otherwise summarize (or truncate) each source proportionally so the union fits.
    """
    total = sum(len(t) for _, _, t in sources)

    # Fast path: everything fits raw.
    if total <= char_budget:
        return [
            FedSource(sid, title, text, len(text), summarized=False, truncated=False)
            for sid, title, text in sources
        ]

    # Over budget: reduce. Per-source share of the budget (min floor so tiny sources
    # aren't starved when one source is huge).
    n = len(sources)
    per_source_budget = max(char_budget // n, 2_000)

    fed: list[FedSource] = []
    for idx, (sid, title, text) in enumerate(sources, 1):
        if on_source_progress:
            on_source_progress(idx, n, title)
        if len(text) <= per_source_budget:
            fed.append(FedSource(sid, title, text, len(text), False, False))
            continue

        if summarize is not None:
            outline, truncated = _summarize_source(text, title, summarize)
            # If the outline itself blows the budget, hard-cap it.
            if len(outline) > per_source_budget:
                outline = outline[:per_source_budget] + "\n…[outline truncated]"
                truncated = True
            fed.append(FedSource(sid, title, outline, len(text), True, truncated))
        else:
            # Degraded: no summarizer available — truncate with a clear note.
            clipped = text[:per_source_budget] + "\n…[source truncated to fit context]"
            fed.append(FedSource(sid, title, clipped, len(text), False, True))

    return fed


def render_for_prompt(fed: list[FedSource]) -> str:
    """Format prepared sources into the `{sources}` block for the synthesis prompt."""
    parts: list[str] = []
    for i, f in enumerate(fed, 1):
        mode = (
            "outline (summarized — original too large to include in full)"
            if f.summarized
            else "full text"
        )
        note = (
            " [original truncated before summarizing]"
            if (f.truncated and f.summarized)
            else (" [truncated to fit context]" if f.truncated else "")
        )
        header = f"### Source {i}: {f.title} — {mode}{note} ({f.char_count:,} chars original)"
        parts.append(f"{header}\n{f.text}")
    return "\n\n".join(parts)


if __name__ == "__main__":
    # Runnable check: no Ollama. Verifies feed-mode decisions and rendering.
    small = [(1, "A", "x" * 100), (2, "B", "y" * 200)]
    fed = prepare_sources(small, summarize=None, char_budget=1000)
    assert all(not f.summarized and not f.truncated for f in fed), "small should feed raw"
    assert sum(len(f.text) for f in fed) == 300

    # Over budget, no summarizer -> truncate. (per_source_budget floors at 2000.)
    big = [(1, "Big", "z" * 5000)]
    fed = prepare_sources(big, summarize=None, char_budget=1000)
    assert fed[0].truncated and not fed[0].summarized, "oversize w/o summarizer -> truncate"
    assert len(fed[0].text) < 5000, "should be truncated below original length"

    # Over budget, with a fake summarizer -> summarized.
    fed = prepare_sources(big, summarize=lambda t: "- topic", char_budget=1000)
    assert fed[0].summarized, "oversize w/ summarizer -> outline"
    assert "- topic" in fed[0].text

    rendered = render_for_prompt(fed)
    assert "Source 1: Big" in rendered and "summarized" in rendered
    print("OK: source_feed feed-mode decisions + rendering verified (no Ollama)")
