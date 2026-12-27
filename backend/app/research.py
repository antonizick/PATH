"""Internet research + credibility validation (Phase 4).

Pipeline: web_search (ddgs, keyless) -> fetch_and_extract (httpx + trafilatura)
-> score_credibility (deterministic heuristics blended with a local-LLM judge)
-> caller drops below-threshold results and ingests the rest.

Run-time AI is LOCAL only: the credibility judge runs on the Ollama FAST model.
The ONLY outbound internet is the deliberate search + page fetch here.

Trust boundary: this module fetches arbitrary attacker-influenced URLs, and does
it through `net_fetch.fetch_and_extract` — the one guarded outbound path, shared
with source ingestion. Scheme/address validation, redirect and peer re-checks,
size cap and content-type live there. Treat every fetched byte as hostile.

# lucent: heuristic-weights + domain-reputation ceiling. Upgrade path: replace the
#   static TLD/domain tables with a maintained source-reputation feed, and swap
#   ddgs for self-hosted SearXNG (port 8113, deferred) if rate-limits/quality bite.
"""

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import urlparse

from .llm_parse import extract_json
from .net_fetch import fetch_and_extract, is_safe_url
from .ollama_client import ModelRole, generate_json

log = logging.getLogger("path.research")

# ── Tunables (cost caps; fetch limits live in net_fetch) ─────────────────────
MAX_TEXT_CHARS_FOR_JUDGE = 6_000  # only the head of the article goes to the LLM judge

# lucent: threshold ceiling — single global cutoff. Make per-curriculum/admin-
#   configurable if learners want stricter/looser sourcing.
CREDIBILITY_THRESHOLD = 0.6  # results scoring below this are EXCLUDED

# ── Credibility heuristics ───────────────────────────────────────────────────
# lucent: hand-tuned reputation tables. These are GUIDANCE signals, never ground
#   truth — the score is always surfaced to the user with its rationale. Replace
#   with a maintained reputation feed when one is worth the dependency.
#
# TLDs that correlate with vetted/institutional content (small positive nudge).
_TRUSTED_TLDS = {"edu", "gov", "mil", "int"}
# TLDs that correlate with spam/low-effort content (small negative nudge).
_SUSPECT_TLDS = {"biz", "info", "click", "xyz", "top", "loan", "work", "zip", "review"}
# Domains with a strong reputation for the kinds of topics PATH teaches.
# Substring match on the registrable host. Keep short + defensible.
_REPUTABLE_DOMAINS = {
    "wikipedia.org",
    "investopedia.com",
    "khanacademy.org",
    "nature.com",
    "sciencedirect.com",
    "ncbi.nlm.nih.gov",
    "arxiv.org",
    "ieee.org",
    "acm.org",
    "mit.edu",
    "stanford.edu",
    "harvard.edu",
    "sec.gov",
    "federalreserve.gov",
    "bls.gov",
    "who.int",
    "imf.org",
}
# Domains we never want to cite as authoritative knowledge (UGC/forums/SEO farms).
# Not blocked from fetching — just heavily penalised so they fall below threshold
# unless other signals are very strong.
_LOW_QUALITY_DOMAINS = {
    "pinterest.com",
    "quora.com",
    "answers.com",
    "ehow.com",
    "wikihow.com",
    "facebook.com",
    "twitter.com",
    "x.com",
    "reddit.com",
    "medium.com",
    "tiktok.com",
    "instagram.com",
}

# Heuristic blend weights (sum to 1.0 with the LLM judge below).
# Heuristics are cheap + deterministic; the LLM judge reads the actual content.
# We weight the judge slightly higher because it can catch substance the URL/TLD
# signals can't, but keep heuristics meaningful so a confidently-wrong local model
# can't single-handedly admit a garbage source.
HEURISTIC_WEIGHT = 0.45
LLM_WEIGHT = 0.55

_AUTHOR_RE = re.compile(r"\b(by|author|written by)\b", re.IGNORECASE)
_DATE_RE = re.compile(r"\b(19|20)\d{2}\b")


@dataclass
class Candidate:
    url: str
    title: str
    snippet: str = ""  # search-result snippet
    text: str = ""  # extracted article text (empty until fetched)
    fetch_error: Optional[str] = None
    score: float = 0.0
    rationale: str = ""
    signals: dict[str, Any] = field(default_factory=dict)
    accepted: bool = False


