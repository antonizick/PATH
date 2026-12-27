"""Verbose curriculum-build debug capture — a troubleshooting instrument.

Writes the FULL system prompt, user messages, raw model response, and any
traceback (including partial output when a stream dies mid-generation) to one
append-only file so a failed build can be reconstructed exactly. The structured
CurriculumLogger only keeps token counts + a 200-char preview; this fills the gap.

Toggle:
    PATH_BUILD_DEBUG=0        # disable
    PATH_BUILD_DEBUG_LOG=...  # override path (default /tmp/path_build_debug.log)

# lucent: temporary diagnostic. Once the crash is understood, either gate this to
#   PATH_BUILD_DEBUG=0 by default or delete the module + call sites. It is
#   deliberately verbose (full prompts/responses) — not for production-on.
"""

import os
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

ENABLED = os.getenv("PATH_BUILD_DEBUG", "1") != "0"  # default ON while troubleshooting
LOG_PATH = Path(os.getenv("PATH_BUILD_DEBUG_LOG", "/tmp/path_build_debug.log"))

_RULE = "═" * 78


def _write(block: str) -> None:
    if not ENABLED:
        return
    try:
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(block + "\n")
    except Exception:  # noqa: BLE001 — a debug logger must never break a build
        pass


def _stamp() -> str:
    return datetime.utcnow().isoformat(timespec="milliseconds")


def event(tag: str, **fields: Any) -> None:
    """A one-line milestone (e.g. build start, source counts, parse outcome)."""
    extra = "  ".join(f"{k}={v}" for k, v in fields.items())
    _write(f"\n{_RULE}\n[{_stamp()}] {tag}    {extra}".rstrip())


def prompt(tag: str, messages: list[dict[str, str]], *, model: str = "?") -> None:
    """Dump the full prompt sent to the model — every role and its full content."""
    lines = [f"\n{_RULE}", f"[{_stamp()}] PROMPT · {tag} · model={model}"]
    for i, m in enumerate(messages):
        content = m.get("content", "")
        lines.append(f"  ── message[{i}] role={m.get('role','?')} ({len(content):,} chars) ──")
        lines.append(content)
    _write("\n".join(lines))


def response(
    tag: str,
    content: str,
    *,
    model: str = "?",
    prompt_tokens: int = 0,
    gen_tokens: int = 0,
    duration_ms: int = 0,
) -> None:
    """Dump the full raw model response (before any tag parsing)."""
    head = (
        f"[{_stamp()}] RESPONSE · {tag} · model={model} · "
        f"prompt_tokens={prompt_tokens} gen_tokens={gen_tokens} duration_ms={duration_ms} · "
        f"len={len(content):,}"
    )
    _write(f"\n{_RULE}\n{head}\n{content}")


def parsed(tag: str, *, structure: Optional[dict], prose: Optional[str] = None) -> None:
    """Record whether tag-parsing produced a curriculum structure."""
    mods = len(structure.get("modules", [])) if isinstance(structure, dict) else 0
    _write(
        f"\n{_RULE}\n[{_stamp()}] PARSED · {tag} · structure={'YES' if structure else 'NONE'} · "
        f"modules={mods} · prose_len={len(prose or '')}"
    )


def error(tag: str, exc: BaseException, *, partial: str = "") -> None:
    """Dump a full traceback and any partial output captured before the failure."""
    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    block = [f"\n{_RULE}", f"[{_stamp()}] ERROR · {tag} · {type(exc).__name__}: {exc}"]
    if partial:
        block.append(f"  ── partial output captured before failure ({len(partial):,} chars) ──")
        block.append(partial)
    block.append("  ── traceback ──")
    block.append(tb.rstrip())
    _write("\n".join(block))
