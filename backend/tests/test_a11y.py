"""Themes and accessibility, in a real browser (Phase 13, ADR-0035).

The built frontend (``frontend/build``) is served by ``node`` and driven by Playwright's
Chromium with every ``/api`` call answered from canned data, so the test needs no database,
no model and no network. For each main page, in dark, light and Visibility Boost:

* axe-core (WCAG 2.2 A/AA rules, including colour contrast) reports **no serious or critical
  violations**;
* a screenshot is written to ``$AIVU_SCREENSHOT_DIR`` (default: the pytest tmp dir) for the
  owner's review.

It also proves that a saved choice survives a reload and is applied before first paint, and
that the dialog helper traps focus. A missing build, node or Chromium **fails** (never skips),
like the deck test.

Run ``cd frontend && npm ci && npm run build`` first (``make check`` does).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
AXE = FRONTEND / "node_modules" / "axe-core" / "axe.min.js"

PAGES = [
    "/login",
    "/",
    "/dashboard",
    "/designer",
    "/sources",
    "/learn",
    "/tests",
    "/review",
    "/professor",
    "/settings",
    "/admin",
    "/onboarding",
]
LOOKS = {
    "dark": {"theme": "dark", "boost": False},
    "light": {"theme": "light", "boost": False},
    "dark-boost": {"theme": "dark", "boost": True},
    "light-boost": {"theme": "light", "boost": True},
}

ME = {
    "id": 1,
    "email": "admin@example.com",
    "display_name": "Ada",
    "role": "admin",
    "learning_profile": {"goals": "x"},
    "ui_prefs": {},
    "storage_quota_mb": 8192,
    "mfa_enabled": False,
    "is_active": True,
}
CURRICULUM = {
    "id": 1,
    "title": "How Memory Works",
    "subject": "Psychology",
    "description": "Learning that sticks",
    "status": "ready",
    "lesson_count": 3,
    "created_at": "2026-12-22T10:00:00",
}


def _canned(path: str, method: str):
    if path == "/api/auth/me" or path == "/api/users/me":
        return ME
    if path.startswith("/api/users/me/prefs"):
        return ME
    if path == "/api/curricula":
        return [CURRICULUM]
    if path == "/api/curricula/storage/stats":
        return {
            "total_used_bytes": 1_000_000,
            "total_quota_bytes": 8_000_000_000,
            "percent_used": 1,
            "curricula": [],
            "documents_bytes": 400_000,
        }
    if path == "/api/admin/setup-status":
        return {"ready": True, "problems": []}
    if path in ("/api/tests/stats", "/api/srs/stats"):
        return {}
    if path.startswith("/api/admin/banner") or path.startswith("/api/banner"):
        return {"enabled": False, "html_content": ""}
    if path.startswith("/api/popup") or "new-user-popup" in path:
        return None
    return []


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    node = shutil.which("node")
    assert node, "node is not installed (deps.sh installs it)"
    assert (
        FRONTEND / "build" / "index.js"
    ).exists(), "run `cd frontend && npm ci && npm run build` first"
    assert AXE.exists(), "run `cd frontend && npm ci` (axe-core is a devDependency)"
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {
        **os.environ,
        "HOST": "127.0.0.1",
        "PORT": str(port),
        "ORIGIN": f"http://127.0.0.1:{port}",
    }
    env.pop("API_PROXY_TARGET", None)
    proc = subprocess.Popen(
        [node, "build/index.js"],
        cwd=FRONTEND,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise AssertionError("the frontend server did not start")
        yield f"http://127.0.0.1:{port}"
    finally:
        proc.terminate()
        proc.wait(10)


@pytest.fixture(scope="module")
def browser() -> Iterator[object]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def _open(browser, site: str, look: dict, signed_in: bool = True):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()

    def answer(route):
        req = route.request
        path = req.url.split(site, 1)[-1].split("?")[0]
        body = _canned(path, req.method)
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    page.route("**/api/**", answer)
    page.route("**/media/**", lambda r: r.fulfill(status=404, body=""))
    init = f"if (!localStorage.getItem('path-ui-prefs')) localStorage.setItem('path-ui-prefs', {json.dumps(json.dumps(look))});"
    if signed_in:
        init += "localStorage.setItem('path_token', 'test-token');"
    page.add_init_script(init)
    return ctx, page


def _axe(page) -> list[dict]:
    page.add_script_tag(path=str(AXE))
    result = page.evaluate(
        "axe.run(document, {runOnly: {type: 'tag', values: ['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}})"
    )
    return [v for v in result["violations"] if v["impact"] in ("serious", "critical")]


@pytest.mark.parametrize("look_name", list(LOOKS))
@pytest.mark.parametrize("path", PAGES)
def test_no_serious_axe_violations_and_a_screenshot(
    browser, site: str, path: str, look_name: str, tmp_path_factory: pytest.TempPathFactory
) -> None:
    shots = Path(os.environ.get("AIVU_SCREENSHOT_DIR") or tmp_path_factory.getbasetemp() / "shots")
    shots.mkdir(parents=True, exist_ok=True)
    ctx, page = _open(browser, site, LOOKS[look_name], signed_in=path != "/login")
    try:
        page.goto(site + path, wait_until="networkidle")
        page.wait_for_timeout(300)
        root = page.evaluate(
            "[document.documentElement.dataset.theme, document.documentElement.dataset.boost]"
        )
        assert root == [LOOKS[look_name]["theme"], "on" if LOOKS[look_name]["boost"] else "off"]
        page.screenshot(path=str(shots / f"{look_name}{path.replace('/', '_') or '_home'}.png"))
        bad = _axe(page)
        assert not bad, "\n".join(
            f"{v['id']} ({v['impact']}): {v['help']} — {[n['target'] for n in v['nodes'][:3]]}"
            for v in bad
        )
    finally:
        ctx.close()


def test_system_theme_follows_the_operating_system(browser, site: str) -> None:
    for scheme, want in (("light", "light"), ("dark", "dark")):
        ctx = browser.new_context(color_scheme=scheme)
        page = ctx.new_page()
        page.route(
            "**/api/**",
            lambda r: r.fulfill(status=200, content_type="application/json", body="null"),
        )
        page.add_init_script(
            'localStorage.setItem(\'path-ui-prefs\', \'{"theme":"system","boost":false}\');'
        )
        page.goto(site + "/login", wait_until="networkidle")
        assert page.evaluate("document.documentElement.dataset.theme") == want
        ctx.close()


def test_the_toggle_saves_the_choice_and_it_survives_a_reload(browser, site: str) -> None:
    ctx, page = _open(browser, site, {"theme": "dark", "boost": False})
    saved: list[dict] = []

    def answer(route):
        req = route.request
        if req.method == "PUT" and req.url.endswith("/api/users/me/prefs"):
            saved.append(json.loads(req.post_data))
        route.fulfill(status=200, content_type="application/json", body=json.dumps(ME))

    page.route("**/api/users/me/prefs", answer)
    try:
        page.goto(site + "/settings", wait_until="networkidle")
        page.get_by_role("button", name="Appearance").click()
        page.get_by_label("Light").check()
        page.get_by_label("Visibility Boost").check()
        assert page.evaluate(
            "[document.documentElement.dataset.theme, document.documentElement.dataset.boost]"
        ) == [
            "light",
            "on",
        ]
        assert saved[-1] == {"theme": "light", "boost": True}
        page.reload(wait_until="networkidle")
        assert page.evaluate(
            "[document.documentElement.dataset.theme, document.documentElement.dataset.boost]"
        ) == [
            "light",
            "on",
        ]
    finally:
        ctx.close()


def test_an_account_choice_overrides_this_browsers(browser, site: str) -> None:
    """Signing in on a new browser applies what the account saved (ui_prefs from /auth/me)."""
    ctx, page = _open(browser, site, {"theme": "dark", "boost": False})

    def answer(route):
        me = {**ME, "ui_prefs": {"theme": "light", "boost": True}}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(me))

    page.route("**/api/auth/me", answer)
    try:
        page.goto(site + "/", wait_until="networkidle")
        assert page.evaluate(
            "[document.documentElement.dataset.theme, document.documentElement.dataset.boost]"
        ) == [
            "light",
            "on",
        ]
    finally:
        ctx.close()


def test_keyboard_reaches_the_skip_link_first_and_the_main_landmark(browser, site: str) -> None:
    ctx, page = _open(browser, site, LOOKS["dark"])
    try:
        page.goto(site + "/", wait_until="networkidle")
        page.keyboard.press("Tab")
        assert page.evaluate("document.activeElement.textContent.trim()") == "Skip to main content"
        page.keyboard.press("Enter")
        assert page.evaluate("document.activeElement.id") == "main"
    finally:
        ctx.close()


def test_a_signed_out_visitor_can_use_the_password_reset_link(browser, site: str) -> None:
    """The link from `manage.sh user reset-password` opens a form, not the sign-in page.

    The layout's sign-in guard once sent every page but /login and the MFA pages to /login,
    so the reset form showed for a moment and then vanished. Other pages still redirect.
    """
    ctx = browser.new_context()
    page = ctx.new_page()
    page.route(
        "**/api/**",
        lambda r: r.fulfill(status=401, content_type="application/json", body='{"detail":"x"}'),
    )
    try:
        page.goto(site + "/reset-password?token=abc", wait_until="networkidle")
        page.wait_for_timeout(500)
        assert page.url.endswith("/reset-password?token=abc")
        assert page.locator("#new").is_visible()
        page.goto(site + "/dashboard", wait_until="networkidle")
        page.wait_for_url("**/login")
    finally:
        ctx.close()


LEARNER = {**ME, "id": 2, "email": "learner@example.com", "display_name": "Lee", "role": "user",
           "ai_curriculum_builds_limit": None, "storage_quota_mb": None, "created_at": "2026-12-22T10:00:00",
           "updated_at": "2026-12-22T10:00:00"}  # fmt: skip


def test_the_change_email_dialog_is_accessible_and_reports_errors(browser, site: str) -> None:
    """Admin → Users ✎ (Phase 16a): labelled dialog, no serious axe findings, a 409 is shown
    inline, and a saved change updates the row in place."""
    ctx, page = _open(browser, site, LOOKS["dark"])
    state = {"put": 0}

    def users(route):
        if route.request.method == "PUT":
            state["put"] += 1
            if state["put"] == 1:
                return route.fulfill(status=409, content_type="application/json",
                                     body='{"detail":"That email is already used by another account"}')  # fmt: skip
            new = json.loads(route.request.post_data)["email"]
            body = {"user": {**LEARNER, "email": new}, "changed": True, "self_changed": False,
                    "contact_note": None}  # fmt: skip
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
        route.fulfill(status=200, content_type="application/json", body=json.dumps([ME, LEARNER]))

    page.route(re.compile(r".*/api/admin/users(/.*)?(\?.*)?$"), users)
    try:
        page.goto(site + "/admin", wait_until="networkidle")
        page.get_by_role("button", name="Change email of learner@example.com").click()
        dlg = page.get_by_role("dialog", name="Change email")
        assert dlg.is_visible()
        bad = _axe(page)
        assert not bad, [(v["id"], [n["target"] for n in v["nodes"][:3]]) for v in bad]
        field = dlg.get_by_label("New email address")
        field.fill("taken@example.com")
        dlg.get_by_role("button", name="Save").click()
        assert (
            dlg.get_by_role("alert").inner_text() == "That email is already used by another account"
        )
        field.fill("lee@example.com")
        dlg.get_by_role("button", name="Save").click()
        dlg.wait_for(state="detached")
        assert page.get_by_role("cell", name="lee@example.com", exact=True).is_visible()
    finally:
        ctx.close()


def test_an_ended_session_returns_to_sign_in(browser, site: str) -> None:
    """When the server stops accepting the token (an admin changed this account's email,
    ADR-0040), the next action lands on /login instead of failing in place; a public page
    with a stale token stays put."""
    ctx, page = _open(browser, site, LOOKS["dark"])
    ended = {"on": False}

    def answer(route):
        if ended["on"]:
            return route.fulfill(status=401, content_type="application/json", body='{"detail":"x"}')
        path = route.request.url.split(site, 1)[-1].split("?")[0]
        route.fulfill(
            status=200, content_type="application/json", body=json.dumps(_canned(path, "GET"))
        )

    page.route("**/api/**", answer)
    try:
        page.goto(site + "/dashboard", wait_until="networkidle")
        ended["on"] = True
        page.get_by_role("link", name="Learn").first.click()
        page.wait_for_url("**/login")
        assert page.evaluate("localStorage.getItem('path_token')") is None
        page.evaluate("localStorage.setItem('path_token', 'stale')")
        page.goto(site + "/reset-password?token=abc", wait_until="networkidle")
        page.wait_for_timeout(500)
        assert page.url.endswith("/reset-password?token=abc")
    finally:
        ctx.close()


def test_premium_voice_filters_narrow_the_list_and_are_accessible(browser, site: str) -> None:
    """Admin → Model Router → Narration (Phase 16b): Kokoro's 54 voices filtered to British
    women leave only the bf_* voices, the count line follows, the Recommended shortlist and
    the unlabelled toggle work, and axe finds nothing serious."""
    from app import premium_voice as pv
    from app.routers import speech

    kokoro_voices = (
        [f"bf_{n}" for n in ("alice", "emma", "isabella", "lily")]
        + [f"bm_{n}" for n in ("daniel", "fable", "george", "lewis")]
        + [f"af_{n}" for n in ("alloy", "bella", "heart", "sky")]
        + [f"am_{n}" for n in ("adam", "echo")]
        + ["zf_xiaobei", "mystery"]
    )
    model = pv.SpeechModel("hexgrad/kokoro-82m", "Kokoro 82M", kokoro_voices, [], 0.000004)
    view = speech._model_view(model)
    view["voice_info"][0]["recommended"] = True  # the shortlist renders from the API's flag
    cfg = {"provider_speech": "openrouter", "speech_model_openrouter": model.id,
           "speech_voice_openrouter": "bf_alice", "provider_professor": "ollama",
           "provider_fast": "ollama", "provider_embed": "fastembed", "model_professor": "",
           "model_fast": "", "model_embed": "", "fastembed_model": "",
           **{f"{p}_model_{lane}": "" for p in ("bedrock", "openai_compat")
              for lane in ("professor", "fast", "embed")}}  # fmt: skip
    ctx, page = _open(browser, site, LOOKS["dark"])

    def api(route):
        path = route.request.url.split("/api", 1)[1].split("?")[0]
        body = {
            "/admin/model-router": cfg,
            "/admin/speech/info": {
                "piper": {"voices": [], "default": "x"},
                "privacy": {},
                "engine_text": {},
                "premium": {"openrouter_key_set": True, "openrouter_preset_ok": True},
            },  # fmt: skip
            "/admin/speech/openrouter-models": {"models": [view]},
            "/admin/model-router/embed-picks": {"picks": [], "switch_note": ""},
        }.get(path)
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(body if body is not None else _canned("/api" + path, "GET")))  # fmt: skip

    page.route(re.compile(r".*/api/admin/(model-router|speech)(/.*)?(\?.*)?$"), api)
    try:
        page.goto(site + "/admin", wait_until="networkidle")
        page.get_by_role("button", name="Model Router").click()
        count = page.locator("#or-voice-count")
        count.wait_for()
        assert "of 16 voices" in count.inner_text()
        assert page.get_by_role("group", name="Recommended").is_visible()
        page.get_by_label("Gender").select_option("female")
        page.get_by_label("Accent").select_option(label="British (4)")
        assert count.inner_text().strip() == "Showing 4 of 16 voices"
        opts = page.locator("#or-voice-list option").all_inner_texts()
        assert len(opts) == 4 and all(o.startswith("bf_") for o in opts), opts
        page.get_by_label("Gender").select_option("any")
        page.get_by_label("Accent").select_option("any")
        page.get_by_label("Language").select_option(label="zh")
        assert "Showing 1 of" in count.inner_text()
        page.get_by_label("Language").select_option(label="Any")
        assert "Showing 15 of 16" in count.inner_text()  # the unlabelled one is behind the toggle
        page.get_by_label("Show voices without labels").check()
        assert "Showing 16 of 16" in count.inner_text()
        bad = _axe(page)
        assert not bad, [(v["id"], [n["target"] for n in v["nodes"][:3]]) for v in bad]
    finally:
        ctx.close()


def test_the_voice_samples_send_the_pace_on_screen_without_saving(browser, site: str) -> None:
    """Admin → Model Router → Narration (Phase 16c): moving the Piper Pace slider then
    "Hear this voice" sends that `length_scale` (nothing saved); the premium sample pace
    sends `speed`; the slider ends are labelled; axe finds nothing serious."""
    from app import premium_voice as pv
    from app.routers import speech

    model = pv.SpeechModel("hexgrad/kokoro-82m", "Kokoro 82M", ["bf_alice", "bm_daniel"], [], 4e-6)
    cfg = {"provider_speech": "openrouter", "speech_model_openrouter": model.id,
           "speech_voice_openrouter": "bf_alice", "speech_voice_piper": "en_GB-cori-medium",
           "piper_length_scale": 0.8, "provider_professor": "ollama",
           "provider_fast": "ollama", "provider_embed": "fastembed", "model_professor": "",
           "model_fast": "", "model_embed": "", "fastembed_model": "",
           **{f"{p}_model_{lane}": "" for p in ("bedrock", "openai_compat")
              for lane in ("professor", "fast", "embed")}}  # fmt: skip
    sent: list[dict] = []
    saved: list[str] = []
    ctx, page = _open(browser, site, LOOKS["dark"])

    def api(route):
        req = route.request
        path = req.url.split("/api", 1)[1].split("?")[0]
        if path == "/admin/speech/audition":
            sent.append(json.loads(req.post_data))
            return route.fulfill(status=400, content_type="application/json",
                                 body=json.dumps({"detail": "stub"}))  # fmt: skip
        if req.method != "GET":
            saved.append(path)
        body = {
            "/admin/model-router": cfg,
            "/admin/speech/info": {
                "piper": {"voices": [], "default": "x"},
                "privacy": {},
                "engine_text": {},
                "premium": {"openrouter_key_set": True, "openrouter_preset_ok": True},
            },  # fmt: skip
            "/admin/speech/openrouter-models": {"models": [speech._model_view(model)]},
            "/admin/model-router/embed-picks": {"picks": [], "switch_note": ""},
        }.get(path)
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(body if body is not None else _canned("/api" + path, "GET")))  # fmt: skip

    page.route(re.compile(r".*/api/admin/(model-router|speech)(/.*)?(\?.*)?$"), api)
    try:
        page.goto(site + "/admin", wait_until="networkidle")
        page.get_by_role("button", name="Model Router").click()
        slider = page.locator("#piper-speed")
        slider.wait_for()
        assert page.get_by_text("Faster", exact=True).first.is_visible()
        assert page.get_by_text("Slower", exact=True).first.is_visible()
        page.get_by_label("Sample pace").wait_for()
        bad = _axe(page)
        assert not bad, [
            (v["id"], [n["html"][:200] + n["any"][0]["message"] for n in v["nodes"][:3]])
            for v in bad
        ]
        slider.fill("1.4")
        assert "slower" in slider.get_attribute("aria-valuetext")
        page.get_by_role("button", name="Hear this voice").click()
        slider.fill("0.6")
        page.get_by_role("button", name="Hear this voice").click()
        page.get_by_label("Sample pace").select_option(label="1.5x (faster)")
        page.get_by_role("button", name="Hear a sample").click()
        page.get_by_label("Sample pace").select_option(label="0.75x (slower)")
        page.get_by_role("button", name="Hear a sample").click()
        page.wait_for_timeout(300)
        assert [s.get("length_scale") for s in sent if s["engine"] == "piper"] == [1.4, 0.6]
        assert [s.get("speed") for s in sent if s["engine"] == "openrouter"] == [1.5, 0.75]
        assert not saved, saved
    finally:
        ctx.close()


def test_the_deck_voice_list_opens_on_settings_and_sends_engine_tokens(browser, site: str) -> None:
    """Learn → Presentations (Phase 16d, ADR-0042): with a ready ElevenLabs lane the Voice
    list opens on "Settings default (…)", groups Piper and Premium voices, a build with the
    default sends `voice: null` and one with the premium voice `premium:elevenlabs`; a saved
    voice that is no longer offered falls back to the default; axe finds nothing serious."""
    voices = [
        {"value": "", "label": "Settings default (george, ElevenLabs)", "group": "settings"},
        {"value": "piper:en_GB-cori-medium", "label": "en_GB-cori-medium", "group": "piper"},
        {"value": "piper:en_US-lessac-medium", "label": "en_US-lessac-medium", "group": "piper"},
        {
            "value": "premium:elevenlabs",
            "label": "george (ElevenLabs, premium)",
            "group": "premium",
        },
    ]
    manifest = {
        "curriculum_id": 1,
        "assets": [],
        "tts": {
            "xtts": {"available": False, "url": "", "references": []},
            "piper": {
                "available": True,
                "voice": "en_GB-cori-medium",
                "voices_dir": "",
                "installed": ["en_GB-cori-medium", "en_US-lessac-medium"],
            },
            "ffmpeg": True,
        },  # fmt: skip
        "quota": {},
        "prefs": {
            "voice": "piper:en_US-amy-medium",
            "speed": None,
            "theme": "",
            "theme_overrides": {},
            "detail_level": "",
        },  # fmt: skip  # since uninstalled
        "voices": voices,
    }
    nav = {"curriculum_id": 1, "title": "How Memory Works", "modules": [
        {"title": "M1", "lessons": [{"module_idx": 0, "lesson_idx": 0, "title": "L1",
                                     "status": "ready", "completed": False}]}]}  # fmt: skip
    idle = {"curriculum_id": 1, "running": False, "total": 0, "built": 0, "skipped": 0,
            "failed": 0, "lessons": []}  # fmt: skip
    builds: list = []
    ctx, page = _open(browser, site, LOOKS["dark"])

    def api(route):
        req = route.request
        path = req.url.split("/api", 1)[1].split("?")[0]
        if path == "/learn/1/media/build":
            builds.append(json.loads(req.post_data)["voice"])
            body = idle
        else:
            body = {
                "/learn/1": nav,
                "/learn/1/media": manifest,
                "/learn/1/media/status": idle,
                "/learn/media/themes": {"themes": [], "default": "", "tunable": []},
                "/learn/media/prefs": manifest["prefs"],
            }.get(path, [])
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    page.route(re.compile(r".*/api/learn/.*"), api)
    try:
        page.goto(site + "/learn?curriculum=1", wait_until="networkidle")
        page.get_by_role("button", name=re.compile("Presentations")).first.click()
        select = page.get_by_role("combobox", name=re.compile(r"^Voice"))
        select.wait_for()
        assert select.input_value() == ""  # the saved voice is gone: back to the default
        labels = [o.strip() for o in select.locator("option").all_inner_texts()]
        assert labels[0] == "Settings default (george, ElevenLabs)"
        groups = select.locator("optgroup").evaluate_all("gs => gs.map(g => g.label)")
        assert groups == ["Piper (on this server)", "Premium"]
        assert page.get_by_text("daily spending limit").is_visible()
        bad = _axe(page)
        assert not bad, [
            (v["id"], [n["html"][:200] + n["any"][0]["message"] for n in v["nodes"][:3]])
            for v in bad
        ]
        page.get_by_role("button", name="Build presentations").click()
        page.wait_for_timeout(300)
        select.select_option("premium:elevenlabs")
        page.get_by_role("button", name="Build presentations").click()
        page.wait_for_timeout(300)
        assert builds == [None, "premium:elevenlabs"]
    finally:
        ctx.close()
