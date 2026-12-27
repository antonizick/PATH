# PATH — Lesson Media Plan (Narrated Web-Slides + Video)

> After a curriculum is compiled, the student can have PATH build a **narrated
> web-slide presentation** and/or a **narrated video** for each lesson —
> launchable from the Learn screen, deep enough that the narration genuinely
> teaches the whole lesson.
>
> **Status:** approved 2026-07-28, slides-first. **Phases 0-4, 6, 6.5 and ZIP export
> complete** — decks build end to end, launch from the Learn screen, and export as
> self-contained ZIPs. Nick tested and accepted the decks 2026-07-29.
> **Phase 7 (speech lane + bundled engines) complete 2026-07-29 — narration is now
> admin-routed and PATH carries its own TTS.**
> **Phase 9 (deck imagery) complete 2026-07-30 — generated decks carry distinct
> CC-licensed photographs, on by default, degrading to text layouts when the box
> is offline.** Only Phase 5 (video) remains.
> Deployment work is tracked separately in `DEPLOYMENT_PLAN.md`.
> **Doc location:** `/home/nick/dev/lucent/idea/PATH/LESSON_MEDIA_PLAN.md`
> **Companion:** `LEARN_MODE_PLAN.md` (built the lesson corpus this consumes).

---

## 0. Two layers — same split as LEARN_MODE_PLAN

| Layer | When | Who runs it |
|-------|------|-------------|
| **Build-time** | Now, constructing this feature | **Claude Code** (Opus/Sonnet/Haiku per phase table). Authors the deck template and the pipeline. Scaffolding — discarded once built. |
| **Run-time** | Every student-triggered deck/video build | **Whatever the Admin model router is configured for** — Ollama *or* Bedrock, per role. Plus local TTS (XTTS/Piper). |

**Important correction to the first framing of this feature:** Claude *is*
reachable at PATH runtime — via Bedrock, which is the configured default
(`us.anthropic.claude-sonnet-5` / `claude-haiku-4-5`). What is **not** available
at runtime is Claude Code *the agent* — no skills, no filesystem, no tool loop.
The caller is a FastAPI background job.

That is why the `web-slide-presentation` skill cannot be invoked per lesson. The
skill is Claude hand-authoring HTML. What we build instead:

```
frozen HTML/CSS/JS template  ×  LLM-authored JSON spec  =  deck
   (authored once, by me)       (per lesson, at runtime)
```

Deterministic renderer, LLM content. Exactly the split PATH already uses for
curricula (`<CURRICULUM>` contract → structured tree) and lessons (RAG →
markdown body).

---

## 1. What already exists (verified in-tree, 2026-07-28)

Strong foundation. This feature slots beside it rather than reworking it.

| Piece | Where | Reused for |
|-------|-------|-----------|
| Compiled lesson bodies (markdown + citations, `version`, `edited`) | `models.py:400` `Lesson` | Source content for every deck |
| Cancellable batch background job + lesson-by-lesson poll status | `routers/learn.py` `_run_compile_background`, `CompileStatus`, `_compile_lock`, `compile_active()` | Media build job — same pattern, same UX |
| Per-role provider router (ollama\|bedrock), DB-persisted, cache-invalidated on admin edit | `providers/router.py`, `models.py:290` `ModelConfig` | Spec generation — **zero new plumbing** |
| Tolerant LLM JSON extraction (`extract_json`, `strip_reasoning`, `extract_tagged`) | `llm_parse.py` | Parsing the slide spec |
| Static media mount | `main.py:96` `app.mount("/media", …)`, `learn.py:72` `MEDIA_ROOT` | Serving decks + audio + MP4 |
| Media GC by reference-scan | `learn.py:80` `gc_media_files()` | Extended to sweep orphaned deck dirs |
| Hand-rolled idempotent migrations | `migrations.py` `run_migrations()` | `lesson_assets` table |
| In-memory job store | `jobs.py` `JobStore` | Single-lesson async builds |

Host tooling, all verified present:

- `ffmpeg` at `/usr/bin/ffmpeg` with `libx264`, `libmp3lame`, `aac`, `libopus`
- Playwright + Chromium at `~/.cache/ms-playwright/chromium-1223`
  (installed for system python3.10; **not yet in `backend/.venv`** — Phase 5 adds it)
- `narrate.py` reference implementation of XTTS-primary/Piper-fallback:
  `/home/nick/dev/lucent/idea/Presentation/scripts/narrate.py`
- ChessLoop gold-standard deck: `presentation/chessloop/index.html` (735 lines,
  scroll-snap, `IntersectionObserver` audio sync, `audio/slide.NN.mp3` naming,
  2.2 MB of audio for the whole deck)
- Skill template + hard requirements: `~/.claude/skills/web-slide-presentation/`

**Not present / must be added:** any deck template in PATH, any TTS client in
PATH, `playwright` in the backend venv, the `lesson_assets` table.

**XTTS on `:8300`** was down when this plan was written; started 2026-07-28 and
verified (model on CUDA, 3 reference voices, 164-174 wpm). Piper is the
per-segment fallback and is proven under a real XTTS 503.

---

## 2. Deliverable — what the student actually gets

**Narrated web-slides.** Scroll-snap `index.html`, one `<section class="slide">`
per slide, narration audio auto-playing per slide as it enters view, prev/next +
keyboard + click-anywhere nav, auto-advance toggle, mobile-sized nav buttons.
Opens in a new browser tab from the Learn nav. Nothing to install, no download.
The ChessLoop hard requirements (skill SKILL.md §"Hard requirements") are the
acceptance criteria for the template.

**Video.** The same deck, rendered to MP4 — for offline/phone/TV viewing. Built
*from* the deck, not independently (see §7).

**Both are per-lesson**, deliberately. Bite-sized: a lesson is 10–15 minutes of
narration, which is the right unit for both attention and rebuild cost.

---

## 3. Data model

New table. One row per (lesson, kind) — `UNIQUE (lesson_id, kind)`.

