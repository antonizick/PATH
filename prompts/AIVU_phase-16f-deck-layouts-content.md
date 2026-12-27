# AIVU Phase 16f: More slide layouts, fuller slides and icons

**Model:** Claude Opus 5.5 (`/model opus`) · **Depends on:** Phase 16e · **Branch:** `phase-16f-deck-layouts-content` · **Worktree:** `../aivu-phase-16f` · **Gate:** review

Nick finds the slide decks samey and a little thin. The 24 decks on the live instance confirm it: of 275 teaching slides, 109 are `content-list` and 60 are `statement`, while `cards-grid` (2), `stat` (1) and `timeline` (1) are almost never used. Statement slides carry a median of 40 visible words and definitions 65, against 109 for lists. Phase 16e made images arrive on about a third of slides. This phase widens the set of layouts and their visual design, makes the thin layouts carry a little more real content, enforces variety across the whole deck rather than per section, and adds offline line icons (bundled Lucide) so slides without a photo still have a graphic.

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, **ADR-0043** in `docs/AIVU_DECISIONS.md` (the icon decision is built here) and the ADR Phase 16e wrote, if any, the Phase 16e Phase Log entry (the inset-image hook and its CSS), `backend/app/deck_spec.py` (`_slide_text`, `_content_unit_count`, `_section_problems`, `_PAYLOAD`, `_clean_slides`, `_layouts_used`, `build_spec`), `backend/app/deck_template.py` (layouts, CSS, `lint_spec` caps), `backend/app/deck_themes.py`, `DECK_SECTION_SYSTEM` and `DECK_SECTION_REPAIR` in `backend/app/prompts.py`, and `docs/history/LESSON_MEDIA_PLAN.md` §4 (the original layout rationale).

## Nick's request (verbatim intent, 2026-12-24 09:54 CST)
> For the slides that get built, I would like to add Graphics to a portion of those slides say roughly one third. If it is possible and technically feasible to do so, I would like the Slide build process to understand the context of the material it's building the slide about and then find graphics or imagery from the Internet to put on the slide either in a Two-tone background that matches the theme of the slide, or a tasteful professional, appropriately sized graphic that it throws on the slide. Also, I would like to see more variety in the slide layouts and designs and a little bit more content as well (per slide)

1. About one third of slides carry an image or graphic. **(Phase 16e; icons here add offline graphics on top)**
2. Context-aware imagery from the Internet. **(Phase 16e)**
3. Two-tone themed background or a tasteful inset graphic. **(Phase 16e)**
4. **More variety in slide layouts and designs.** **(this phase)**
5. **A little more content per slide.** **(this phase)**

## Decisions already made
- **ADR-0043** (Nick, 2026-12-24 09:58 CST): bundle **Lucide** line icons (ISC licence; the Feather-derived part is MIT, both texts kept), offline, drawn inline in the theme's colours. The slide writer may only name icons from the bundled list, and an unknown name draws nothing. Images (16e) and icons are separate: an icon is not counted toward the one-third photo share.

Defaults the phase agent follows (or justifies changing in its own ADR):
- **New layouts (at least five of these six), each with a payload field, a renderer, CSS, lint caps, echo-check text and an inference entry:**
  - `split`: a short explanatory paragraph (40-70 words) on one side and 2-4 key points on the other. Gives prose a home that is not a list.
  - `callout`: one highlighted key idea in a tinted panel with an icon, plus 2-3 supporting points or a worked example line underneath.
  - `cycle`: 3-6 stages of a loop drawn around a circle (feedback loops, iterative processes).
  - `layers`: 3-5 stacked levels, from foundation to top (hierarchies, abstraction stacks, models such as pyramids).
  - `matrix`: a 2×2 grid with two named axes and a label plus a detail in each quadrant.
  - `example`: a worked example as problem → 2-4 working lines → result, for sections that work an example.
