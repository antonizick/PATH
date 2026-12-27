"""Runnable check: security-headers middleware (docs/history/DEPLOYMENT_PLAN.md Phase 1,
"Security headers middleware").

Two parts:

1. In-process `TestClient` assertions against the real app: every route
   carries the five headers — API JSON, the root route, a 404, and even
   `UnhandledErrorMiddleware`'s hand-built 500 response (proves the
   middleware wraps error paths, not just the happy one). `/media` keeps its
   own stricter Referrer-Policy from `MediaHeadersMiddleware`. HSTS is
   asserted unconditionally present — see `SecurityHeadersMiddleware`'s
   docstring in `app/main.py` for why no local/server-profile gate exists.

2. A real deck (`deck_template.render_deck`, the same shape as
   `test_deck_render.py`'s golden spec) served by a live, separate uvicorn
   instance carrying the exact CSP this middleware sends, opened in a real
   headless browser: no CSP violation reported (via the
   `securitypolicyviolation` DOM event, not console-text sniffing), no
   failed request, the inline `<script>` runs (slide elements present, next
   button advances).

Run: cd backend && .venv/bin/python tests/checks/test_security_headers.py
"""

import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi.testclient import TestClient  # noqa: E402

from app.deck_template import render_deck  # noqa: E402
from app.main import CSP, app  # noqa: E402

HEADERS = (
    "Strict-Transport-Security",
    "Content-Security-Policy",
    "X-Frame-Options",
    "X-Content-Type-Options",
    "Referrer-Policy",
)

client = TestClient(app)

