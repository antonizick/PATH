# AIVU Phase 13: Light theme, Visibility Boost and accessibility

**Model:** Claude Sonnet 5.5 (`/model sonnet`) · **Depends on:** Phase 02 · **Branch:** `phase-13-theme-accessibility` · **Gate:** review

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, and the spec sections §9 (product phase 3), §10.1 A2 (`docs/AIVU_SPECIFICATION.md`). Phase Log entries for Phase 02. Owner questions: Show Nick screenshots of light and dark themes before merging (Gate review).

## Goal
PATH is comfortable and usable for more people: a light theme alongside the dark-first one, a Visibility Boost mode (larger type, maximum contrast), and no accessibility warnings, verified with keyboard-only and screen-reader passes on the main flows.

## Tasks
1. Theme tokens as CSS custom properties; dark (current), light, follow-system; persisted per user (profile setting) with a toggle in Settings and the header.
2. Visibility Boost: larger base font, stronger contrast, reduced motion; persisted per user.
3. Fix all svelte-check a11y warnings (28 at Phase 00) and keep the CI threshold at zero warnings afterwards.
4. Keyboard-only pass and screen-reader pass (Orca on the reference machine) over login, onboarding, designer, Professor chat, Learn deck player, tests, review; fix focus order, labels, live regions for streaming text.
5. Contrast check (WCAG 2.2 AA) on both themes; charts readable in both.
6. Decks/exports respect the theme where it makes sense (deck themes already exist; do not change narration).

## Out of scope
Exports (14); demo content (11).

## Tests
svelte-check zero warnings; Playwright screenshot tests of key pages in both themes; a11y check (axe-core via Playwright) with zero serious violations.

## Acceptance criteria
- Light, dark, system and Visibility Boost work and persist.
- Zero svelte-check a11y warnings; axe: no serious/critical violations on the main flows.
- Nick approved the screenshots.

## Phase-specific docs
docs/guides/USER-GUIDE.md (themes, accessibility), CHANGELOG. Then the standard close-out checklist.

> **From Phase 11 (2026-12-22 22:53 CST, ADR-0032):** new UI to include in the theme and accessibility pass: `frontend/src/lib/components/SetupBanner.svelte` (admin bar under the site banner; `role="status"`; its colours use `--accent-glow` / `--bg-raised`), the "Ready to take" list on Tests, and the empty states on Learn, Tests, Review and Sources. `docs/guides/USER-GUIDE.md` now exists (First steps); add the themes and accessibility sections to it.