```
lesson_assets  id
               lesson_id        FK lessons(id) ON DELETE CASCADE, indexed
               curriculum_id    FK curricula(id) ON DELETE CASCADE, indexed
                                # denormalized so curriculum-level list/build/delete
                                # is one query — no join through lessons
               kind             'slides' | 'video'
               status           pending|building|ready|failed|stale
               slug             16-hex random, unguessable URL segment (see §9 security)
               path             dir relative to MEDIA_ROOT
               spec             JSONB — the slide spec (kept: rebuild + video source)
               coverage         JSONB — {sections:[…], covered:[…], missed:[…], ratio:…}
               slide_count      int
               duration_s       float
               bytes            int
               voice            'xtts:<reference>' | 'piper'
               model            model string that wrote the spec
               provider         'ollama' | 'bedrock'
               source_version   int — Lesson.version at build time (staleness)
               error            text?
               created_at, updated_at
```

**Why a separate table rather than columns on `Lesson`:** two kinds per lesson,
independent lifecycles (delete the video, keep the deck), and a build that fails
must not touch the lesson row. Mirrors the `Source`/`Lesson` separation already
in the schema.

**Staleness:** `source_version != lesson.version` → the Learn UI shows an
"outdated — rebuild" badge. Never auto-rebuilds (that would burn GPU on lessons
the student may not revisit). Regenerating a lesson marks its assets `stale`
rather than deleting them — a stale deck still teaches most of the material.

Migration: `migrate_create_lesson_assets_table()` appended to `run_migrations()`,
same `to_regclass` guard pattern as `migrate_create_sources_table()`.

---

## 4. Storage layout

```
backend/media/                                   # existing MEDIA_ROOT
  <existing lesson images, untouched>
  decks/<curriculum_id>/<lesson_id>-<slug>/
    index.html
    spec.json                                    # human-readable copy of the spec
    coverage.json
    audio/slide.01.mp3 … slide.NN.mp3            # ChessLoop naming — template compatible
    images/slideNN.jpg …                         # Openverse photos, tinted + frozen
    images/credits.json                          # licence + attribution per image
    frames/slide.01.png …                        # video only, deleted after mux
    lesson.mp4                                   # video only
```

Served by the existing `/media` static mount:
`http://localhost:8110/media/decks/7/312-a4f9…/index.html`

Sizing (measured against ChessLoop's 2.2 MB deck, scaled to a 12–18 slide lesson):

| Artifact | Per lesson | Per 40-lesson curriculum |
|---|---|---|
| Audio (mp3 96 kbps mono) | ~9 MB | ~360 MB |
| Deck HTML + spec | ~60 KB | ~2.5 MB |
| Imagery (3-5 JPEGs, downscaled to 1800px) | ~1-2 MB | ~40-120 MB |
| Video (1080p, `-tune stillimage`, CRF 23 + AAC) | ~15 MB | ~600 MB |

**This broke the default quota**, which is why `User.storage_quota_mb` was
raised 1024 → 8192 on 2026-07-30 (§13.2, DEPLOYMENT_PLAN §12.13): one curriculum
with both kinds is ~1 GB against a 1 GB default. Phase 6 enforces the quota with
a pre-build estimate and a clear error before any GPU work.

---

## 5. The slide spec contract (v1)

Slide types started as the **skill template's proven vocabulary** — `title` ·
`content-list` · `cards-grid` · `cards-image` · `closing` — because the template
already had working, tested layouts for those five. Shipping against real
curricula showed the cost of that restraint: with only two layouts available to
the generator, every teaching slide came out a bulleted list and the decks read
as one slide repeated. **Revised 2026-07-29** — the vocabulary is now:

| Layout | Use it for |
|---|---|
| `content-list` | the default: loose points that belong together |
| `cards-grid` | 2–4 parallel things as a taxonomy |
| `compare` | "A versus B", before/after, do-this-not-that (2–3 panels, optional good/bad tone) |
| `steps` | an ordered procedure; numbers are added by the renderer |
| `definition` | one term the learner must retain, at term size |
| `statement` | one principle alone on the slide, poster size |
| `quote` | a source's own words, verbatim |
| `stat` | 1–3 figures that matter |
| `timeline` | events, versions, or phases in order |
| `code` | a listing beside what it means |
| `image-full` | photo as backdrop, words on top — a light-text slide (Phase 9) |
| `image-half` | photo owns one half — a wordier slide that still wants a picture |
| `image-band` | cropped strip as a divider |
| `cards-image` | generator does not emit these — hand-authored/Phase 5 only |
| `title` · `closing` | bookends, never chosen by the generator |

The three `image-*` layouts are **not chosen by the section generator** either.
A slide becomes one only after `lesson_imagery` actually resolves a photograph
for it (Phase 9), and reverts to whatever it was if resolution fails — so an
offline tenant sees exactly the vocabulary above minus these three.

Three mechanisms keep variety honest rather than hoping for it:

1. **The prompt is told what the deck has already used** (`_layouts_used`) —
   deck-wide sameness is invisible to a per-section call, so this is the only
   place the model can learn about it.
2. **`lint_spec` measures monotony**: one layout carrying >60% of a deck's
   teaching slides (min 4) is a warning. That is "the slides are repetitive" in
   a form the repair loop can act on.
3. **The renderer alternates `content-list` between stacked and split-rail**
   presentations, so even an honestly list-shaped lesson does not look like one
   slide repeated. Cosmetic and content-free, so it cannot lose teaching.

A declared `type` that doesn't match the payload the model actually produced is
**re-derived from the content**, not dropped — asking for ten layouts instead of
two makes mismatches likelier, and losing a section's teaching over a mislabelled
slide is far worse than rendering it in the layout its content fits.

```json
{
  "version": 1,
  "lesson_uid": "…",
  "title": "Firewall Rule Evaluation Order",
  "subtitle": "Module 3 · Lesson 2",
  "author": "PATH",
  "date": "28 July 2026",
  "animation_speed": "default",
  "slides": [
    {
      "type": "content-list",
      "heading": "Top-down, first-match-wins",
      "subtitle": "The evaluation loop",
      "items": [
        {"label": "Ordered", "detail": "rules evaluate from the top"},
        "Later rules never see the packet"
      ],
      "covers": ["s2"],
      "audio": "audio/slide.03.mp3",
      "narration": "160 words of teaching prose — explains, gives the why, works an example.",
      "citation": {"label": "NIST SP 800-41r1", "url": "https://…"}
    }
  ]
}
```

The **intro slide (00) is generated by the renderer**, never by the model —
title + metadata + navigation instructions, identical on every deck. The model
authors slides 01…N only.

Enforcement splits in two (implemented in Phase 0):

- **`render_deck` raises `DeckSpecError`** on structural faults only: unknown
  `type`, non-object slide, `cards-image` without an image, bad
  `animation_speed`, empty slide list. These can't produce a deck at all.
- **`lint_spec` returns warnings**, never raises: `items` ≤ 5 per slide and
  ≤ 12 words each, `cards` ≤ 6, ≤ 5 points per card, `columns` ≤ 3, `steps` ≤ 6,
  `stats` ≤ 3, `events` ≤ 5, `code` ≤ 18 lines, `statement` < 30 words,
  `quote` < 45 words, layout monotony, narration present. Phase 1 feeds these
  back as one repair retry — a wordy deck still builds rather than failing the
  student's request.

### Palettes (added 2026-07-29)

Seven palettes, grouped in the picker by a **measured** light/dark mode rather
than a hand-kept tag (`relative_luminance(bg) > 0.5`), so a retuned palette
cannot end up mislabelled:

- **Dark** — **Midnight** (default, PATH's academic dark), **Ember** (warm
  charcoal/copper), **Forest** (deep green/sage).
- **Light** — **Parchment** (warm paper and ink), **Mist** (cool blue-grey,
  teal), **Linen** (soft warm grey, terracotta), **Sage** (pale green, moss).

Picked in the Presentations panel before a build, each fine-tunable through
eight colour pickers with a live preview.

**Readability is asserted, not eyeballed.** `test_deck_render.py` computes WCAG
contrast for every palette: body text ≥ 7:1 against its background (AAA),
headings and muted text ≥ 4.5:1, and anything that only draws a rule or bullet
≥ 3:1. Light palettes additionally must have a light background, dark ink, light
panels, and `glow: none`. One rule is easy to get backwards and so is checked
explicitly: **`accent-primary-bright` colours headings, and "bright" means "more
prominent against this background"** — on a light palette that means *darker*
than `accent-primary`, not lighter. Inverting it yields pale headings that
vanish on a projector. Chosen theme and tweaks persist in
`localStorage` and are stored in the deck's own `spec` (`theme_id` + resolved
colour map), so no migration was needed and an exported ZIP carries its look.

