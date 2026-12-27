"""Guarded outbound fetching — the single trust boundary for user-supplied URLs.

**Every code path that fetches a URL a user supplied must go through
`fetch_and_extract()` here.** There is exactly one such boundary on purpose: the
guard used to live in `research.py`, `extract.py` had none, and the URL-ingest
path (`POST /api/sources/url`) was therefore an unguarded server-side request
forgery. On a host with an IAM instance role that meant any logged-in user could
ingest `http://169.254.169.254/latest/meta-data/iam/security-credentials/<role>`
and read the deployment's cloud credentials back out as a source document.

What it enforces, in order:

1. **Scheme** — http/https only. No `file://`, no `gopher://`.
2. **Pre-resolution address check** — the hostname is resolved and every answer
   must be a public address. Private, loopback, link-local (which is where cloud
   metadata lives), reserved and multicast ranges are refused.
3. **Redirect re-validation** — the *final* URL is checked again, because a
   public URL is free to redirect to `127.0.0.1`.
4. **Peer address check** — after connecting, the address actually connected to
   is read off the socket and re-checked. Steps 2 and 4 resolve DNS separately,
   so a 0-TTL record that alternates between a public IP and a private one
   (DNS rebinding) passes step 2; step 4 is what catches it. The request has
   already been sent at that point, but no response body reaches the caller.
5. **Size cap and content type** — 3 MB ceiling, HTML/text only, so a huge or
   binary body cannot exhaust memory.

Treat every returned byte as hostile.
"""

from __future__ import annotations

import ipaddress
import logging
import socket
from typing import Any, NamedTuple, Optional
from urllib.parse import urlparse

import httpx

log = logging.getLogger("path.net_fetch")

__all__ = [
    "is_safe_url",
    "fetch_and_extract",
    "fetch",
    "fetch_binary",
    "FetchResult",
    "NO_ARTICLE_TEXT",
    "FETCH_TIMEOUT_SECONDS",
    "MAX_FETCH_BYTES",
    "MAX_IMAGE_BYTES",
    "ALLOWED_IMAGE_TYPES",
    "USER_AGENT",
]

# ── Tunables (trust boundary + cost caps) ────────────────────────────────────
FETCH_TIMEOUT_SECONDS = 12.0
MAX_FETCH_BYTES = 3_000_000  # 3 MB cap — refuse to buffer huge/binary bodies
# Wikimedia (and others) enforce a User-Agent policy: a UA with no contact
# handle is refused outright. Measured 2026-07-30 against upload.wikimedia.org —
# a bare product/version UA returns 403, the same string with a project URL
# returns 200. That silently removed half of the deck-imagery sources, so the
# identifying URL is not cosmetic.
#
# A URL, deliberately, not an email: this ships to strangers' machines and must
# not advertise anyone's personal address. A tenant who wants to be reachable
# sets `http_user_agent` to their own string.
DEFAULT_USER_AGENT = "PATH/1.0 (https://github.com/antonizick/aivu; self-hosted study tool)"


def _user_agent() -> str:
    """Settings override, with the policy-compliant default. Imported lazily so
    this module stays usable (and its guard checks runnable) without config."""
    try:
        from .config import get_settings

        return get_settings().http_user_agent or DEFAULT_USER_AGENT
    except Exception:  # noqa: BLE001
        return DEFAULT_USER_AGENT


# Back-compat alias for callers that read the constant directly.
USER_AGENT = DEFAULT_USER_AGENT

# Binary (image) fetches get their own, larger cap: a 2400px presentation JPEG
# legitimately exceeds the 3 MB article-text ceiling, so reusing that limit
# would silently reject every usable image. Still bounded — this is a cost cap,
# not a formality.
MAX_IMAGE_BYTES = 12_000_000  # 12 MB
ALLOWED_IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp")

# Returned when the fetch itself succeeded but the page carried no article text.
# Callers distinguish this benign outcome from a blocked or failed fetch.
NO_ARTICLE_TEXT = "no extractable article text"


def _ip_allowed(ip_str: str) -> tuple[bool, str]:
    """Is this literal address one we are willing to talk to?"""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True, ""  # not an address we can classify; other checks apply
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
        return False, f"non-public address {ip_str}"
    return True, ""


