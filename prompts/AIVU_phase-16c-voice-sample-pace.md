# AIVU Phase 16c: The voice sample uses the pace you chose

**Model:** Claude Sonnet 5.5 (`/model sonnet`) · **Depends on:** Phase 16b · **Branch:** `phase-16c-voice-sample-pace` · **Worktree:** `../aivu-phase-16c` · **Gate:** auto

In Admin → Speech an admin picks a voice, moves the **Pace** slider, and presses **Hear this voice** to check how it will sound. Today the sample ignores the slider until the setting has been saved, and the premium-voice samples have no pace control at all, so the admin cannot judge a voice at the speed the lessons will use. This phase makes every sample play at the pace the person has chosen on screen, faster or slower.

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, `docs/guides/NARRATION.md`, ADR-0029 (premium voice and audition) in `docs/AIVU_DECISIONS.md`, and the Phase 16b Phase Log entry (the voice filters in the same component).

## Nick's request (verbatim intent, 2026-12-24 06:51 CST)
> Can you make sure that when the Voice is being selected and tested with the Hear This Voice option that the pace that the user selects is applied, whether it's speeding the voice up or slowing it down

1. The pace the user selects must be applied to the voice sample ("Hear this voice" / "Hear a sample").
2. It must work in both directions: speeding the voice up and slowing it down.

## Decisions already made
None needed from Nick; no owner decision and no ADR at planning time. Defaults the phase agent follows (or justifies changing in its own ADR):
- The sample uses the value **currently on screen**, saved or not, so the admin can try a pace before committing it.
- Piper uses its native generation-time rate (`length_scale`, lower is faster); premium voices (OpenRouter, ElevenLabs) use the same post-synthesis tempo change the deck build already uses (`tts._to_mp3(..., speed=)`, ffmpeg `atempo`, 0.5-2.0).

## Goal
Whatever pace the admin has set when they press a sample button is the pace they hear, for every engine that has a sample button, slower or faster, with no need to save first.

## What exists (verified 2026-12-24 06:51 CST; re-check before relying on it)
- `frontend/src/lib/components/SpeechSettings.svelte`: "Hear this voice" (Piper, ~line 135) calls `audition('piper', '', voice)`; the **Pace (lower is faster)** slider `#piper-speed` is bound to `cfg.piper_length_scale` (0.5-1.5). `audition()` posts only `{engine, model, voice}` to `/api/admin/speech/audition`. The OpenRouter and ElevenLabs "Hear a sample" buttons have no pace control.
- `backend/app/routers/speech.py:audition`: `Audition` model has only `engine`, `model`, `voice`. The Piper branch calls `tts.synthesize(...)`, which reaches `tts._piper_segment`, which reads the **saved** value through `premium_voice_settings()["length_scale"]` (`providers/router.py`, from the DB/env). So moving the slider without saving changes nothing in the sample (the bug). The premium branch calls `tts._premium_segment` then `tts._to_mp3(wav, mp3)` with no `speed`, so premium samples are always at natural pace.
- `tts.py:_to_mp3(src, mp3, *, speed)` already applies ffmpeg `atempo` clamped to `MIN_SPEED 0.5` / `MAX_SPEED 2.0`; `schemas.py` `MediaBuild.speed` is validated `ge=0.5, le=2.0`. Deck builds choose their speed in `frontend/src/lib/LessonMedia.svelte` (Speed select, saved as a media preference).
- `admin.py` validates `piper_length_scale` as `ge=0.5, le=2.0`; `config.py` default `0.8`.
- Tests: `backend/tests/test_narration.py::test_the_audition_is_billed_and_obeys_the_cap` fakes the premium lane; the Speech panel has a browser test in `tests/test_a11y.py` (16b voice filters).

## Tasks
1. **Reproduce first.** Add a failing backend test: Piper audition with a `length_scale` of 1.4 versus 0.6 produces clips whose durations differ in the right direction (slower is longer); the unsaved value must not be read from settings.
2. **API.** Extend `Audition` with optional `length_scale` (Piper, `ge=0.5, le=2.0`) and `speed` (premium, `ge=0.5, le=2.0`). Omitted values keep today's behaviour (saved pace; natural pace). Thread `length_scale` into `tts._piper_segment` through an optional argument (default: the saved setting), not a global; keep every other caller unchanged.
3. **Premium samples.** Pass `speed` into the `_to_mp3` call of the premium branch. The billing and cap logic must not change (the audition is still one billed request regardless of speed).
4. **Frontend, Piper.** `audition()` sends the current `cfg.piper_length_scale` for Piper. Make the direction obvious: label the slider ends "Faster" and "Slower" (keep the numeric value), with an accessible name and `aria-valuetext`.
5. **Frontend, premium.** Give the OpenRouter and ElevenLabs sample buttons a **Sample pace** control (default 1.0x, steps 0.75 / 0.9 / 1.0 / 1.1 / 1.25 / 1.5) that is sent as `speed`; one line says it affects only the sample and that the deck's speed is chosen when building (Learn mode). Reuse the existing select styling; no new dependency.
6. **Re-press while playing.** Pressing a sample button again after changing the pace stops the previous clip and plays the new one (the current code already pauses the old `Audio`; keep that and test it).
7. **Docs.** `docs/guides/NARRATION.md` and `docs/guides/USER-GUIDE.md`: samples follow the pace on screen; where deck speed is set. `CHANGELOG.md` under `[Unreleased]` (Fixed).

## Out of scope
Persisting a premium-voice pace as a new setting; changing how decks are built; per-user playback speed in Learn; new voices or filters (16b).

## Tests
- Backend: Piper audition durations follow `length_scale` (0.6 shorter than 1.4); omitted value uses the saved pace; out-of-range values are 422; premium audition with `speed` 1.5 versus 0.75 passes the value to ffmpeg (assert on the `atempo` argument or clip duration) and still records one spend and obeys the cap.
- Browser test in `tests/test_a11y.py`: with the audition endpoint intercepted, moving the Pace slider then pressing "Hear this voice" sends the new `length_scale` without saving; the premium sample control sends `speed`; axe finds no serious violations.
- `PLAYWRIGHT_BROWSERS_PATH=0 make check` green.

## Acceptance criteria
- On a scratch worktree instance (own `.env`, ports and DB; never the live instance), with Piper selected and nothing saved: set Pace to the fast end and press **Hear this voice**, then to the slow end and press it again. The second clip is clearly slower, and the measured durations (ffprobe) differ in the right direction.
- Reloading the page without saving restores the saved pace; saving then makes decks use it (unchanged behaviour).
- With a premium engine and a key (or the fake lane in tests), the sample pace control changes the clip length in the right direction and the sample is still billed once and capped.

## Phase-specific docs
NARRATION and USER-GUIDE as in task 7; CHANGELOG; Phase Log notes the ffprobe durations measured.

Then the standard close-out checklist.