`deck_themes.py` owns the palettes and is the **trust boundary**: an override
survives only if its key is one of the eight tunables and its value is a hex
colour. `_css_value` already stops a `</style>` breakout, but it would happily
emit `--bg: haha;` — a deck with an invalid declaration and no obvious cause.
Fonts are deliberately not tunable; a free-text font stack has broken this
renderer once already.

Content rules the Phase 1 prompt owns (measured by §6, not by the renderer):
`narration` 120–220 words per content slide, must not be the bullets read
aloud, and every `covers` id must be a real section id from the lesson body.

### Generation strategy — section-by-section, not one shot

Split the compiled lesson body on `##`/`###` headings → section list with ids.
For each section, one router call (`ModelRole.professor`):

```
input:  lesson title + objectives
      + this section's markdown
      + a 2-sentence running summary of narration so far (continuity)
      + citations available for this section
output: 1–3 slides covering this section
```

Then a title slide and a summary slide from the objectives + section headings.

Why not one big call: bounded context (works on a 30B local model *and* on
Bedrock), deterministic per-section coverage, resumable on failure, and each call
is small enough that a repair retry is cheap. Cost is N+2 calls per lesson
(typically 8–12).

**Role: `professor`, not `fast`.** Deciding what to teach and writing narration
prose is judgment work — `fast` produces bullet-reading narration, the exact
failure mode this feature exists to avoid. Same call `learn.py:373` already makes.

---

## 6. "Teach ALL the content" — the coverage manifest

The one thing worth over-engineering. Hope is not a mechanism.

After spec generation, compute deterministically:

1. **Section coverage** — every section id appears in ≥1 slide's `covers`.
   Uncovered section → regenerate *that section only*, once. Still uncovered →
   `CoverageError`, build fails with the missed headings listed. Loud, never
   silently thin.
2. **Narration depth ratio** — `narration_words(section) / section_words ≥ 0.35`.
   Catches the model summarizing a 900-word section into 140 words of narration.
   Below threshold → same single retry with an explicit "expand" instruction.
3. **Bullet-echo check** — narration that is >60% bigram overlap with its own
   bullets is reading the slide aloud. Retry once with the anti-pattern named.

**Hard-fail vs. warn (decided in Phase 1).** Only #1 fails the build. #2 and #3
that survive their retry land in `coverage["warnings"]` and the deck still
ships. A section narrated at 0.32 instead of 0.35 still teaches it, and handing
the learner nothing over a rounding margin is the worse trade — whereas a
section with no slide at all is content that silently vanished. The UI surfaces
the ratio either way, so a thin deck is visible rather than assumed good.

Three implementation details that matter more than they look:

- **`covers` is assigned by us, never trusted from the model.** It is asked for
  in the prompt (it focuses the generation) but overwritten server-side. A model
  that mislabels `covers` would otherwise corrupt the one manifest the gate
  depends on.
- **Citations are attached deterministically** from the `[N]` markers already in
  the lesson body — the model is never asked for one, so it cannot invent one.
- **Fenced code is excluded from the section word count.** Narration doesn't
  read code aloud verbatim, so counting it would inflate the denominator and let
  genuinely thin narration pass.
- **A repair retry that comes back worse is discarded**, keeping the first
  attempt. Retrying must never lose teaching content.

All three land in `coverage.json` + the `coverage` JSONB column, and the Learn UI
surfaces the ratio so the student can see the deck is complete rather than
trusting it. Thresholds live in `config.py` — tunable without a code change.

*Rationale: reliability >> simplicity. A deterministic check that fails loudly
beats an LLM self-assessment that says "looks good."*