- **Design variety within layouts:** let a layout vary by a small, deterministic `variant` chosen by the renderer from the slide index (not by the model): for example the heading left versus a top band, the accent panel on the left versus the right, number badges versus icons on `steps`, card style (filled versus outlined). Every variant meets the same contrast and fit rules. Themes (`deck_themes.py`) supply the colours; add no new theme.
- **More content per slide (a little):** raise the floor on thin layouts, not the ceiling on busy ones. `statement` and `definition` gain an optional supporting block (`support`: 2-3 short points, or `example`: one sentence) and the prompt asks for it whenever the section has the material. Lists prefer 4-6 items with full `detail` clauses and may end with a one-line `takeaway`. Target a median of about 90-110 visible words per teaching slide (today 83), with no slide overflowing at 1280×720 (the existing caps stay the hard limit; adjust a cap only with a fit test). Never invent content to fill space; the "every value must already be in the section" rule stays.
- **Deck-level variety rule** (deterministic, fed to the repair prompt as `_section_problems` already is): in a deck of 8 or more teaching slides, no single layout covers more than about 35% of them, the same layout never appears three times in a row, and at least five distinct layouts appear when the content allows. `_layouts_used` reports the remaining allowance. When a section's slides break the rule, the repair asks for a different layout that fits the content. A content-fit fallback to `content-list` is still allowed and is not a failure.
- **Icons:** vendor a curated subset (about 150-250 icons useful for teaching: science, tech, people, time, money, documents, nature, arrows, shapes, checks and warnings) from a pinned `lucide-static` release into `backend/app/deck_icons.json` (`{name: "<svg inner markup>"}`) with its LICENSE text, generated by a small script (`backend/scripts/build_deck_icons.py`, checksum of the source archive pinned) so the subset can be regenerated. Icons are optional fields: `icon` on `callout`, cards, steps, `cycle` stages, `layers` levels and stat items. The renderer draws `<svg … stroke="currentColor" aria-hidden="true">` inline (no network, works in the ZIP and video export). The allowlist is the JSON's keys; the prompt lists them compactly. Unknown or missing names render nothing. SVG markup comes only from the vendored file, never from model output.
- **Images from 16e:** each new layout declares whether it accepts the inset picture (`split`, `callout` and `example` do; `cycle`, `layers` and `matrix` do not). Since Phase 16e there is no `_NO_IMAGE_TYPES`: eligibility is positive, in `deck_spec.image_mode_for` plus `deck_template.IMAGE_MODE_TYPES` (see "What exists").

## Goal
A deck built after this phase uses noticeably more kinds of slides, varies their look, carries a little more real content on its thin slides, and shows tasteful theme-coloured icons where they help. Every slide still fits at 1280×720 and stays accessible.

## What exists (verified 2026-12-24 09:58 CST; re-check before relying on it, and read the Phase 16e changes first)
- `backend/app/deck_template.py`: `TEACHING_TYPES` (content-list, cards-grid, cards-image, statement, compare, steps, definition, quote, stat, timeline, code, image-full, image-half, image-band), `REQUIRED_FIELDS`, caps `MAX_BULLETS 6`, `MAX_BULLET_WORDS 30`, `MAX_CARDS 6`, `MAX_COLUMNS 3`, `MAX_STEPS 6`, `MAX_STATS 3`, `MAX_EVENTS 5`, `MAX_CODE_LINES 18`, `MAX_STATEMENT_WORDS 30`, `MAX_QUOTE_WORDS 45`; one `_render_<type>` per layout, registered in the renderer map at about line 1200; `render_deck(spec)`; CSS in the template string (the layout section starts at about line 325).
- `backend/app/deck_spec.py`: `_PAYLOAD` (inference order), `_clean_slides` (re-derives a mislabelled type), `_slide_text` (echo-check text; must include every new field), `_MULTI_POINT_TYPES` and `_content_unit_count` (the single-item check), `_section_problems` (depth ratio, same layout ×3 within a section, duplicate headings, narration floor, echo), `_layouts_used` (deck-wide counts, advisory only today), `build_spec`, `_per_section_budget` (`deck_max_slides 24`, `deck_max_slides_per_section 3`).
- `backend/app/prompts.py`: `DECK_SECTION_SYSTEM` lists ten layouts with payload shapes and the "Slide text — hard limits"; `DECK_SECTION_REPAIR`.
- `backend/app/deck_themes.py`: palettes and `TUNABLE`; `routers/lesson_media.py` serves the theme catalogue.
- Live baseline (24 decks, 275 teaching slides): see the context paragraph; median visible words per slide 83 (content-list 109, steps 107, compare 94, definition 65, statement 40).
- Tests: `backend/tests/checks/test_deck_render.py` ("Every teaching layout renders from JSON alone", caps, the `.lede-list` width rule, imagery), `backend/tests/test_deck_browser.py`, `tests/test_a11y.py` (axe), deck spec tests under `backend/tests/` (grep for `build_spec`).
- Nothing in the repository bundles icons today; the frontend uses no icon package (`frontend/package.json`).

