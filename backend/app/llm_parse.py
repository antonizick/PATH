"""Helpers for coaxing structured data out of free-form LLM replies.

Local models don't always honour sentinel tokens perfectly, so these helpers are
defensive: they look for the token, then fall back to the last JSON object in the
text, and degrade gracefully when nothing parses.
"""

import json
import re
from typing import Any, Optional

_JSON_OBJ = re.compile(r"\{.*\}", re.DOTALL)

# Trailing comma before array/object close — the most common LLM JSON mistake.
_TRAILING_COMMA = re.compile(r",\s*([}\]])")

# Reasoning models (qwen3.x, deepseek-r1, …) wrap chain-of-thought in <think>…</think>
# and often draft a <CURRICULUM>/JSON block INSIDE it, then emit the real one after.
# We must strip reasoning before tag-parsing or we grab the truncated draft.
_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def strip_reasoning(text: str) -> str:
    """Remove <think>…</think> chain-of-thought so parsing/prose never sees it.

    Handles the common case (matched pair) and the lone-closing-tag case where the
    opening <think> was stripped upstream (Ollama): drop everything up to and
    including a surviving </think>.
    """
    text = _THINK_BLOCK.sub("", text)
    low = text.lower()
    i = low.rfind("</think>")
    if i != -1:
        text = text[i + len("</think>") :]
    return text.strip()


def _clean(text: str) -> str:
    """Strip trailing commas that models love to insert before ``]`` / ``}``."""
    return _TRAILING_COMMA.sub(r"\1", text)


def _try_parse(text: str) -> Optional[dict[str, Any]]:
    try:
        # strict=False tolerates literal newlines/tabs inside string values — a
        # frequent Ollama JSON-mode quirk that otherwise fails the whole parse.
        obj = json.loads(text, strict=False)
        return obj if isinstance(obj, dict) else None
    except (json.JSONDecodeError, TypeError):
        return None


def extract_json(text: str) -> Optional[dict[str, Any]]:
    """Return the first parseable JSON object found in ``text``, or None.

    Tries raw, then cleaned (trailing commas stripped), then progressively
    shorter brace-balanced candidates — because models are sloppy.
    """
    # 1 — raw text
    obj = _try_parse(text)
    if obj:
        return obj

    # 2 — cleaned (trailing commas)
    obj = _try_parse(_clean(text))
    if obj:
        return obj

    # 3 — first brace-balanced block, raw then cleaned
    match = _JSON_OBJ.search(text)
    if not match:
        return None
    candidate = match.group(0)
    while candidate:
        obj = _try_parse(candidate) or _try_parse(_clean(candidate))
        if obj:
            return obj
        # Trim back to the previous closing brace and retry.
        idx = candidate.rfind("}")
        if idx <= 0:
            break
        candidate = candidate[:idx]
        idx2 = candidate.rfind("}")
        candidate = candidate[: idx2 + 1] if idx2 != -1 else ""
    return None


def split_on_token(text: str, token: str) -> tuple[str, Optional[dict[str, Any]]]:
    """Split ``text`` at ``token`` (case-insensitive); return (prose_before, json_after_or_None)."""
    text = strip_reasoning(text)
    lower = text.lower()
    token_lower = token.lower()
    idx = lower.find(token_lower)
    if idx == -1:
        return text.strip(), None
    before = text[:idx]
    after = text[idx + len(token) :]
    return before.strip(), extract_json(after)


def _json_span(s: str) -> Optional[tuple[int, int]]:
    """Return (start, end) of the first brace-balanced JSON object in ``s``, or None.

    String/escape-aware so braces inside quoted values don't unbalance the scan.
    """
    start = s.find("{")
    if start == -1:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(s)):
        c = s[i]
        if esc:
            esc = False
            continue
        if c == "\\":
            esc = True
            continue
        if c == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return start, i + 1
    return None