### 6.1 Detail level — `overview` vs `curriculum_coverage`

`settings.deck_detail_level` (`config.py`, env-tunable, no code change needed)
picks what "coverage" in §6 is measured against. Two values:

**`"overview"` (default).** Exactly §6 as described above: the gate only checks
that each lesson **section** reached a slide, narrated deep enough relative to
that section's own word count. This is the original, unchanged behavior — no
extra model calls, no extra cost.

**`"curriculum_coverage"`.** Additionally measures the *finished deck* against
the lesson's stated **objectives** (`curriculum.structure[...]['objectives']`,
already threaded into `build_spec(objectives=...)` and into every section
prompt as the `{objectives}` line — see §5's prompt — but until this mode
existed, never actually checked). The reason this is a distinct axis from
section coverage: a section can be taught in full depth and still not be where
an objective actually lands — a model deciding what a section's "main thread"
is can legitimately drift past a listed objective while still writing a
thorough, depth-passing slide. Section coverage cannot see that; objective
coverage can.

How it works, in `deck_spec.build_spec()`, after the normal per-section loop
finishes and before the opening/closing bookends are generated:

1. `objective_coverage(objectives, slides)` — a deterministic Jaccard-style
   check (`objective_coverage()` in `deck_spec.py`, same approach as the
   heading-overlap dedup in §6.5): does the deck's combined slide+narration
   text already contain enough of each objective's content words? Threshold is
   `deck_objective_min_overlap` (default 0.6 — the same "don't ask a model to
   grade its own homework" reasoning as every other threshold in this file).
2. For every objective that fails that check, **one** targeted model call
   (still `ModelRole.professor` — this is still open-judgment "what to teach"
   work, not mechanical) produces **at most one compact slide** for it.
   Context stays bounded per the design commitment in §5: the call gets only
   the 1–2 existing teaching sections whose text most overlaps the objective's
   words (`_objective_section_text()`), never the whole lesson body.
3. Coverage is re-checked after the gap-fill pass. An objective still
   uncovered at that point raises `CoverageError` — the same hard-fail
   treatment §6 already gives an uncovered section, and for the same reason: a
   deck that silently drops a stated objective is worse than a build that
   fails loudly and says which one.

This deliberately does **not** turn into "reproduce the curriculum" — the gap
slide is one slide, obeys the exact same bullet/word hard limits as every
other slide (§5), and only fires for objectives the deck-so-far genuinely
missed. A deck that already covers its objectives through normal section
teaching makes zero extra model calls in this mode.

`coverage["objectives"]` (per-objective `{objective, ratio, covered}`) is
attached to the coverage manifest whenever a lesson has objectives, in
**both** modes — `overview` gets the same diagnostic for free, it just isn't
gated on it.

**Chosen per-build, not just server-configured.** `MediaBuildRequest.detail_level`
(`routers/lesson_media.py`) lets a build request override the server default —
`None` falls back to `settings.deck_detail_level` as before, an explicit value
wins. In the Learn screen's presentation panel (`LessonMedia.svelte`) this is a
"Detail level" picker next to Voice/Speed, offered as:

- **Overview** (`overview`) — exactly the detail and constraints that existed
  before this toggle: every section taught, nothing extra.
- **Full Curriculum Coverage** (`curriculum_coverage`) — removes the
  per-section budget as the only thing that decides what makes the deck; adds
  the objective gap-fill pass above and hard-fails the build rather than
  silently shipping a deck that missed a stated objective.

The choice travels with the build (curriculum-wide build, rebuild, and
single-lesson build all send it), the resolved level is recorded on
`spec["detail_level"]` and returned as `LessonAssetRead.detail_level`, and a
deck built in `curriculum_coverage` carries a "full coverage" pill in the
asset list — so which mode produced a given deck is visible after the fact,
not just at build time.

**Persisted per account**, the same pattern as voice/speed/theme:
`User.media_pref_detail_level` (`migrate_add_media_prefs_columns`), saved via
`PUT /api/learn/media/prefs` the moment the picker changes, applied once per
page load from `MediaManifest.prefs`. Without this, the picker silently reset
to "Overview" on every reload — someone with an established Full Curriculum
Coverage preference would build wrong without noticing.

**Incident, 2026-09-01 (fixed same day, phase 6.8).** Within hours of shipping
this mode, 9 of 22 lessons in the real "Claude Code Next Level" curriculum
hard-failed on build. Every failure was an objective shaped "Understand the
{importance/role/benefit} of X in development", scoring exactly 0.5 against a
section that in fact taught X in full. Two compounding false-negative bugs in
`objective_coverage()`:

1. It reused `_slide_text()`, built for the echo check (bullets vs.
   narration), which deliberately excludes `heading`/`subtitle` — so a slide
   titled "Governance Reviews" never counted toward the word "governance", and
   neither did the opening bookend's heading, which is the lesson title
   verbatim.
2. The objective's own words were split with no filtering, so
   "understand"/"role"/"importance"/"learn" — curriculum-authoring boilerplate
   the section prompt explicitly forbids the deck from ever saying about
   itself ("never say... this slide shows") — counted as required content
   words the deck could structurally never match.

Fixed by folding heading/subtitle/tags/bookend fields into the word pool
`objective_coverage` checks against, generating bookends *before* the
objective gate so the title slide counts, and stripping a small
`_OBJECTIVE_STOPWORDS` list of authoring-boilerplate words from the
objective's own token set before measuring. `deck_objective_min_overlap`
(0.6) was left untouched — the fix targets the false negative, not the bar.

**Follow-up, same day.** After the fix, a rebuild still hard-failed 6/9
lessons. Added exact matched/missing-word logging (`objective_coverage`
returns `matched`/`missing`, not just a ratio) instead of guessing from log
fragments, then re-ran the failures. Every one had the identical signature:
the real topic word (security, governance, versioning, debugging,
sustainability) matched **100% of the time**; the only missing word was
always `"development"` — the same curriculum's objective template appends
"... in development" to every entry, exactly the same class of boilerplate as
`understand`/`role`/`importance`, just one more instance of it. Added to
`_OBJECTIVE_STOPWORDS` with a `# lucent:` marker on the known tradeoff (a
curriculum where "development" is a genuine required topic word loses that
one word from its requirement — deliberate; matches this file's existing
"erring loose is the cheap direction" precedent at `deck_max_heading_overlap`).
All 22/22 lessons in the real curriculum now build clean.

### 6.2 The LLM judge fallback — when keyword-overlap genuinely can't tell

Keyword overlap is not a good gate on its own merits, and the incident above
is direct evidence: it needed three rounds of patching in one session
(headings excluded, meta-verbs unfiltered, one more boilerplate word missed),
and nothing rules out a fourth — an acronym, a British spelling, a genuine
paraphrase a future curriculum's objective author happens to use. Worse, it
isn't even conservative in the safe direction: a deck that name-drops a topic
word once without teaching the concept would pass just as wrongly as a
well-taught deck using different words would fail.

§6's original rationale explicitly rejected an LLM judge for the *section*
coverage gate — *"reliability >> simplicity. A deterministic check that fails
loudly beats an LLM self-assessment that says 'looks good.'"* That call still
stands for section coverage. But it was aimed at a model rubber-stamping its
own weak output; objective coverage after gap-fill is hitting the opposite
failure mode — a check too literal to recognize content it should accept.
So this is a narrow, deliberately-scoped exception, not a reversal:

- **Escalation only.** The judge (`_judge_objective` in `deck_spec.py`) is
  called *only* for an objective the keyword check still flags as missing
  after its gap-fill slide — never on the common path, never as a first pass.
  A build whose objectives already pass the keyword check makes zero extra
  calls, in either detail level.
- **Different lane, not the same model grading itself.** Runs on
  `ModelRole.fast` (`_default_judge_generate`), not `professor` — an
  independent second opinion on professor's own content, bound to a narrow
  yes/no-plus-reason schema rather than open judgment (the fast lane's actual
  weakness elsewhere in this file — bullet-reading narration — doesn't apply
  to a bounded classification task).
  Prompt: `DECK_OBJECTIVE_JUDGE_SYSTEM` in `prompts.py` — given the objective
  and the deck's full heading+narration text, explicitly told to catch a
  synonym/rephrasing/more-specific-term the keyword check structurally
  cannot, and explicitly told not to credit a merely *related* topic for a
  claim the deck never actually makes.
- **A judge that can't answer changes nothing.** Any parse failure or
  provider error keeps the keyword verdict — `_judge_objective` returns
  `(False, "judge call failed...")` rather than defaulting to a pass. A
  "guarantee" feature must never silently grant one over a formatting glitch.
- **The diagnostic reflects why the build actually passed.** A judge override
  is folded back into the final `coverage["objectives"]` (adds a
  `judge_reason` field, flips `covered` to `true`) — so `coverage.json` never
  reads "uncovered" next to a build that shipped.
- **Internal only.** `judge` is an injectable param on `build_spec()`, the
  same pattern as `generate`, for testability — not threaded up through
  `build_slides()`/the API/the UI. It's an implementation detail of
  `curriculum_coverage` mode, not a user-facing choice.

Not yet exercised against real Bedrock traffic — the "development" stopword
fix alone happened to resolve every failure in the real curriculum before the
judge got a chance to fire on it. It ships as the safety net for whatever the
*next* curriculum's phrasing trips, tested via 3 stubbed cases in
`test_deck_spec.py`: escalates only on a flagged miss, overrides on a genuine
synonym, never silently passes on a judge failure.

---

## 7. Pipelines

### 7a. Deck build (per lesson)

```
lesson.body (markdown)
  → section split
  → per-section router call (professor role) → slide spec
  → coverage gate (§6) — retry or fail
  → narration: [{id:"slide.01", text:…}, …]
      → XTTS :8300 /api/generate (reference voice)  [primary, sentence-chunked]
      → Piper local subprocess                      [fallback, per segment]
      → ffmpeg wav → mp3 96k mono; ffprobe duration
  → render template: spec + audio manifest → index.html
  → write spec.json, coverage.json; lesson_assets row → ready
```

`backend/app/tts.py` ports `narrate.py`'s logic as a library function with
PATH's logging and no CLI. It does not shell out to the Presentation project
(cross-project dependency, and PATH stays self-contained per its README).

**Divergence from `narrate.py`, decided in Phase 2: Piper runs as a local
subprocess, not through the Lucent voice box.** `narrate.py` POSTs to
`localhost:8001/speak`, which is right for an interactive authoring script and
wrong for an unattended server — that endpoint *speaks the text aloud through
Nick's speakers*, and its voice/speed are global mutable state shared with
Lucent's own speech. A server building a 12-minute deck must not hijack the room
or change the assistant's voice as a side effect. PATH calls the `piper` binary
directly with an explicit model file.

Voice models (`ui/voices/*.onnx`) are treated as a **host asset like ffmpeg** —
read-only, path in `settings.piper_voices_dir`, not vendored into PATH (they are
~60 MB each and already on the box).

**XTTS input chunking:** XTTS is a sentence-level model that degrades on long
input, and narration runs 120-220 words. `tts.py` splits on sentence boundaries
into ≤400-char chunks, synthesizes each, and concatenates with ffmpeg. Chunking
is lossless and never splits mid-sentence (asserted in `test_tts.py`).

**Durations come from `ffprobe` on the final mp3**, not the source WAV — Phase 5
holds each video frame for exactly this number, so any drift desyncs narration
from slides.

### 7b. Video build (per lesson) — from the deck, not independently

```
deck index.html (must exist; build it first if missing)
  → Playwright Chromium, viewport 1920×1080, file:// load
  → screenshot each section.slide → frames/slide.NN.png
  → ffmpeg concat demuxer: each frame held for its slide's audio duration
  → audio: concat the per-slide mp3s
  → -c:v libx264 -tune stillimage -crf 23 -pix_fmt yuv420p -c:a aac -b:a 128k
  → delete frames/; lesson_assets row → ready
```

**Explicitly rejected: per-lesson HyperFrames rendering.** HyperFrames is a
build-time authoring framework I drive interactively — minutes per lesson, a
headless render pipeline to babysit, and content authored by an agent that isn't
present at runtime. The screenshot+mux path produces byte-identical content to
the deck in seconds, reuses the narration already generated, and depends only on
ffmpeg and a Chromium that is already on the box. The trade is no motion
graphics. For teaching material that is the right trade.

Consequence worth stating: **the deck is the master artifact.** Video is a
derivative. Rebuild the deck → video is stale. Delete the deck → video orphaned
(GC catches it).

### 7c. Concurrency

- One global media-build worker (`threading.Semaphore(1)`). Builds queue.
- A media build for curriculum X refuses to start while `compile_active(X)` — the
  compiler works from a positional snapshot and media reads the same rows.
- TTS is serialized **always**, even on Bedrock: XTTS wants VRAM regardless of
  where the LLM runs.
- VRAM note: with `provider_professor = bedrock`, spec generation doesn't touch
  the 24 GB card at all — XTTS gets it to itself and throughput roughly doubles.

---

## 8. API surface

New router `backend/app/routers/lesson_media.py`, registered in `main.py`'s
`include_router` tuple. Prefix `/api/learn` (same auth + `_owned_curriculum`
ownership check as `learn.py`).

As built (Phase 3):

```
GET    /{cur}/media                         → MediaManifest: every asset + tts_health()
GET    /{cur}/media/status                  → MediaBuildStatus (poll; mirrors CompileStatus)
POST   /{cur}/media/build                   {kinds, only_missing, rebuild_stale, voice}
POST   /{cur}/media/cancel                  → cooperative cancel, like compile
POST   /{cur}/lesson/{m}/{l}/media          → build/rebuild one lesson
GET    /{cur}/lesson/{m}/{l}/media          → asset rows for this lesson
DELETE /{cur}/lesson/{m}/{l}/media/{kind}   → row + directory removed
```

`POST /media/build` returns **409** while a lesson compile is running for the
same curriculum — the compiler rewrites the very rows the build reads from.
Requesting `kinds: ["video"]` returns **400** until Phase 5 lands, rather than
silently building only slides.

**Build-time direction** (Nick's requirement: choose during the lesson-plan
build): extend `CompileRequest` in `schemas.py` —

```python
class CompileRequest(BaseModel):
    gap_fill: bool = False
    guidance: str | None = None
    build_slides: bool = False   # new
    build_video: bool = False    # new
    voice: str | None = None     # new — XTTS reference; None → server default
```

`_run_compile_background` enqueues a media build per lesson as each lesson
reaches `ready`, so the two progress bars advance together and the student walks
away once.

---

## 9. Security — media access control

**Status: closed 2026-07-29.** `/media` was a plain unauthenticated `StaticFiles`
mount. Deck URLs are 64-bit unguessable capabilities, so the threat was never
brute force — it was **leakage plus the absence of revocation**: a URL that
escaped (browser history/sync, a screenshot, a proxy log, a `Referer` header)
worked forever, and deleting the user or rotating every JWT did not invalidate
it.

**A live leak existed.** Decks built before this date carried `rel="noopener"`
on citation links but not `noreferrer`, so one click on a citation handed the
deck's own secret URL to the third-party site. Fixed in the renderer, and
`scripts/repair_deck_referrer.py` retrofitted the 9 decks already on disk rather
than paying hours of GPU narration to rebuild them.

**Why the obvious fix was impossible.** PATH authenticates with a Bearer token in
localStorage, and **a browser cannot attach an `Authorization` header to an
`<audio>` or `<img>` subresource**. `Depends(get_current_user)` on `/media` would
have 401'd every narration file in every deck.

**What was built** (`app/media_auth.py`):

```
SPA (Bearer) ──POST .../media/slides/open──▶ one-time token (60 s)
window.open ──GET /api/media/open?t=…──▶ validate ▸ Set-Cookie ▸ 302
                                          HttpOnly · SameSite=Lax · Path=/media/
deck page ──GET audio/slide.NN.mp3──▶ same-origin, cookie rides along ✓
```

`SameSite=Lax` suffices precisely because the hand-off is a **top-level
navigation** — no `SameSite=None; Secure`, so no HTTPS requirement in dev. The
gate is middleware in front of the existing mount rather than a replacement
route, so **HTTP Range requests keep working and audio seeking is unaffected**.
The hand-off route lives at `/api/media/open`, not `/media/open` — the
`StaticFiles` mount swallows the latter (verified: 404).

Decisions worth recording:

- **`media_auth_required` defaults to `False`.** A single-user local install
  gains nothing and would only risk breakage; the deployment `server` profile
  turns it on. Enabling later needs no client change — the hand-off already runs.
- **Scope is `/media/decks/**` only.** Bare lesson images are `<img>`
  subresources from a *different* origin in dev (:8111 → :8110), where a Lax
  cookie is never sent; gating them would blank the reading pane for no gain.
  They remain 128-bit capabilities. The `server` profile's single origin removes
  the constraint.
- **Ownership is checked per request**, cached 60 s, from the curriculum id
  already present in the path. Admins may read any deck.
- **ZIP export is unaffected** — a normal authenticated API call, and the
  extracted deck runs from `file://` with no server involved.
- **Bookmarked deck URLs now expire** with the 8-hour viewing session. Behavioural
  change, deliberate: an unexpiring link was the original problem.

Also shipped: `X-Robots-Tag: noindex, nofollow, noarchive` + `Referrer-Policy`
on all `/media` responses, a page-level `<meta name="referrer" content="no-referrer">`
in every deck, and `BIND_HOST` defaulting to `127.0.0.1` so reaching the LAN is
opt-in.

Proven in a real browser with the gate on: hand-off → cookie
(`HttpOnly`/`Lax`/`Path=/media/`) → 13 slides → **audio playing** → zero 4xx.
`test_media_auth.py` asserts the case that matters — a user holding a perfectly
valid session of their own still gets 401 on someone else's deck.

## 10. Frontend (Learn screen)

`frontend/src/routes/learn/+page.svelte` is already 1145 lines with a
`# lucent: single-page layout ceiling` marker. **Extract the media UI into
`$lib/LessonMedia.svelte`** rather than growing it further.

- **Per lesson, in the nav tree:** a compact media chip row — `▶ Slides`,
  `🎬 Video`. Present + ready → click launches in a new tab. Absent → a small
  build button. Building → inline progress. Stale → amber "rebuild" badge.
- **Curriculum level:** a "Presentations" panel next to the existing compile
  panel — kind checkboxes, voice picker, "Build for all lessons" /
  "Only missing" / "Rebuild stale", and a delete-all with confirm.
- **During lesson-plan build:** the two new checkboxes on the compile form, with
  a one-line time/size estimate so the student knows what they're signing up for.
- Progress polling reuses the existing `pollJob` / compile-status pattern in
  `$lib/api.ts` — no new client machinery.

Deletion is a destructive action: confirm dialog naming the lesson (or the count,
for bulk), matching PATH's existing confirm patterns.

---

## 11. Phases

| Phase | Scope | Model | Est. |
|---|---|---|---|
| **0** ✅ | **DONE 2026-07-28.** `app/deck_template.py` (stdlib-only renderer, PATH academic-dark reskin, `render_deck` + `lint_spec`) and `test_deck_render.py` (golden path + all 10 skill hard requirements + escaping + error cases). Browser-verified at 1600×900 and 390×844. | **Sonnet** | 3–4 h |
| **1** ✅ | **DONE 2026-07-28.** `app/deck_spec.py` (splitter · section-by-section generation via `providers/router` · repair retry · coverage manifest), `prompts.py` (`DECK_SECTION_SYSTEM` / `DECK_SECTION_REPAIR` / `DECK_BOOKEND_SYSTEM`), thresholds in `config.py`, `test_deck_spec.py` (stubbed pipeline + `--live`). | **Opus** for the prompt + contract + coverage thresholds; **Sonnet** to wire it | 5–7 h |
| **2** ✅ | **DONE 2026-07-28.** `app/tts.py` (XTTS primary w/ sentence chunking · Piper subprocess fallback · mp3 encode · ffprobe timing · `tts_health()` · idempotent re-runs), settings in `config.py`, `test_tts.py` (synthesizes real audio; asserts codec/mono/duration-plausibility/**non-silence**). Piper path verified live at 151 wpm. **XTTS path unverified — service is down.** | **Sonnet** | 2–3 h |
| **3** ✅ | **DONE 2026-07-28.** `LessonAsset` model + `AssetKind`/`AssetStatus`, `migrate_create_lesson_assets_table()`, `app/deck_build.py` (build orchestration · staging-dir swap · `Semaphore(1)` · batch job + cancel + staleness), `routers/lesson_media.py` (7 endpoints, registered), media schemas, `test_lesson_media.py` (live DB + real end-to-end build). | **Sonnet** | 4–5 h |
| **4** ✅ | **DONE 2026-07-28.** `lib/LessonMedia.svelte` (panel · voice picker · build/cancel · progress · per-asset rows · confirm-delete modal) + `learn/+page.svelte` nav chips. svelte-check 0 errors/0 warnings. Verified in-browser end to end: 2 decks built via the API with XTTS (`SteveGibson`), 8 slides each, ~9 min narration, served over HTTP with audio confirmed playing. | **Sonnet** | 4–5 h |
| **5** | Video: `playwright` into `backend/requirements.txt`, frame capture, ffmpeg mux. | **Sonnet** | 3–4 h |
| **6** ✅ | **DONE 2026-07-29.** Compile-time integration (`build_slides`/`voice` on `CompileRequest`, chained after compile), `gc_deck_dirs()` + `gc_staging_dirs()` wired into startup and curriculum-delete, quota enforcement (`QuotaExceeded` checked before any GPU work) + estimate surfaced in the manifest and panel. | **Haiku** (mechanical) with **Sonnet** review | 2–3 h |
| **6.5** ✅ | **DONE 2026-07-29.** Heading-distinctness lint feeding the repair retry (threshold 0.5 — the observed local-model case scores exactly that), per-section slide budget so `deck_max_slides` is honoured by budgeting rather than truncating. | **Sonnet** | 1 h |
| **7** ✅ | **DONE 2026-07-29.** Speech lane in the Admin model router (`ModelRole.speech`, `provider_speech` + per-engine voice columns + migration, `resolve_speech()`), **Piper bundled** (`piper-tts` in requirements, in-process `PiperVoice`, voices auto-downloaded into `backend/voices/`, Lucent-repo path dropped), **XTTS vendored** as `docker/xtts/` on a `gpu` compose profile, **Polly** provider (optional, shares Bedrock creds), Admin UI lane + `/model-router/speech-voices`. | **Sonnet** | 4–5 h |
| **9** ✅ | **DONE 2026-07-30.** Deck imagery: `app/lesson_imagery.py` (Openverse client · deterministic width/aspect/licence filters · optional Ollama-only vision gate · duotone + freeze · `credits.json`), `net_fetch.fetch_binary` (binary path on the SAME trust boundary — content-type allowlist, 12 MB cap), `deck_spec.plan_images`/`select_image_slides`/`apply_images`, `DECK_IMAGE_PLAN_SYSTEM`, three `image-*` layouts + `.bleed`/`.tint` in `deck_template.py`, settings + `Pillow` pinned. Measured end to end: 5 planned → 4 resolved → **44% density, longest gap 3, 4 distinct images**, 12 s. | **Opus** for the dependency/fragility call and the density model; **Sonnet** to wire it | 4-5 h |
| **E** ✅ | **DONE 2026-07-29.** ZIP export: `GET /api/export/curriculum/{id}/slides` (all decks + offline launcher page) and `.../lesson/{m}/{l}/slides` (one deck). `▶ Slides` / `⤓ D/L Slides` buttons under the lesson action row, `Export Slides` beside Export MD/PDF. `test_deck_export.py` extracts to a fresh location and verifies playback in a browser. | **Sonnet** | 2 h |
| **6.6** ✅ | **DONE 2026-09-01.** Detail-level toggle (§6.1): `deck_detail_level` (`"overview"` default / `"curriculum_coverage"`) + `deck_objective_min_overlap` in `config.py`; `objective_coverage()` + `_objective_section_text()` gap-fill gate in `deck_spec.py`, wired into `build_spec()` between the section loop and the bookends; `coverage["objectives"]` diagnostic attached in both modes. Runnable checks added to `test_deck_spec.py`. | **Sonnet** | 1 h |
| **6.7** ✅ | **DONE 2026-09-01.** Per-build UI control (§6.1): `MediaBuildRequest.detail_level` (nullable, `None` → server default) threaded through `run_media_build()` → `build_slides()` → `build_spec(detail_level=...)`; resolved level recorded on `spec["detail_level"]` and surfaced as `LessonAssetRead.detail_level`. `LessonMedia.svelte` gets a "Detail level" select next to Voice/Speed (labels **Overview** / **Full Curriculum Coverage**), included in every build/rebuild/single-lesson payload, disclosed in the rebuild-confirm modal, and shown as a `full coverage` pill on decks built in that mode. `svelte-check`: 0 new errors/warnings. | **Sonnet** | 1 h |
| **6.8** ✅ | **DONE 2026-09-01.** Bugfix: 9/22 lessons in the real "Claude Code Next Level" curriculum hard-failed under `curriculum_coverage` (§6.1) within hours of shipping it — see incident note below §6.1. Root cause was two false-negative bugs in `objective_coverage()`, both fixed: headings never counted (reused `_slide_text`, built for the echo check, which excludes them) and boilerplate objective verbs (`understand`/`role`/`importance`/…) were treated as required content words. Also reordered `build_spec()` so bookends generate before the objective gate, since the opening slide's heading is the lesson title verbatim. Regression test added to `test_deck_spec.py` replaying the exact observed failure shape. Same-day follow-up: exact matched/missing-word logging found a third false negative (`"development"`, the objective template's fixed suffix) affecting 5 more real lessons — added to `_OBJECTIVE_STOPWORDS`. All 22/22 real lessons build clean. | **Sonnet** | 1 h |
| **6.9** ✅ | **DONE 2026-09-01.** LLM judge fallback (§6.2): `_judge_objective()` + `_default_judge_generate()` (fast lane, not professor) + `DECK_OBJECTIVE_JUDGE_SYSTEM` in `prompts.py`, escalated only for an objective still missing after gap-fill — a deliberate, narrow exception to §6's "no LLM self-assessment" rule, aimed at the opposite failure mode (a check too literal, not a model too generous). Judge failures keep the keyword verdict; overrides fold into `coverage["objectives"]` with a `judge_reason` field. `judge` param on `build_spec()` only, not threaded to the API — internal safety net, not a user-facing option. 3 new stubbed regression tests. | **Sonnet** | 1 h |
| **6.10** ✅ | **DONE 2026-09-01.** Persisted the detail-level picker (§6.1) as an account default, same pattern as voice/speed/theme: `User.media_pref_detail_level` column (`migrate_add_media_prefs_columns`), `MediaPrefs`/`MediaPrefsUpdate` gained `detail_level`, `PUT /api/learn/media/prefs` saves it on change. Frontend applies it once per page load from `MediaManifest.prefs`, same guard (`prefsApplied`) as voice/speed. Verified end-to-end against the live API (set → persists across a fresh manifest fetch → reset). `svelte-check`: 0 new errors/warnings. | **Sonnet** | 20 min |

Total ≈ 23–31 hours. Phases 0–4 are the shippable unit — **slides work end to end
without Phase 5 existing.** That is the recommended stopping point for a first
release; ship it, watch whether the video is actually wanted, then decide.

Phase 0 first is deliberate: a renderer proven against a hand-written spec makes
Phase 1's LLM output the only variable when things look wrong.

---

## 12. Risks

| Risk | Mitigation |
|---|---|
| **XTTS down** (`:8300` unreachable right now) | Piper fallback is automatic and already proven in `narrate.py`; build succeeds with `voice='piper'` recorded on the row. Health-check surfaces the degradation in the UI rather than silently shipping a worse voice. |
| **Browser autoplay policy** blocks slide-1 audio | ChessLoop already solves this: start muted, unmute 100 ms after a successful `play()`, and a one-shot click listener as backstop. Port verbatim (`index.html:722-731`). |
| **Model emits invalid JSON** | `llm_parse.extract_json` + `strip_reasoning` (handles thinking-model output) + one repair retry naming the schema violation, then fail the section. |
| **Narration too shallow** | §6 depth ratio + bullet-echo checks. This is the headline requirement — it gets a deterministic gate, not a vibe. |
| **Quota blowout** (~1 GB/curriculum) | Pre-build estimate shown in the UI; Phase 6 enforces `storage_quota_mb`; recommend raising the default. |
| **Stale decks after lesson regen** | `source_version` comparison → amber badge. Never auto-rebuild. |
| **Long build blocks the box** | Semaphore(1), cancellable like compile, mutually exclusive with compile on the same curriculum. |
| **`/media` unauthenticated** | §9 — unguessable slug now, real fix flagged as a scope decision. |

---

## 13. Open decisions for Nick

1. **Ship slides only first (Phases 0–4), or slides + video together?**
   Recommendation: **slides first.** Video is a self-contained 3–4 h add-on
   afterward that reuses everything, and it's the half most likely to go unused.
2. ~~**Raise `storage_quota_mb` default from 1024 → 8192?**~~ ✅ **Decided
   2026-07-30: raised to 8192** (`models.py`). Deck imagery made it pressing —
   ~400 MB narration + ~120 MB imagery per 40-lesson curriculum, approaching
   1 GB with video, against a default a single curriculum could fill.
   `EST_MB_PER_DECK` also raised 6 → 8 MB. Existing users keep their value;
   this is the default for new rows. Recorded in DEPLOYMENT_PLAN §12.13.
3. **Fix `/media` auth as part of this work, or defer?** Defer is defensible for
   a single-user local install; not for EC2.
4. **Default voice** — XTTS reference to use when the student doesn't pick one
   (and whether the picker is even exposed in v1).
5. **Slide count ceiling per lesson** — proposing a soft cap of 24; long lessons
   split rather than sprawl.
