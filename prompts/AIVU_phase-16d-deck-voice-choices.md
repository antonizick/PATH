# AIVU Phase 16d: Presentations can use the premium voice from Settings

**Model:** Claude Opus 5.5 (`/model opus`) · **Depends on:** Phase 16c · **Branch:** `phase-16d-deck-voice-choices` · **Worktree:** `../aivu-phase-16d` · **Gate:** auto

An admin chooses a narration voice in Admin → Model Router → Narration: a Piper voice or a premium voice (OpenRouter or ElevenLabs). When anyone then builds presentations in Learn → Presentations, the **Voice** list offers only cloned XTTS voices and one Piper voice (the `.env` default, not even the admin's Piper choice). Choosing it sends `piper:<name>`, which skips the Speech lane, so the premium voice is never used. Every pick is also saved per account, so once a Piper voice has been saved, the Settings voice can no longer be reached. This phase makes the presentation Voice list offer the local voices and the premium voices set up in Settings, and makes the Settings voice the default.

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, `docs/guides/NARRATION.md`, ADR-0029 (premium voice: cap, zero retention, Piper fallback), ADR-0041 and **ADR-0042** (this phase's decisions) in `docs/AIVU_DECISIONS.md`, and the Phase Log entries for 16b and 16c (same narration code).

## Nick's request (verbatim intent, 2026-12-24 07:49 CST)
> I've built a curriculum and compiled the lessons. However, when I go to build the presentations, the premier voice that I've selected in the settings is not available on the voice drop-down. Can you please resolve this so that when the user is creating presentations, they can select voices from either the local environment (Piper?) or also use the Premier Voices that were selected on the settings page. The default should be whatever was selected on the settings page

1. The premium voice chosen in Settings must be in the presentation Voice list.
2. The user creating presentations can choose either a local voice (Piper) or the premium voice(s) chosen in Settings.
3. The default is whatever was chosen in Settings.

## Decisions already made
- **ADR-0042** (Nick, 2026-12-24 08:11 CST):
  - **Who:** every user who can build decks sees the premium voice, not only admins. The daily cap (`speech_daily_cap_usd`) and the per-segment Piper fallback (ADR-0029) limit the spend. No new setting.
  - **Default:** the list opens on a new first option, **Settings default (<voice>)**, unless the user has picked something else since this phase shipped. A later pick is still remembered per account. Saved choices from before this phase are reset **once**, so everyone starts on the Settings voice.
  - **Which premium voice:** the client names only the engine (`premium:openrouter` or `premium:elevenlabs`). The model and voice always come from Settings, so a user can never choose an arbitrary billed voice id.

Defaults the phase agent follows (or justifies changing in its own ADR):
- **Settings default** sends `voice: null`. The build then takes the Speech lane (`synthesize(engine="auto")`), so a later change in Settings applies to the next build with no stale preference.
- **Premium options** are listed for each premium engine that is ready (key, model and voice set; for OpenRouter, `preset_ok`), whether or not it is the active lane. Each is labelled with its voice and vendor, e.g. "george (ElevenLabs, premium)". Do not show prices in the menu. One short line under the list says that premium voices use the instance's daily cap and fall back to Piper when it is reached.
- **Piper options:** every *installed* Piper voice (`tts_health()["piper"]["installed"]`). The admin's Piper choice (`speech_voice_piper`, else `settings.piper_voice`) comes first. Uninstalled catalogue voices are not offered here; installing stays an admin action in Settings.
- **XTTS cloned voices** stay as they are.
- **The one-time reset** is an Alembic data migration that sets `users.media_pref_voice = ''` for every row. It is reversible in effect (the user re-picks) and touches no other column.

## Goal
Learn → Presentations → Voice opens on the voice chosen in Settings, and lists the installed Piper voices and every ready premium voice from Settings. Building with any of them narrates the deck with that voice, within the cap.

## What exists (verified 2026-12-24 08:11 CST; re-check before relying on it)
- `frontend/src/lib/LessonMedia.svelte`: the Voice `<select bind:value={voice}>` (~line 509) lists `tts.xtts.references` ("(cloned)") and one option `'piper:' + tts.piper.voice`. There is no default or premium option. `load()` (~line 316) sets `voice` from `prefs.voice`, else from the first XTTS reference. `onVoiceChange()` saves every pick through `PUT /api/learn/media/prefs`. `buildAll`, `buildLesson` and `doRebuild` send `voice: voice || null`. The `TtsHealth` interface omits `selected`, `premium` and `piper.installed`, which the backend already returns.
- `backend/app/tts.py:tts_health()` returns `selected` (engine and voice from `resolve_speech()`), `piper` (`voice` = **`settings.piper_voice` from `.env`, not the admin's `speech_voice_piper`**, `installed`), `xtts`, `polly` and `premium` (`_premium_health(engine)`, which reports `ready` only for the *active* lane). No voice names or keys are exposed beyond that; keep keys out.
- `backend/app/tts.py:synthesize(voice=…)`: `piper:<name>` forces Piper, `polly:<id>` forces Polly, any other string is treated as an XTTS reference, and `None` with `engine="auto"` follows the lane (premium included). **There is no voice token that selects a premium engine.** `_premium_plan(engine)` resolves model, voice and key from `premium_voice_settings()` (`providers/router.py`).
- `backend/app/tts.py:_piper_model(voice)` builds `piper_voices_dir() / f"{voice}.onnx"` from the request's `piper:<name>`. **Today a client-supplied name is never checked** against the installed list (a `../` in the name escapes the voices directory for the existence check and the Piper load). The new validation closes this.
- `backend/app/schemas.py`: `CompileRequest.voice` and `MediaBuildRequest.voice` are free `str | None` ("XTTS reference, or piper:<model>"). `backend/app/routers/lesson_media.py`: the build routes (~lines 273, 319) pass `req.voice` to `deck_build.run_media_build` and from there to `synthesize(voice=…)` (`deck_build.py:273`). The routes use `get_current_user` plus `require_budget`, so they are not admin-only. `_prefs()` and `save_media_prefs()` read and write `users.media_pref_voice` (`models.py:155`, a plain string). `routers/learn.py:615,656` passes the compile request's voice the same way.
- `deck_build.py:296` stores `manifest["voice"]` (the voice actually used, e.g. `elevenlabs:<model>/<voice>` or `mixed: …`) on the asset. The deck list shows it.
- Admin side: `frontend/src/lib/components/SpeechSettings.svelte` and `backend/app/routers/speech.py` (admin-only) choose `provider_speech`, `speech_voice_*` and `speech_model_*`. Nothing there changes in this phase.
- Tests: `backend/tests/test_narration.py` (premium fake lane, cap, fallback), `backend/tests/test_deck_browser.py`, `backend/tests/checks/test_media_rebuild.py`, `tests/test_a11y.py`.

## Tasks
1. **Reproduce first.** Add a failing backend test: with the lane set to a ready premium engine (the fake premium transport from `test_narration.py`), a build requested with the voice the current UI sends (`piper:<default>`) narrates with Piper. Then show that the new `premium:<engine>` token and `null` both narrate with the premium engine.
2. **Voice token and validation (trust boundary).** One function, e.g. `tts.deck_voice_choices()`, returns the allowed values, and the build and compile routes validate `voice` against them (422 otherwise; `null` is always allowed). Allowed values: `piper:<installed name>`, XTTS references from `xtts_references()`, `premium:<engine>` for a ready premium engine, and `polly:<id>` only if the Polly lane is active (today's behaviour). This also closes the unchecked `piper:<name>` path. `synthesize()` accepts `premium:<engine>`, forces that engine, and resolves model and voice from Settings through `_premium_plan`. The cap, billing, zero-retention routing and per-segment Piper fallback stay exactly as they are. A premium engine that is not ready at build time falls back to Piper with the existing `reason`. Keep the validation in the router or schema layer. Never trust a voice id from the client for a billed call.
3. **Choices in the media payload.** `GET /api/learn/{id}/media` gains a `voices` list: `[{value, label, group: "settings"|"piper"|"premium"|"cloned"}]`, with the Settings default first. Its label names the lane's actual voice, e.g. "Settings default (george, ElevenLabs)" or "Settings default (en_GB-cori-medium, Piper)". Each premium engine's readiness is computed independently of the active lane. No key, price or cap value goes in this list.
4. **Fix the Piper default label.** Where `tts_health()` or the new choices name "the" Piper voice, use the admin's `speech_voice_piper` (else `settings.piper_voice`), so the Settings default and the list agree with Admin → Narration.
5. **Frontend.** `LessonMedia.svelte` renders `voices` with `<optgroup>`s (Settings, Piper, Premium, Cloned). The Settings default has value `''`, and the build already sends `voice || null`. A saved pref that is no longer offered (voice uninstalled, premium key removed) falls back to the Settings default without error. Add the one-line cap note when a premium option exists. Keep the select's accessible label. Update the `TtsHealth` and `MediaPrefs` types.
6. **One-time reset.** An Alembic migration (follow the Phase 03 conventions in `backend/alembic/`) sets `media_pref_voice = ''` for all users. Its downgrade is a no-op; say so in the migration. Test that a pre-existing `piper:…` pref reads back as `''` after upgrade.
7. **Docs.** `docs/guides/USER-GUIDE.md`: the slide decks paragraph and line 79 ("The narration voice is chosen by the admin…") now say that the Voice list starts on the Settings voice and offers installed Piper voices and the premium voice(s) set up by the admin, within the daily cap. `docs/guides/NARRATION.md`: the same, plus that learners can use the premium voice (ADR-0042). `docs/AIVU_ARCHITECTURE.md` if it describes the voice override. `CHANGELOG.md` under `[Unreleased]` (Fixed, plus Security for the path validation). `SECURITY.md` only if it lists input validation for media builds.

## Out of scope
New admin settings or per-user permissions for premium voices; choosing an arbitrary premium voice id or model outside Settings; installing Piper voices from Learn; showing prices or remaining cap in Learn; marking decks stale when the voice changes; Polly or XTTS behaviour beyond keeping it working.

## Tests
- Backend (`test_narration.py` or a new `test_deck_voices.py`): `premium:<engine>` and `null` narrate with the premium fake lane, and each records spend and obeys the cap. `piper:<installed>` narrates with Piper. `piper:../x`, `piper:<not installed>`, `premium:<not ready>`, `premium:bogus` and an arbitrary string are 422 on both build routes and the compile route. The `voices` list orders the Settings default first, includes both premium engines when both are ready and only the ready ones otherwise, and contains no key, price or cap value. A Piper default label follows `speech_voice_piper`.
- Migration test: a `piper:…` pref becomes `''`; other user columns are unchanged.
- Browser test (`tests/test_a11y.py` or `test_deck_browser.py`): with the media endpoint stubbed to a ready ElevenLabs lane, the Voice list opens on "Settings default (…)", shows Piper and Premium groups, and a build with the default sends `voice: null` while one with the premium option sends `premium:elevenlabs`. axe finds no serious violations.
- `PLAYWRIGHT_BROWSERS_PATH=0 make check` green.

## Acceptance criteria
- On a scratch worktree instance (own `.env`, ports and database; never the live instance or `path_pgdata`), with Admin → Narration set to a premium engine (the fake transport if owner question 8 still gives no real key), open Learn → Presentations. The Voice list opens on **Settings default (<that voice>)** and also lists the installed Piper voices and the premium voice. Building a deck with the default records the premium voice on the asset (`elevenlabs:…` or `openrouter:…`) and one spend row per segment.
- Pick a Piper voice and reload: the pick is remembered, and a deck built with it says `piper:<name>`. Switch back to the Settings default: the next build follows Settings again.
- A user who had a saved `piper:…` pick before the upgrade lands on the Settings default after it.
- A non-admin user sees the same list, and their premium build is subject to the same daily cap (a cap of $0 makes it fall back to Piper, with the reason shown as today).
- A crafted request with `voice: "piper:../../etc/x"` is 422.

## Phase-specific docs
USER-GUIDE, NARRATION, ARCHITECTURE (if affected), CHANGELOG and, if relevant, SECURITY, as in task 7. Record the token and validation as an ADR only if you deviate from ADR-0042. The live instance's prefs reset happens when Nick next updates it through `deploy.sh`/`manage.sh update` (Alembic). Say so in the Phase Log. Do not run the migration against `path_pgdata` yourself.

Then the standard close-out checklist.