def extract_tagged(
    text: str, tokens: tuple[str, ...]
) -> tuple[str, dict[str, Optional[dict[str, Any]]]]:
    """Pull each ``<TOKEN>``'s trailing JSON out of an LLM reply, in ANY order.

    Local models don't reliably put the sentinel blocks after the prose, or in the
    expected sequence, and sometimes wrap them with a closing tag (``</TOKEN>``).
    This finds every opening token wherever it sits, grabs the balanced JSON object
    that follows it, and returns the prose with all those token+JSON spans (and stray
    closing tags) removed — so prose never collapses to empty and tokens never leak.

    Returns (clean_prose, {token: parsed_obj_or_None}). First occurrence wins per token.
    """
    text = strip_reasoning(text)
    lower = text.lower()
    hits: list[tuple[int, str]] = []
    for tok in tokens:
        tl = tok.lower()
        i = lower.find(tl)
        while i != -1:
            hits.append((i, tok))
            i = lower.find(tl, i + len(tl))
    hits.sort()

    results: dict[str, Optional[dict[str, Any]]] = {t: None for t in tokens}
    cuts: list[tuple[int, int]] = []
    for k, (pos, tok) in enumerate(hits):
        seg_start = pos + len(tok)
        seg_end = hits[k + 1][0] if k + 1 < len(hits) else len(text)
        span = _json_span(text[seg_start:seg_end])
        if span:
            if results[tok] is None:
                results[tok] = extract_json(text[seg_start + span[0] : seg_start + span[1]])
            cuts.append((pos, seg_start + span[1]))
        else:
            cuts.append((pos, seg_start))  # bare token, no JSON — drop just the token

    parts: list[str] = []
    last = 0
    for s, e in sorted(cuts):
        if s > last:
            parts.append(text[last:s])
        last = max(last, e)
    parts.append(text[last:])
    prose = "".join(parts)

    # Strip any leftover closing tags for these tokens (e.g. </READINESS>).
    for tok in tokens:
        prose = re.sub(re.escape("</" + tok[1:]), "", prose, flags=re.IGNORECASE)
    return prose.strip(), results


if __name__ == "__main__":
    # Runnable check: order-independence, closing tags, prose that follows a block.
    T = ("<CURRICULUM>", "<RESEARCH>", "<READINESS>")

    # Normal order: prose → readiness → curriculum.
    p, r = extract_tagged(
        'Here you go.\n<READINESS>\n{"goals": true}\n<CURRICULUM>\n{"title": "X"}', T
    )
    assert (
        p == "Here you go."
        and r["<CURRICULUM>"] == {"title": "X"}
        and r["<READINESS>"] == {"goals": True}
    ), (p, r)

    # Readiness FIRST, wrapped in a closing tag, prose AFTER (the live-model failure).
    p, r = extract_tagged('<READINESS> {"goals": true} </READINESS>  Thank you, that helps.', T)
    assert p == "Thank you, that helps.", repr(p)
    assert r["<READINESS>"] == {"goals": True} and r["<CURRICULUM>"] is None, r

    # Research proposal mid-text; braces inside a quoted value must not break parsing.
    p, r = extract_tagged('Let me check.\n<RESEARCH>\n{"query": "a {b} c", "reason": "current"}', T)
    assert p == "Let me check." and r["<RESEARCH>"]["query"] == "a {b} c", (p, r)

    # No tokens at all → prose passthrough.
    p, r = extract_tagged("Just a question?", T)
    assert p == "Just a question?" and all(v is None for v in r.values())

    # Trailing commas (the most common model mistake) — cleaned before parse.
    p, r = extract_tagged('<CURRICULUM>\n{"title": "X", "modules": [{"title": "Y"},]}', T)
    assert r["<CURRICULUM>"] == {"title": "X", "modules": [{"title": "Y"}]}, r["<CURRICULUM>"]

    # Single trailing comma in root object.
    assert extract_json('{"a": 1,}') == {"a": 1}

    # Reasoning model: a truncated <CURRICULUM> draft inside the think block must be
    # discarded; the REAL curriculum after </think> is the one that parses.
    thinky = (
        '<CURRICULUM>\n{"title": "DRAFT", "modules": [{"title": "cut off'
        '\n</think>\n\n<CURRICULUM>\n{"title": "Real", "modules": []}'
    )
    p, r = extract_tagged(thinky, T)
    assert r["<CURRICULUM>"] == {"title": "Real", "modules": []}, r["<CURRICULUM>"]

    # split_on_token strips reasoning too.
    _, s = split_on_token(
        '<think>draft {"x":0}</think>\n<CURRICULUM>\n{"title":"Y"}', "<CURRICULUM>"
    )
    assert s == {"title": "Y"}, s

    print(
        "OK: extract_tagged order-independent + closing-tag + nested-brace + trailing-comma + reasoning-strip verified"
    )