def is_safe_url(url: str) -> tuple[bool, str]:
    """Reject non-http(s) schemes and private/loopback/link-local hosts (SSRF guard)."""
    try:
        p = urlparse(url)
    except Exception:
        return False, "unparseable url"
    if p.scheme not in ("http", "https"):
        return False, f"disallowed scheme {p.scheme!r}"
    host = p.hostname
    if not host:
        return False, "no host"
    # Resolve and reject private/loopback/link-local/reserved ranges.
    try:
        infos = socket.getaddrinfo(host, None)
    except Exception as e:
        return False, f"DNS resolution failed: {e}"
    for info in infos:
        ok, reason = _ip_allowed(info[4][0])
        if not ok:
            return False, f"host resolves to {reason}"
    return True, ""


def _peer_ip(resp: httpx.Response) -> Optional[str]:
    """The address actually connected to, or None if the transport won't say."""
    stream: Any = resp.extensions.get("network_stream")
    if stream is None:
        return None
    try:
        addr = stream.get_extra_info("server_addr")
    except Exception:  # noqa: BLE001 — a missing extra_info must not fail the fetch
        return None
    return addr[0] if addr else None


def fetch_and_extract(url: str) -> tuple[str, Optional[str]]:
    """Fetch a URL and extract main article text. Returns (text, error).

    On any failure returns ("", reason) — callers handle per-URL, never abort the
    batch. Enforces the trust boundary documented at the top of this module.
    """
    ok, reason = is_safe_url(url)
    if not ok:
        return "", f"blocked: {reason}"

    try:
        with httpx.Client(
            timeout=FETCH_TIMEOUT_SECONDS,
            follow_redirects=True,
            headers={"User-Agent": _user_agent()},
            max_redirects=5,
        ) as client:
            with client.stream("GET", url) as resp:
                resp.raise_for_status()
                # Re-validate the final URL after redirects (redirect SSRF guard).
                ok, reason = is_safe_url(str(resp.url))
                if not ok:
                    return "", f"blocked after redirect: {reason}"
                # Re-check the address we actually reached. is_safe_url resolves
                # DNS separately from the connection, so this is what catches a
                # rebinding record that answered publicly the first time.
                peer = _peer_ip(resp)
                if peer is not None:
                    ok, reason = _ip_allowed(peer)
                    if not ok:
                        log.warning("Blocked fetch of %s — connected to %s", url, peer)
                        return "", f"blocked: connected to {reason}"
                ctype = resp.headers.get("content-type", "").lower()
                if ctype and "html" not in ctype and "text" not in ctype:
                    return "", f"skipped non-HTML content-type {ctype!r}"
                # Read with a hard size cap so a huge/binary body can't exhaust memory.
                buf = bytearray()
                for chunk in resp.iter_bytes():
                    buf.extend(chunk)
                    if len(buf) > MAX_FETCH_BYTES:
                        return "", f"skipped: body exceeds {MAX_FETCH_BYTES} bytes"
                html = buf.decode(resp.encoding or "utf-8", errors="replace")
    except httpx.HTTPStatusError as e:
        return "", f"HTTP {e.response.status_code}"
    except httpx.HTTPError as e:
        return "", f"fetch error: {type(e).__name__}: {str(e)[:120]}"
    except Exception as e:  # noqa: BLE001 — one bad page must not kill the batch
        return "", f"unexpected fetch error: {str(e)[:120]}"

    try:
        import trafilatura

        text = trafilatura.extract(html, include_comments=False, favor_recall=True) or ""
    except Exception as e:  # noqa: BLE001
        return "", f"extract error: {str(e)[:120]}"

    text = text.strip()
    if not text:
        return "", NO_ARTICLE_TEXT
    return text, None


class FetchResult(NamedTuple):
    """What a guarded fetch returns when the caller needs more than the bytes.

    ``status`` is the HTTP status (0 when no response arrived) and ``headers``
    the response headers, so a polite client can read ``Retry-After``. Treat
    ``data`` as hostile, exactly as for every other fetch in this module."""

    data: bytes
    error: Optional[str]
    status: int = 0
    headers: dict[str, str] = {}


# Test hook: an ``httpx`` transport (``httpx.MockTransport``) used instead of the
# network. Production never sets it; the guards still run around it.
_transport: Optional[httpx.BaseTransport] = None