- **Phase 16e image hook (as built, 2026-12-24 10:24 CST; ADR-0044).** A slide that gets a picture keeps its `type` and gains `image`, `image_alt`, `credit` and `image_mode` (`"backdrop"` or `"inset"`). `deck_template.IMAGE_MODE_TYPES` lists the layouts that draw each mode (backdrop: `statement`, `quote`, `definition`, `content-list`; inset: `content-list`, `steps`, `definition`, `cards-grid`). A renderer opts in by building its body (heading included, via `_head`) and returning `_frame(slide, body, klass)`, which adds `has-bleed backdrop` + a `.bleed.duo` div and the combined `_foot` credit line, or `has-inset` + `.inset-grid` > `.inset-text` (the body) and `figure.inset-pic` > `.inset-frame` (img) + `figcaption.inset-credit`. `deck_spec.image_mode_for(slide)` decides the mode (short slides backdrop; fuller ones inset within `_INSET_MAX_UNITS` / `_INSET_MAX_WORDS` = 120 visible words; none for the rest); a new layout that accepts the inset needs an entry in `_INSET_TYPES` and `_INSET_MAX_UNITS`, its type in `IMAGE_MODE_TYPES["inset"]`, and its drawn fields in `deck_template.RENDERED_FIELDS` (`dropped_fields`/`lint_spec` warn when a layout would hide a field; `apply_images` refuses such an image). Tests to extend: `backend/tests/test_deck_images.py` (every layout keeps its text after `apply_images`) and `test_deck_images_browser.py` (no overlap, AA over backdrops). Acceptance decks of 16e: `bees` (The Honeybee Colony, parchment), `dns` (How DNS Resolves a Name, midnight), `stoic` (Stoic Ethics: What Is Up to Us, forest); lessons, builder and the text check are `backend/scripts/deck_images_acceptance.py` (`setup`, `build KEY THEME IDS`, `check DECK_DIR`).

## Tasks
1. **Baseline.** A small script (kept in `backend/scripts/deck_stats.py`) prints the layout mix and visible words per slide for a set of `spec.json` files; run it on fixed sample specs and record the before numbers in the Phase Log.
2. **Icons.** `build_deck_icons.py`, the vendored `deck_icons.json` plus licence, a `_icon(name)` helper in `deck_template.py` from the allowlist, and the icon fields on the layouts listed in the defaults. Add Lucide to `THIRD_PARTY_NOTICES.md` (ISC plus the MIT notice for Feather-derived icons).
3. **New layouts.** Implement at least five from the defaults end to end: payload and `REQUIRED_FIELDS`, renderer and CSS (with entrance animation consistent with the existing ones and honouring reduced motion), caps in `lint_spec`, `_PAYLOAD` inference, `_slide_text`, `_MULTI_POINT_TYPES`/`_content_unit_count`, inset-image eligibility, and the prompt's layout list with payload shapes and "use when" guidance.
4. **Design variants.** The deterministic `variant` per slide index for the existing and new layouts, as in the defaults; the closing and title bookends keep their look.
5. **Fuller slides.** The `support`/`example`/`takeaway` fields (rendered, linted, in `_slide_text`), the prompt changes for 4-6 items and supporting material, and any cap changes with a fit test.
6. **Deck-level variety.** Enforce the rule in `build_spec` through the existing repair loop, with `_layouts_used` stating the remaining allowance. Keep the repair bounded (no more model calls per section than today's limit).
7. **Docs.** `docs/guides/USER-GUIDE.md` (what a deck looks like now), `docs/AIVU_ARCHITECTURE.md` (layouts, icons), `THIRD_PARTY_NOTICES.md`, `CHANGELOG.md`.

## Out of scope
Images, sources and relevance (Phase 16e); new themes or a theme editor; a layout picker in the UI; changing narration length or the coverage gates; AI-generated pictures; icons in the app UI outside decks.

## Tests
- Render tests: every new layout renders from JSON alone, with and without icons; an unknown icon name renders nothing; no SVG from slide JSON reaches the HTML (an `icon` value with markup is ignored); caps lint correctly; each variant renders.
- Spec tests with an injected generator: inference picks each new layout from its payload; `_slide_text` contains every new field (echo check); the deck-level variety rule triggers a repair on a deck of eight `content-list` slides and accepts a varied deck; a section without the material is not forced into a layout (falls back to `content-list` without a failure).
- Browser test: a fixed spec with every new layout, in a light and a dark theme, at 1280×720 has no element overflowing its slide, and axe finds no serious violations (icons are `aria-hidden`); the deck plays offline.
- `PLAYWRIGHT_BROWSERS_PATH=0 make check` green.

## Acceptance criteria
- On a scratch worktree instance (own `.env`, ports and database; never the live instance or `path_pgdata`; the shared Ollama is not restarted), rebuild the three lessons used for Phase 16e's acceptance. Record with `deck_stats.py`, before versus after: distinct layouts per deck (≥ 5 where the deck has ≥ 8 teaching slides), share of the most-used layout (≤ about 35%), and median visible words per teaching slide (higher than before, about 90-110). Images still appear on about a third of slides and no slide text is lost (16e's check still passes).
- Screenshots of each new layout and two variants of an existing one, in a dark and a light theme, are attached to the Phase Log entry for Nick's review (gate `review`).
- The decks play from the exported ZIP with the network off, icons included.

## Phase-specific docs
As in task 7. Record the final layout list, the variety rule and any cap change in an ADR (new, or a note on ADR-0043 if nothing deviates). Update Phase 17's prompt if the deck's untrusted-input surface changed (icon names are allowlisted; nothing else should be new).

Then the standard close-out checklist.