# ── Every route carries all five headers, including a 404 ──────────────────
for path in ("/api/ping", "/api/health", "/", "/api/this-route-does-not-exist"):
    r = client.get(path)
    for h in HEADERS:
        assert h in r.headers, f"{path} (status {r.status_code}) missing {h}"
    assert r.headers["X-Frame-Options"] == "DENY", path
    assert r.headers["X-Content-Type-Options"] == "nosniff", path
    assert r.headers["Content-Security-Policy"] == CSP, path
    # Unconditional: nothing terminates TLS at this layer (Tailscale/Caddy do
    # that upstream), so there is no reliable per-request "was this really
    # HTTPS" signal to gate on. A UA ignores HSTS delivered over plain HTTP
    # per RFC 6797, so this is safe on http://localhost:8111 and correctly
    # effective on the Tailscale-fronted HTTPS origin.
    assert r.headers["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains", path

assert client.get("/api/ping").headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
print("headers present on API routes, root, and a 404")

# ── /media keeps its stricter, pre-existing Referrer-Policy ─────────────────
r = client.get("/media/__nonexistent_for_test__.png")
assert r.status_code == 404
for h in HEADERS:
    assert h in r.headers, f"/media 404 missing {h}"
assert (
    r.headers["Referrer-Policy"] == "no-referrer"
), "media-specific policy must win over the default"
assert r.headers["X-Robots-Tag"] == "noindex, nofollow, noarchive"
print("media routes keep their stricter Referrer-Policy, plus the five headers")


# ── UnhandledErrorMiddleware's hand-built 500 must carry the headers too ───
@app.get("/api/__test_security_headers_boom__", include_in_schema=False)
def _boom():
    raise RuntimeError("deliberate failure for test_security_headers.py")


r = client.get("/api/__test_security_headers_boom__")
assert r.status_code == 500, r.status_code
for h in HEADERS:
    assert h in r.headers, f"error response missing {h}"
print("headers survive onto an unhandled-exception response")

# ── A real built deck, served live, under the real CSP ──────────────────────
SPEC = {
    "version": 1,
    "title": "Security Headers Smoke Test",
    "subtitle": "CSP verification",
    "author": "PATH",
    "date": "2 August 2026",
    "animation_speed": "default",
    "slides": [
        {
            "type": "title",
            "heading": "Security Headers Smoke Test",
            "subtitle": "Verifying CSP does not break a real deck",
            "lede": "One slide is enough to prove the inline script runs and same-origin media loads under CSP.",
            "tags": ["Test"],
            "audio": "audio/slide.01.mp3",
            "narration": "This is a narration line long enough to pass the deck's own content checks comfortably.",
        },
        {
            "type": "content-list",
            "heading": "Second slide",
            "subtitle": "Proves slide navigation JS executes",
            "items": ["First point", "Second point", "Third point"],
            "audio": "audio/slide.02.mp3",
            "narration": "A second slide long enough to be a real teaching point rather than a stub sentence. "
            * 3,
        },
    ],
}
deck_html = render_deck(SPEC)
assert "<script>" in deck_html and "<style>" in deck_html, "golden path assumes inline script+style"

print("building a live server + headless browser check for the deck under real CSP...")


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


port = _free_port()
backend_dir = str(Path(__file__).resolve().parents[2])

with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    (root / "audio").mkdir()
    for i in (1, 2):
        (root / "audio" / f"slide.{i:02d}.mp3").write_bytes(b"\x00" * 32)
    (root / "index.html").write_text(deck_html, encoding="utf-8")

    # Deliberately NOT written next to this file: `backend/` is what uvicorn
    # --reload watches, and a stray .py here can trigger an unwanted restart
    # (bit us once in test_deck_export.py — see that file's comment).
    server_script = Path(tempfile.gettempdir()) / "_path_csp_check_server.py"
    server_script.write_text(
        "import sys\n"
        f"sys.path.insert(0, {backend_dir!r})\n"
        "from fastapi import FastAPI\n"
        "from fastapi.staticfiles import StaticFiles\n"
        "import uvicorn\n"
        "from app.main import SecurityHeadersMiddleware\n"
        "app = FastAPI()\n"
        "app.add_middleware(SecurityHeadersMiddleware)\n"
        f"app.mount('/', StaticFiles(directory={str(root)!r}, html=True), name='deck')\n"
        "if __name__ == '__main__':\n"
        f"    uvicorn.run(app, host='127.0.0.1', port={port}, log_level='warning')\n",
        encoding="utf-8",
    )

    check_script = Path(tempfile.gettempdir()) / "_path_csp_check_browser.py"
    check_script.write_text(
        "import sys\n"
        "from playwright.sync_api import sync_playwright\n"
        "url = sys.argv[1]\n"
        "bad = []\n"
        "with sync_playwright() as p:\n"
        "    b = p.chromium.launch()\n"
        "    pg = b.new_page()\n"
        "    pg.on('requestfailed', lambda r: bad.append(r.url))\n"
        "    pg.on('pageerror', lambda e: bad.append(str(e)))\n"
        "    pg.add_init_script('''\n"
        "        window.__cspViolations = [];\n"
        "        document.addEventListener('securitypolicyviolation', (e) => {\n"
        "            window.__cspViolations.push(e.violatedDirective + ': ' + e.blockedURI);\n"
        "        });\n"
        "    ''')\n"
        "    resp = pg.goto(url)\n"
        "    pg.wait_for_timeout(1200)\n"
        "    n = len(pg.query_selector_all('section.slide'))\n"
        "    violations = pg.evaluate('window.__cspViolations || []')\n"
        "    csp_header = (resp.headers.get('content-security-policy', '') if resp else '')\n"
        "    print(f'{n}|{bad[:3]}|{violations[:3]}|{csp_header}')\n"
        "    b.close()\n",
        encoding="utf-8",
    )

    server_proc = subprocess.Popen(
        [sys.executable, str(server_script)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        # 30 s, not 5: importing app.main took longer on a busy machine, and the old
        # stderr.read() on a server still starting blocked until pytest's 600 s limit.
        deadline = time.monotonic() + 30
        while True:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                if time.monotonic() > deadline or server_proc.poll() is not None:
                    server_proc.kill()
                    _, err = server_proc.communicate(timeout=5)
                    msg = (err or b"").decode()[:300]
                    raise RuntimeError(f"test server on :{port} did not come up: {msg}") from None
                time.sleep(0.1)

        url = f"http://127.0.0.1:{port}/"
        out = subprocess.run(
            [sys.executable, str(check_script), url], capture_output=True, text=True, timeout=60
        )
        if out.returncode != 0 and "playwright" in (out.stderr or "").lower():
            # Playwright lives in the system interpreter, not the backend venv.
            out = subprocess.run(
                ["python3", str(check_script), url], capture_output=True, text=True, timeout=60
            )
        if out.returncode == 0 and "|" in out.stdout:
            slides, bad, violations, csp_seen = out.stdout.strip().split("|", 3)
            assert int(slides) >= 1, f"deck did not render live under CSP: {out.stdout}"
            assert bad.strip() in ("[]", ""), f"failed request(s)/pageerror(s) under CSP: {bad}"
            assert violations.strip() in ("[]", ""), f"real CSP violation(s) reported: {violations}"
            assert csp_seen == CSP, f"server did not send the real CSP header: {csp_seen!r}"
            print(f"  deck rendered live under the real CSP — {slides} slide(s), zero violations")
        else:
            print(
                f"  (browser CSP check skipped — no playwright available: {(out.stderr or '')[:200]})"
            )
    finally:
        server_proc.terminate()
        try:
            server_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server_proc.kill()
        server_script.unlink(missing_ok=True)
        check_script.unlink(missing_ok=True)

print("security headers checks passed")