def fetch(
    url: str,
    *,
    max_bytes: int = MAX_IMAGE_BYTES,
    allowed_types: tuple[str, ...] = ALLOWED_IMAGE_TYPES,
    headers: Optional[dict[str, str]] = None,
    form: Optional[dict[str, str]] = None,
) -> FetchResult:
    """The guarded fetch behind `fetch_binary`, with status and headers kept.

    ``form`` makes it a POST of URL-encoded fields (an OAuth token request);
    otherwise it is a GET. ``headers`` are added to the descriptive User-Agent
    (an ``Authorization`` bearer, say). Never raises.

    Lives here rather than in the imagery module deliberately: this file is the
    ONE guarded outbound path, and a second fetcher elsewhere is how a codebase
    ends up with two SSRF postures and only one of them maintained. Every check
    `fetch_and_extract` performs is performed here — scheme, DNS-resolved
    address, post-redirect re-validation, and the peer address actually
    connected to (which is what closes DNS rebinding).

    Differs from `fetch_and_extract` in two ways, both necessary: a caller-set
    size cap, and a content-type ALLOWLIST rather than an HTML check. An
    allowlist matters more here than for text: image bytes are handed to a
    decoder, so "whatever the server said" is not an acceptable input.
    """
    ok, reason = is_safe_url(url)
    if not ok:
        return FetchResult(b"", f"blocked: {reason}")

    try:
        with httpx.Client(
            timeout=FETCH_TIMEOUT_SECONDS,
            follow_redirects=True,
            headers={"User-Agent": _user_agent(), **(headers or {})},
            max_redirects=5,
            transport=_transport,
        ) as client:
            req = (
                client.stream("POST", url, data=form)
                if form is not None
                else client.stream("GET", url)
            )
            with req as resp:
                status, rheaders = resp.status_code, dict(resp.headers)
                if resp.is_error:
                    return FetchResult(b"", f"HTTP {status}", status, rheaders)
                ok, reason = is_safe_url(str(resp.url))
                if not ok:
                    return FetchResult(b"", f"blocked after redirect: {reason}", status)
                peer = _peer_ip(resp)
                if peer is not None:
                    ok, reason = _ip_allowed(peer)
                    if not ok:
                        log.warning("Blocked fetch of %s — connected to %s", url, peer)
                        return FetchResult(b"", f"blocked: connected to {reason}", status)
                ctype = resp.headers.get("content-type", "").lower().split(";")[0].strip()
                if ctype not in allowed_types:
                    return FetchResult(b"", f"disallowed content-type {ctype!r}", status)
                buf = bytearray()
                for chunk in resp.iter_bytes():
                    buf.extend(chunk)
                    if len(buf) > max_bytes:
                        return FetchResult(b"", f"body exceeds {max_bytes} bytes", status)
    except httpx.HTTPError as e:
        return FetchResult(b"", f"fetch error: {type(e).__name__}: {str(e)[:120]}")
    except Exception as e:  # noqa: BLE001 — one bad fetch must not kill the build
        return FetchResult(b"", f"unexpected fetch error: {str(e)[:120]}")

    if not buf:
        return FetchResult(b"", "empty body", status, rheaders)
    return FetchResult(bytes(buf), None, status, rheaders)


def fetch_binary(
    url: str,
    max_bytes: int = MAX_IMAGE_BYTES,
    allowed_types: tuple[str, ...] = ALLOWED_IMAGE_TYPES,
) -> tuple[bytes, Optional[str]]:
    """Fetch a binary asset (an image) under the same trust boundary. Returns
    (data, error); on any failure returns (b"", reason) and never raises."""
    r = fetch(url, max_bytes=max_bytes, allowed_types=allowed_types)
    return r.data, r.error


if __name__ == "__main__":
    # Runnable check: no outbound network needed. Literal addresses and
    # localhost resolve without leaving the machine.
    assert not is_safe_url("file:///etc/passwd")[0]
    assert not is_safe_url("http://localhost/admin")[0]
    assert not is_safe_url("http://127.0.0.1:5433/")[0]
    assert not is_safe_url("http://169.254.169.254/")[0]  # cloud metadata
    assert not is_safe_url("http://[::1]/")[0]  # IPv6 loopback
    assert not is_safe_url("http://192.168.1.10/notes")[0]
    assert not is_safe_url("http://10.0.0.5/")[0]
    assert is_safe_url("http://93.184.216.34/")[0]  # public literal

    # The peer-address classifier is what closes DNS rebinding; check it directly.
    assert not _ip_allowed("169.254.169.254")[0]
    assert _ip_allowed("93.184.216.34")[0]

    # The binary path must refuse everything the text path refuses. A second
    # fetcher that forgot one of these checks is the failure this asserts away.
    assert fetch_binary("file:///etc/passwd")[0] == b""
    assert "blocked" in fetch_binary("http://169.254.169.254/latest/meta-data/")[1]
    assert "blocked" in fetch_binary("http://127.0.0.1:5433/")[1]
    assert "blocked" in fetch_binary("http://192.168.1.10/logo.png")[1]
    assert "blocked" in fetch("http://10.0.0.5/token", form={"a": "b"}).error

    print("net_fetch guard checks passed")