# ── Search ───────────────────────────────────────────────────────────────────
def web_search(query: str, n: int = 6) -> list[Candidate]:
    """Keyless web search via ddgs. Returns Candidate stubs (url/title/snippet).

    Never raises on no-results or network errors — returns [] and logs.
    """
    query = (query or "").strip()
    if not query:
        return []

    try:
        from ddgs import DDGS

        with DDGS() as ddgs:
            raw = ddgs.text(query, max_results=max(1, min(n, 20)))
    except Exception as e:  # noqa: BLE001 — search must degrade, not crash ingestion
        log.warning("web_search failed for %r: %s", query, e)
        return []

    out: list[Candidate] = []
    seen: set[str] = set()
    for r in raw or []:
        url = (r.get("href") or r.get("url") or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        out.append(
            Candidate(
                url=url,
                title=(r.get("title") or url).strip(),
                snippet=(r.get("body") or "").strip(),
            )
        )
    return out


# ── Credibility scoring ──────────────────────────────────────────────────────
def _registrable_host(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def heuristic_score(url: str, text: str) -> tuple[float, dict[str, Any]]:
    """Deterministic credibility signals from URL + content. Returns (0..1, signals).

    # lucent: weights below are hand-tuned nudges around a 0.5 neutral prior, not a
    #   calibrated model. They're transparent on purpose — every signal is reported.
    """
    p = urlparse(url)
    host = _registrable_host(url)
    tld = host.rsplit(".", 1)[-1] if "." in host else ""
    n = len(text)

    score = 0.5  # neutral prior
    signals: dict[str, Any] = {
        "https": p.scheme == "https",
        "host": host,
        "tld": tld,
        "text_chars": n,
    }

    # Transport.
    if p.scheme == "https":
        score += 0.05
    else:
        score -= 0.10

    # Domain/TLD reputation.
    reputable = any(d in host for d in _REPUTABLE_DOMAINS)
    low_quality = any(d in host for d in _LOW_QUALITY_DOMAINS)
    signals["reputable_domain"] = reputable
    signals["low_quality_domain"] = low_quality
    if reputable:
        score += 0.25
    if low_quality:
        score -= 0.30
    if tld in _TRUSTED_TLDS:
        score += 0.15
        signals["trusted_tld"] = True
    if tld in _SUSPECT_TLDS:
        score -= 0.12
        signals["suspect_tld"] = True

    # Content quality / completeness.
    has_author = bool(_AUTHOR_RE.search(text[:2000]))
    has_date = bool(_DATE_RE.search(text[:2000]))
    signals["has_author_marker"] = has_author
    signals["has_date_marker"] = has_date
    if has_author:
        score += 0.05
    if has_date:
        score += 0.05

    # Length: very short pages are usually stubs/SEO; very long, substantive ones help.
    if n < 400:
        score -= 0.15
        signals["thin_content"] = True
    elif n > 2500:
        score += 0.08
        signals["substantial_content"] = True

    score = max(0.0, min(1.0, score))
    signals["heuristic_score"] = round(score, 3)
    return score, signals


_JUDGE_SYSTEM = (
    "You are a source-credibility analyst for an educational tool. Given a URL and "
    "an excerpt of a web page, judge how trustworthy and authoritative the page is "
    "as a SOURCE OF FACTUAL LEARNING MATERIAL. Consider: expertise/authority of the "
    "publisher, objectivity vs. promotion/advertising, accuracy signals, citations, "
    "recency, and whether it reads as substantive content vs. SEO filler or opinion. "
    "Be skeptical of marketing pages, content farms, and unsourced claims. "
    'Respond ONLY with JSON: {"score": <float 0..1>, "rationale": "<one short sentence>"}. '
    "0 = untrustworthy/spam, 1 = highly authoritative."
)


def llm_score(url: str, text: str) -> tuple[Optional[float], str]:
    """Local-LLM credibility judge (FAST model). Returns (score|None, rationale).

    Returns (None, reason) if the model is unreachable or returns junk; the caller
    then falls back to heuristics alone rather than failing the whole result.
    """
    excerpt = text[:MAX_TEXT_CHARS_FOR_JUDGE]
    prompt = f"URL: {url}\n\nPAGE EXCERPT:\n{excerpt}\n\nJudge this source."
    try:
        raw = generate_json(prompt, role=ModelRole.fast, system=_JUDGE_SYSTEM)
    except Exception as e:  # noqa: BLE001 — degrade to heuristics, don't crash
        log.warning("llm_score failed for %s: %s", url, e)
        return None, f"LLM judge unavailable ({type(e).__name__})"

    obj = extract_json(raw)
    if not obj or "score" not in obj:
        return None, "LLM judge returned unparseable output"
    try:
        score = float(obj["score"])
    except (TypeError, ValueError):
        return None, "LLM judge returned non-numeric score"
    score = max(0.0, min(1.0, score))
    rationale = str(obj.get("rationale", "")).strip()[:300] or "(no rationale)"
    return score, rationale


def score_credibility(url: str, text: str, meta: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Blend deterministic heuristics with the local-LLM judge.

    Returns {score: 0..1, rationale: str, signals: dict}. The blend is
    HEURISTIC_WEIGHT * heuristics + LLM_WEIGHT * judge. If the judge is
    unavailable, heuristics carry the full weight (degraded but functional).
    """
    h_score, signals = heuristic_score(url, text)
    j_score, j_rationale = llm_score(url, text)

    if j_score is None:
        blended = h_score
        signals["llm_available"] = False
        rationale = f"Heuristics only ({j_rationale}). " + _heuristic_rationale(signals)
    else:
        blended = HEURISTIC_WEIGHT * h_score + LLM_WEIGHT * j_score
        signals["llm_available"] = True
        signals["llm_score"] = round(j_score, 3)
        rationale = f"{j_rationale} (heuristics {h_score:.2f}, model {j_score:.2f})"

    signals["weights"] = {"heuristic": HEURISTIC_WEIGHT, "llm": LLM_WEIGHT}
    return {"score": round(blended, 3), "rationale": rationale, "signals": signals}


def _heuristic_rationale(signals: dict[str, Any]) -> str:
    bits = []
    if signals.get("reputable_domain"):
        bits.append("reputable domain")
    if signals.get("low_quality_domain"):
        bits.append("low-quality domain")
    if signals.get("trusted_tld"):
        bits.append("institutional TLD")
    if signals.get("suspect_tld"):
        bits.append("suspect TLD")
    if not signals.get("https"):
        bits.append("no HTTPS")
    if signals.get("thin_content"):
        bits.append("thin content")
    return ("; ".join(bits) + ".") if bits else "no strong signals."


def research(query: str, n: int = 6, threshold: float = CREDIBILITY_THRESHOLD) -> list[Candidate]:
    """Full pass: search -> fetch -> score -> mark accepted/rejected vs threshold.

    Returns ALL candidates (accepted and rejected) with scores + rationale so the
    caller/UI can show why something was excluded. Does NOT ingest — the router
    owns ingestion of the accepted ones.
    """
    candidates = web_search(query, n)
    for c in candidates:
        text, err = fetch_and_extract(c.url)
        if err:
            c.fetch_error = err
            c.score = 0.0
            c.rationale = f"Excluded — fetch/extract failed: {err}"
            c.accepted = False
            continue
        c.text = text
        cred = score_credibility(c.url, text)
        c.score = cred["score"]
        c.rationale = cred["rationale"]
        c.signals = cred["signals"]
        c.accepted = c.score >= threshold
    return candidates


if __name__ == "__main__":
    # Runnable check: no network, no Ollama. Verifies the heuristic + blend logic
    # and the SSRF/scheme guard. (Live end-to-end behaviour: verify_phase4.py.)
    # Reputable HTTPS .edu with substantial content scores well on heuristics.
    good, sig = heuristic_score(
        "https://ocw.mit.edu/courses/intro",
        "By Jane Doe, 2021. " + ("Substantive lecture material. " * 200),
    )
    assert good > 0.7, f"reputable source should score high, got {good} {sig}"

    # Low-quality http content-farm with thin content scores poorly.
    bad, _ = heuristic_score("http://pinterest.com/x", "buy now")
    assert bad < 0.4, f"low-quality thin source should score low, got {bad}"

    # SSRF guard (now shared — see net_fetch.py for the full check set).
    assert not is_safe_url("file:///etc/passwd")[0]
    assert not is_safe_url("http://localhost/admin")[0]
    assert not is_safe_url("http://169.254.169.254/")[0]  # cloud metadata
    assert is_safe_url("https://example.com/")[0]

    # Blend with judge unavailable falls back to heuristics (no Ollama here).
    # Force the no-Ollama path by pointing at a dead URL excerpt — llm_score will
    # try and fail fast; we only assert the structure, not the value.
    result = score_credibility("https://example.com", "x" * 600)
    assert set(result) == {"score", "rationale", "signals"}
    assert 0.0 <= result["score"] <= 1.0
    print("OK: research heuristics + SSRF guard + blend structure verified (no network/Ollama)")
