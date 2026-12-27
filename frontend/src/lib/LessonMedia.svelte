<script lang="ts">
  import { dialog } from '$lib/dom';
  /** Narrated-presentation panel for the Learn screen.

      Owns everything media: manifest fetch, build kickoff, progress polling,
      voice selection, deletion. Extracted from learn/+page.svelte rather than
      grown inside it — that file already carries a single-page-layout ceiling
      marker at 1145 lines.

      The parent binds `assets` to render per-lesson chips in the nav tree, and
      holds `bind:this` to trigger a single-lesson build from those chips. */
  import { onDestroy } from 'svelte';
  import { apiGet, apiPost, apiPut, apiDelete, API_BASE } from '$lib/api';

  export interface LessonAsset {
    id: number;
    lesson_id: number;
    module_idx: number;
    lesson_idx: number;
    title: string;
    kind: string;
    status: string;
    url: string | null;
    slide_count: number;
    duration_s: number;
    bytes: number;
    voice: string;
    model: string;
    provider: string;
    stale: boolean;
    theme: string;
    coverage_ratio: number | null;
    warnings: string[];
    error: string | null;
    detail_level: string;
  }
  interface DeckTheme {
    id: string;
    name: string;
    description: string;
    mode: string;            // 'light' | 'dark', measured from the background
    colors: Record<string, string>;
    swatch: string[];
  }
  export interface BuildStatus {
    curriculum_id: number;
    running: boolean;
    total: number;
    built: number;
    skipped: number;
    failed: number;
    current_lesson: string | null;
    current_stage: string | null;
    elapsed_s: number | null;
    lessons: { module_idx: number; lesson_idx: number; title: string; status: string; skipped: boolean; error: string | null }[];
    quota?: Quota;
  }
  interface Quota {
    used_mb: number; limit_mb: number; estimate_mb: number;
    remaining_mb: number | null; would_exceed: boolean;
  }
  interface TtsHealth {
    selected?: { engine: string; voice: string };
    xtts?: { available: boolean; url: string; references: string[] };
    piper?: { available: boolean; voice: string; voices_dir: string; installed: string[] };
    premium?: { on: boolean; engine: string; ready?: boolean };
    ffmpeg?: boolean;
  }
  /** One Voice-list entry from the server (ADR-0042). '' is the Settings default. */
  interface VoiceChoice {
    value: string;
    label: string;
    group: 'settings' | 'piper' | 'premium' | 'cloned' | 'polly';
  }
  const VOICE_GROUPS: [VoiceChoice['group'], string][] = [
    ['piper', 'Piper (on this server)'],
    ['premium', 'Premium'],
    ['cloned', 'Cloned'],
    ['polly', 'Amazon Polly']
  ];
  interface MediaPrefs {
    voice: string; // '' = Settings default
    speed: number | null;
    theme: string;
    theme_overrides: Record<string, string>;
    detail_level: string;
  }

  let {
    curriculumId,
    compiling = false,
    assets = $bindable<LessonAsset[]>([]),
    // Bound out so the parent (the lesson header's "+ Slides" button) can
    // reflect build-in-progress without re-implementing the poll itself.
    building = $bindable(false),
    status = $bindable<BuildStatus | null>(null),
    // Bound out so the parent's Export Video / Export Slides buttons can
    // scope to just the decks picked here — empty means "every deck".
    selectedIds = $bindable<number[]>([])
  }: {
    curriculumId: number | null;
    compiling?: boolean;
    assets?: LessonAsset[];
    building?: boolean;
    status?: BuildStatus | null;
    selectedIds?: number[];
  } = $props();

  let tts = $state<TtsHealth>({});
  let voices = $state<VoiceChoice[]>([]);
  let quota = $state<Quota | null>(null);
  let error = $state('');
  let expanded = $state(false);
  // '' = the Settings default: the build sends null and follows Admin -> Narration.
  let voice = $state('');
  // Playback-rate multiplier sent with every build — applied uniformly across
  // engines server-side (ffmpeg atempo), since only Piper has a native rate
  // knob and XTTS/Polly don't. '1' means the engine's normal pace.
  let speed = $state('1');
  // Account-level defaults, applied once per mount so a mid-session poll never
  // stomps a choice the user just made. Populated by the manifest fetch below.
  let prefs = $state<MediaPrefs | null>(null);
  let prefsApplied = $state(false);
  let onlyMissing = $state(true);
  let rebuildStale = $state(false);
  // "overview": exactly the pre-toggle behaviour — section-by-section, no
  // objective gate. "curriculum_coverage": also gap-fills and hard-fails on
  // any lesson objective the deck doesn't otherwise touch. See docs/history/LESSON_MEDIA_PLAN §6.1.
  let detailLevel = $state('overview');
  // One list, one modal, for both the per-row Delete and Delete selected —
  // deleting one deck and deleting nine differ only in how loud the warning is.
  let confirmDelete = $state<LessonAsset[] | null>(null);
  let timer: ReturnType<typeof setInterval> | null = null;

  // ── Rebuild selection ──────────────────────────────────────────────────────
  // A rebuild discards a deck that already works and costs minutes of GPU per
  // lesson, so it is never one click: pick a scope, then confirm. The same
  // selection also scopes the parent's Export Video / Export Slides buttons.
  let confirmRebuild = $state<{ mode: 'all' | 'selected'; assets: LessonAsset[] } | null>(null);

  const selected = $derived(assets.filter((a) => selectedIds.includes(a.id)));
  const allSelected = $derived(assets.length > 0 && selectedIds.length === assets.length);

  function toggle(a: LessonAsset) {
    selectedIds = selectedIds.includes(a.id)
      ? selectedIds.filter((id) => id !== a.id)
      : [...selectedIds, a.id];
  }

  function toggleAll() {
    selectedIds = allSelected ? [] : assets.map((a) => a.id);
  }

  function askRebuild(mode: 'all' | 'selected') {
    confirmRebuild = { mode, assets: mode === 'all' ? assets : selected };
  }

  async function doRebuild() {
    const req = confirmRebuild;
    confirmRebuild = null;
    if (!req || !curriculumId || building) return;
    error = '';
    try {
      status = await apiPost(`/api/learn/${curriculumId}/media/build`, {
        kinds: ['slides'],
        // Both scopes are an explicit rebuild: never skip what already exists.
        only_missing: false,
        rebuild_stale: true,
        voice: voice || null,
        speed: Number(speed),
        detail_level: detailLevel,
        ...themePayload(),
        ...(req.mode === 'selected'
          ? { lesson_ids: req.assets.map((a) => a.lesson_id) }
          : {})
      });
      selectedIds = [];
      startPolling();
    } catch (e: any) {
      error = e?.message ?? 'Rebuild failed to start';
    }
  }

  /** Runtime a rebuild throws away, so the confirm can be specific about cost. */
  function rebuildCost(list: LessonAsset[]): string {
    const mins = Math.round(list.reduce((n, a) => n + (a.duration_s || 0), 0) / 60);
    return mins > 0 ? `${mins} min of existing narration` : 'no existing narration';
  }

  // ── Theme picker ───────────────────────────────────────────────────────────
  // Palettes come from the backend rather than being duplicated here: it owns
  // the hex values and the validation, and a second copy would drift the first
  // time a palette is retuned.
  const THEME_KEY = 'path.deck.theme';
  const OVERRIDE_KEY = 'path.deck.themeOverrides';
  let themes = $state<DeckTheme[]>([]);
  let tunable = $state<string[][]>([]);
  let themeId = $state('midnight');
  let overrides = $state<Record<string, string>>({});
  let tuning = $state(false);

  const activeTheme = $derived(themes.find((t) => t.id === themeId) ?? themes[0]);
  // Seven palettes in one undifferentiated row is a wall of swatches; split by
  // the mode the backend measured so "I want a light one" is one glance.
  const darkThemes = $derived(themes.filter((t) => t.mode !== 'light'));
  const lightThemes = $derived(themes.filter((t) => t.mode === 'light'));
  const effective = $derived({ ...(activeTheme?.colors ?? {}), ...overrides });
  const tweakCount = $derived(Object.keys(overrides).length);

  async function loadThemes() {
    if (themes.length) return;
    try {
      const cat = await apiGet('/api/learn/media/themes');
      themes = cat.themes ?? [];
      tunable = cat.tunable ?? [];
      // Account default wins over the browser-local fallback — that's the
      // whole point of persisting it server-side (works across devices).
      const saved = prefs?.theme || localStorage.getItem(THEME_KEY);
      themeId = themes.some((t) => t.id === saved) ? saved! : (cat.default ?? 'midnight');
      if (prefs?.theme_overrides && Object.keys(prefs.theme_overrides).length) {
        overrides = prefs.theme_overrides;
      } else {
        try {
          overrides = JSON.parse(localStorage.getItem(OVERRIDE_KEY) || '{}');
        } catch {
          overrides = {};
        }
      }
    } catch {
      /* picker stays hidden; builds use the backend default */
    }
  }

  function pickTheme(id: string) {
    if (id === themeId) return;
    themeId = id;
    // Tweaks belong to the palette they were made against — a blue accent
    // stranded on the warm palette reads as a bug, not a preference.
    overrides = {};
    persistTheme();
  }

  function setColor(key: string, value: string) {
    if (activeTheme && activeTheme.colors[key]?.toLowerCase() === value.toLowerCase()) {
      const { [key]: _drop, ...rest } = overrides;
      overrides = rest;
    } else {
      overrides = { ...overrides, [key]: value };
    }
    persistTheme();
  }

  function resetColors() {
    overrides = {};
    persistTheme();
  }

  function persistTheme() {
    try {
      localStorage.setItem(THEME_KEY, themeId);
      localStorage.setItem(OVERRIDE_KEY, JSON.stringify(overrides));
    } catch { /* private mode — the picker still works for this session */ }
    saveMediaPrefs({ theme: themeId, theme_overrides: overrides });
  }

  /** Push a picker change to the account default. Fire-and-forget: this is a
      convenience save, not something a build should ever block on or fail over. */
  async function saveMediaPrefs(partial: Partial<{
    voice: string; speed: number; theme: string; theme_overrides: Record<string, string>;
    detail_level: string;
  }>) {
    try {
      await apiPut('/api/learn/media/prefs', partial);
    } catch { /* next selection retries; nothing user-visible to show here */ }
  }

  function onVoiceChange() {
    saveMediaPrefs({ voice });
  }

  function onSpeedChange() {
    saveMediaPrefs({ speed: Number(speed) });
  }

  function onDetailLevelChange() {
    saveMediaPrefs({ detail_level: detailLevel });
  }

  function themeName(id: string): string {
    return themes.find((t) => t.id === id)?.name ?? id;
  }

  /** Build payload fields for the chosen look. Overrides are omitted when empty
      so an untouched palette sends nothing extra. */
  function themePayload() {
    return tweakCount
      ? { theme: themeId, theme_overrides: overrides }
      : { theme: themeId };
  }

  const readyCount = $derived(assets.filter((a) => a.status === 'ready').length);
  const staleCount = $derived(assets.filter((a) => a.stale).length);
  const failedCount = $derived(assets.filter((a) => a.status === 'failed').length);
  const totalMinutes = $derived(
    Math.round(assets.reduce((n, a) => n + (a.duration_s || 0), 0) / 60)
  );
  const totalMb = $derived(assets.reduce((n, a) => n + (a.bytes || 0), 0) / 1048576);
  // Totals cover the decks a student can actually open — a pending or failed
  // row has no slides and no runtime to contribute.
  const playable = $derived(assets.filter((a) => !!a.url));
  const totalSlides = $derived(playable.reduce((n, a) => n + (a.slide_count || 0), 0));
  const totalSeconds = $derived(playable.reduce((n, a) => n + (a.duration_s || 0), 0));

  function fmtRuntime(seconds: number): string {
    const mins = Math.round(seconds / 60);
    if (mins < 60) return `${mins} min`;
    const h = Math.floor(mins / 60);
    return `${h} h ${mins % 60} min`;
  }
  const percent = $derived(
    status && status.total > 0 ? Math.round((status.built / status.total) * 100) : 0
  );
  // Narration is local-only. A build with no engine would produce silent decks,
  // so say so before the student spends ten minutes finding out.
  const noEngine = $derived(
    tts.xtts !== undefined && !tts.xtts?.available && !tts.piper?.available
  );

  export async function load() {
    if (!curriculumId) return;
    try {
      const m = await apiGet(`/api/learn/${curriculumId}/media`);
      assets = m.assets;
      tts = m.tts ?? {};
      voices = m.voices ?? [];
      quota = m.quota ?? null;
      if (!prefsApplied) {
        prefs = m.prefs ?? null;
        if (prefs?.voice) voice = prefs.voice;
        if (prefs?.speed != null) speed = String(prefs.speed);
        if (prefs?.detail_level) detailLevel = prefs.detail_level;
        prefsApplied = true;
      }
      // A saved voice that is no longer offered (uninstalled, premium key removed)
      // quietly goes back to the Settings default rather than failing the build.
      if (voice && !voices.some((v) => v.value === voice)) voice = '';
    } catch (e: any) {
      error = e?.message ?? 'Could not load presentations';
    }
  }

  export function assetFor(modIdx: number, lesIdx: number): LessonAsset | undefined {
    return assets.find(
      (a) => a.module_idx === modIdx && a.lesson_idx === lesIdx && a.kind === 'slides'
    );
  }

  export async function launch(a: LessonAsset) {
    if (!a.url) return;
    // Open through the hand-off route: a top-level navigation carrying a
    // one-time token, which the backend exchanges for a scoped cookie. The
    // deck's <audio> elements cannot carry an Authorization header, so this is
    // what lets narration be authenticated at all. Falls back to the direct URL
    // if the hand-off is unavailable (older backend, or the gate is off).
    let target = `${API_BASE}${a.url}`;
    try {
      const res = await apiPost(
        `/api/learn/${curriculumId}/lesson/${a.module_idx}/${a.lesson_idx}/media/${a.kind}/open`
      );
      if (res?.url) target = `${API_BASE}${res.url}`;
    } catch { /* fall through to the direct URL */ }
    window.open(target, '_blank', 'noopener');
  }

  export async function buildLesson(modIdx: number, lesIdx: number) {
    if (!curriculumId || building) return;
    error = '';
    try {
      status = await apiPost(
        `/api/learn/${curriculumId}/lesson/${modIdx}/${lesIdx}/media`,
        { kinds: ['slides'], voice: voice || null, speed: Number(speed),
          detail_level: detailLevel, ...themePayload() }
      );
      startPolling();
    } catch (e: any) {
      error = e?.message ?? 'Build failed to start';
    }
  }

  async function buildAll() {
    if (!curriculumId || building) return;
    error = '';
    try {
      status = await apiPost(`/api/learn/${curriculumId}/media/build`, {
        kinds: ['slides'],
        only_missing: onlyMissing,
        rebuild_stale: rebuildStale,
        voice: voice || null,
        speed: Number(speed),
        detail_level: detailLevel,
        ...themePayload()
      });
      startPolling();
    } catch (e: any) {
      error = e?.message ?? 'Build failed to start';
    }
  }

  async function cancel() {
    if (!curriculumId) return;
    try {
      status = await apiPost(`/api/learn/${curriculumId}/media/cancel`);
    } catch { /* the poll will catch up */ }
  }

  async function doDelete(list: LessonAsset[]) {
    confirmDelete = null;
    error = '';
    // Sequential, and per-asset rather than one bulk call: the existing endpoint
    // already carries the ownership check, and one failure must not abandon the
    // rest of the batch. Failures are collected and named, never swallowed.
    const failed: string[] = [];
    for (const a of list) {
      try {
        await apiDelete(
          `/api/learn/${curriculumId}/lesson/${a.module_idx}/${a.lesson_idx}/media/${a.kind}`
        );
      } catch {
        failed.push(a.title || `Module ${a.module_idx + 1} lesson ${a.lesson_idx + 1}`);
      }
    }
    selectedIds = [];
    await load();
    if (failed.length) {
      error = `Deleted ${list.length - failed.length} of ${list.length}. Failed: ${failed.join(', ')}`;
    }
  }

  /** What deleting this set actually frees, so the confirm can be concrete. */
  function deleteCost(list: LessonAsset[]): string {
    const mb = list.reduce((n, a) => n + (a.bytes || 0), 0) / 1048576;
    const mins = Math.round(list.reduce((n, a) => n + (a.duration_s || 0), 0) / 60);
    return `${mb.toFixed(1)} MB and ${mins} min of narration`;
  }

  function startPolling() {
    building = true;
    stopPolling();
    timer = setInterval(async () => {
      if (!curriculumId) return;
      try {
        status = await apiGet(`/api/learn/${curriculumId}/media/status`);
        // The status poll carries live storage figures; the build/cancel POST
        // replies do not, hence the field check rather than a plain truthiness one.
        if (status?.quota?.limit_mb !== undefined) quota = status.quota;
        if (!status?.running) {
          stopPolling();
          building = false;
          await load();
        }
      } catch {
        stopPolling();
        building = false;
      }
    }, 2000);
  }

  function stopPolling() {
    if (timer) clearInterval(timer);
    timer = null;
  }

  onDestroy(stopPolling);

  function fmtElapsed(s: number | null): string {
    if (s == null) return '';
    const m = Math.floor(s / 60);
    return m > 0 ? `${m}m ${s % 60}s` : `${s}s`;
  }

  const hasPremium = $derived(voices.some((v) => v.group === 'premium'));

  $effect(() => {
    if (curriculumId) load();
  });
  // Palettes are curriculum-independent, so they load once, on first expand.
  $effect(() => {
    if (expanded) loadThemes();
  });
  // Drop selections whose asset is gone (deleted, or a different curriculum).
  // Guarded by a length check so this never re-triggers itself.
  $effect(() => {
    const live = selectedIds.filter((id) => assets.some((a) => a.id === id));
    if (live.length !== selectedIds.length) selectedIds = live;
  });
</script>

<div class="card media-panel">
  <button class="panel-head" onclick={() => (expanded = !expanded)}>
    <span class="twist" class:open={expanded}>▸</span>
    <strong>Presentations</strong>
    <span class="muted small counts">
      {#if assets.length === 0}
        none built
      {:else}
        {readyCount} ready{#if staleCount}, {staleCount} outdated{/if}{#if failedCount}, {failedCount} failed{/if}
        · {totalMinutes} min · {totalMb.toFixed(1)} MB
      {/if}
    </span>
    {#if building}<span class="pill building-pill">building</span>{/if}
  </button>

  {#if expanded}
    <div class="panel-body">
      {#if noEngine}
        <p class="small warn">
          No narration engine is available — XTTS is unreachable at {tts.xtts?.url} and no
          Piper voice was found. Decks would build without audio.
        </p>
      {:else}
        <div class="controls">
          <label class="ctl">
            <span class="small muted">Voice</span>
            <select bind:value={voice} onchange={onVoiceChange} disabled={building}
                    aria-describedby={hasPremium ? 'deck-voice-cap' : undefined}>
              {#each voices.filter((v) => v.group === 'settings') as v (v.value)}
                <option value={v.value}>{v.label}</option>
              {:else}
                <option value="">Settings default</option>
              {/each}
              {#each VOICE_GROUPS as [group, heading] (group)}
                {@const list = voices.filter((v) => v.group === group)}
                {#if list.length}
                  <optgroup label={heading}>
                    {#each list as v (v.value)}
                      <option value={v.value}>{v.label}</option>
                    {/each}
                  </optgroup>
                {/if}
              {/each}
            </select>
          </label>
          <label class="ctl">
            <span class="small muted">Speed</span>
            <select bind:value={speed} onchange={onSpeedChange} disabled={building}>
              <option value="0.75">0.75×</option>
              <option value="0.85">0.85×</option>
              <option value="1">1× (normal)</option>
              <option value="1.15">1.15×</option>
              <option value="1.2">1.2×</option>
              <option value="1.25">1.25×</option>
              <option value="1.3">1.3×</option>
              <option value="1.5">1.5×</option>
            </select>
          </label>
          <label class="ctl">
            <span class="small muted">Detail level</span>
            <select bind:value={detailLevel} onchange={onDetailLevelChange} disabled={building}
                    title={detailLevel === 'curriculum_coverage'
                      ? 'Also guarantees every lesson objective is taught on a slide, even if a section didn\'t fully surface it.'
                      : 'Same detail as before — every section taught, nothing extra.'}>
              <option value="overview">Overview</option>
              <option value="curriculum_coverage">Full Curriculum Coverage</option>
            </select>
          </label>
          <label class="ctl-check">
            <input type="checkbox" bind:checked={onlyMissing} disabled={building} />
            <span class="small muted">Only missing</span>
          </label>
          <label class="ctl-check">
            <input type="checkbox" bind:checked={rebuildStale} disabled={building} />
            <span class="small muted">Rebuild outdated</span>
          </label>
          <button class="btn btn-primary" onclick={buildAll}
                  disabled={building || compiling || quota?.would_exceed}>
            {building ? 'Building…' : 'Build presentations'}
          </button>
          {#if building}
            <button class="btn" onclick={cancel}>Cancel</button>
          {/if}
        </div>
        {#if hasPremium}
          <p class="small muted" id="deck-voice-cap">
            Premium voices count against this site's daily spending limit; once it is reached,
            the rest of the narration uses Piper.
          </p>
        {/if}
        {#if quota?.would_exceed}
          <p class="small warn">
            Not enough storage: {quota.used_mb.toFixed(0)} MB of {quota.limit_mb.toFixed(0)} MB used,
            and this build needs about {quota.estimate_mb.toFixed(0)} MB more. Delete some
            presentations or raise the storage quota.
          </p>
        {:else if quota && quota.limit_mb > 0}
          <!-- White while a build is running: during those minutes it is a live
               readout of what the build is consuming, not background info. -->
          <p class="small" class:muted={!building} class:storage-live={building}>
            Storage: {quota.used_mb.toFixed(0)} of {quota.limit_mb.toFixed(0)} MB used{#if
              quota.estimate_mb > 0}{' · this build adds roughly ' + quota.estimate_mb.toFixed(0) + ' MB'}{/if}
          </p>
        {/if}
        {#if themes.length}
          <div class="theme-block">
            <div class="theme-head">
              <span class="small muted theme-label">Theme</span>
              <button class="link-btn tune-btn" onclick={() => (tuning = !tuning)}>
                {tuning ? 'Hide colours' : 'Fine-tune colours'}{#if tweakCount}&nbsp;({tweakCount}){/if}
              </button>
            </div>
            {#each [{ label: 'Dark', list: darkThemes }, { label: 'Light', list: lightThemes }] as group}
              {#if group.list.length}
                <div class="theme-row">
                  <span class="small muted mode-label">{group.label}</span>
                  {#each group.list as t (t.id)}
                    <button class="swatch" class:sel={t.id === themeId} title={t.description}
                            onclick={() => pickTheme(t.id)} disabled={building}>
                      <span class="chips">
                        {#each t.swatch as c}<span class="chip" style="background:{c}"></span>{/each}
                      </span>
                      <span class="sw-name">{t.name}</span>
                    </button>
                  {/each}
                </div>
              {/if}
            {/each}

            {#if tuning}
              <div class="tuner">
                <div class="pickers">
                  {#each tunable as [key, label] (key)}
                    <label class="pick">
                      <input type="color" value={effective[key]} disabled={building}
                             oninput={(e) => setColor(key, e.currentTarget.value)} />
                      <span class="small muted">{label}</span>
                    </label>
                  {/each}
                  {#if tweakCount}
                    <button class="link-btn reset-btn" onclick={resetColors}>
                      Reset to {themeName(themeId)}
                    </button>
                  {/if}
                </div>

                <!-- Live preview: the colours are the product here, so showing
                     them beats naming them. -->
                <div class="preview" style="background:{effective['bg']}; border-color:{effective['card-border']}">
                  <div class="pv-h" style="color:{effective['accent-primary-bright']}">Rule evaluation order</div>
                  <div class="pv-sub" style="color:{effective['accent-secondary']}">Module 3 · Lesson 2</div>
                  <ul class="pv-list">
                    {#each ['Ordered — top to bottom', 'First match decides'] as line}
                      <li style="color:{effective['text']}">
                        <span style="color:{effective['accent-primary']}">▹</span> {line}
                      </li>
                    {/each}
                  </ul>
                  <div class="pv-card"
                       style="background:{effective['card-bg']}; border-color:{effective['card-border']}; border-left-color:{effective['accent-primary']}">
                    <span style="color:{effective['text-dim']}">Narrated · advances on its own</span>
                  </div>
                </div>
              </div>
            {/if}
          </div>
        {/if}

        {#if compiling}
          <p class="small muted">Waiting for lesson compilation to finish.</p>
        {:else}
          <p class="small muted">
            Roughly 1–3 minutes per lesson. The build runs one lesson at a time.
          </p>
        {/if}
      {/if}

      {#if error}<p class="small error">{error}</p>{/if}

      {#if building && status}
        <div class="progress-header">
          <span class="small">Building: {status.built} / {status.total}</span>
          <span class="muted small">
            {#if status.elapsed_s != null}{fmtElapsed(status.elapsed_s)} · {/if}{percent}%
          </span>
        </div>
        <div class="progress-bar">
          <div class="progress-fill" class:pulsing={status.running} style="width: {percent}%"></div>
        </div>
        {#if status.current_lesson}
          <p class="small muted">
            <strong>{status.current_lesson}</strong>
            {#if status.current_stage} — {status.current_stage}{/if}
          </p>
        {/if}
      {/if}

      {#if assets.length > 0}
        <div class="rebuild-bar">
          <label class="ctl-check">
            <input type="checkbox" checked={allSelected} disabled={building} onchange={toggleAll} />
            <span class="small muted">
              {selectedIds.length ? `${selectedIds.length} selected` : 'Select all'}
            </span>
          </label>
          <button class="btn btn-small" disabled={building || compiling || !selectedIds.length}
                  onclick={() => askRebuild('selected')}>
            Rebuild selected{selectedIds.length ? ` (${selectedIds.length})` : ''}
          </button>
          <button class="btn btn-small" disabled={building || compiling}
                  onclick={() => askRebuild('all')}>
            Rebuild all ({assets.length})
          </button>
          <button class="btn btn-small btn-danger" disabled={building || !selectedIds.length}
                  onclick={() => (confirmDelete = selected)}>
            Delete selected{selectedIds.length ? ` (${selectedIds.length})` : ''}
          </button>
        </div>

        <ul class="asset-list">
          {#each assets as a (a.id)}
            <li class="asset-row" class:picked={selectedIds.includes(a.id)}>
              <input class="a-pick" type="checkbox" disabled={building}
                     checked={selectedIds.includes(a.id)} onchange={() => toggle(a)}
                     aria-label="Select {a.title || `lesson ${a.lesson_idx + 1}`} for rebuild" />
              <span class="a-status" class:ready={a.status === 'ready'} class:failed={a.status === 'failed'}></span>
              <span class="a-pos">M{a.module_idx + 1}·L{a.lesson_idx + 1}</span>
              <span class="a-title" title={a.title}>{a.title || `Lesson ${a.lesson_idx + 1}`}</span>
              {#if a.url}
                <button class="link-btn" onclick={() => launch(a)}>Open ▸</button>
              {:else}
                <span class="small muted">{a.status}</span>
              {/if}
              <span class="small muted a-meta">
                <!-- Explicit separator string: a newline before the `·` inside
                     the block gets swallowed and the space with it. -->
                {a.slide_count} slides · {Math.round(a.duration_s / 60)} min{#if a.theme}{' · ' + themeName(a.theme)}{/if}
              </span>
              {#if a.stale}<span class="pill stale-pill" title="The lesson changed after this was built">outdated</span>{/if}
              {#if a.detail_level === 'curriculum_coverage'}
                <span class="pill cov-pill" title="Built with every lesson objective guaranteed on a slide">full coverage</span>
              {/if}
              {#if a.warnings?.length}
                <span class="pill warn-pill" title={a.warnings.join('\n')}>{a.warnings.length} warning{a.warnings.length > 1 ? 's' : ''}</span>
              {/if}
              {#if a.error}<span class="pill fail-pill" title={a.error}>failed</span>{/if}
              <button class="link-btn danger" onclick={() => (confirmDelete = [a])} disabled={building}>Delete</button>
            </li>
          {/each}
        </ul>

        {#if playable.length}
          <div class="panel-total">
            <span><strong>{playable.length}</strong> presentation{playable.length === 1 ? '' : 's'}</span>
            <span><strong>{totalSlides}</strong> slides</span>
            <span><strong>{fmtRuntime(totalSeconds)}</strong> total runtime</span>
            <span class="muted">{totalMb.toFixed(1)} MB on disk</span>
          </div>
        {/if}
      {/if}
    </div>
  {/if}
</div>

<svelte:window onkeydown={(e) => {
  if (e.key !== 'Escape') return;
  if (confirmDelete) confirmDelete = null;
  if (confirmRebuild) confirmRebuild = null;
}} />

{#if confirmRebuild}
  <div class="modal-backdrop" role="presentation" onclick={(e) => { if (e.target === e.currentTarget) confirmRebuild = null; }}>
    <div class="modal card" role="dialog" aria-modal="true" aria-labelledby="rb-title"
         tabindex="-1" use:dialog={() => { confirmRebuild = null; }}>
      <h3 id="rb-title">
        Rebuild {confirmRebuild.mode === 'all' ? 'all presentations' : `${confirmRebuild.assets.length} presentation${confirmRebuild.assets.length === 1 ? '' : 's'}`}?
      </h3>
      <p class="small">
        {confirmRebuild.assets.length} lesson{confirmRebuild.assets.length === 1 ? '' : 's'} will be
        regenerated from scratch — slides and narration both. This replaces
        {rebuildCost(confirmRebuild.assets)} and takes roughly
        {confirmRebuild.assets.length}–{confirmRebuild.assets.length * 3} minutes, one lesson at a time.
        The current decks stay openable until each replacement is finished.
      </p>
      {#if activeTheme}
        <p class="small muted">
          Theme: <strong>{activeTheme.name}</strong>{#if tweakCount} with {tweakCount} colour tweak{tweakCount === 1 ? '' : 's'}{/if}.
        </p>
      {/if}
      <p class="small muted">
        Detail level: <strong>{detailLevel === 'curriculum_coverage' ? 'Full Curriculum Coverage' : 'Overview'}</strong>.
      </p>
      {#if confirmRebuild.assets.length > 1}
        <ul class="rb-list small muted">
          {#each confirmRebuild.assets.slice(0, 6) as a (a.id)}
            <li>{a.title || `Lesson ${a.lesson_idx + 1}`}</li>
          {/each}
          {#if confirmRebuild.assets.length > 6}
            <li>…and {confirmRebuild.assets.length - 6} more</li>
          {/if}
        </ul>
      {/if}
      <div class="modal-actions">
        <button class="btn" onclick={() => (confirmRebuild = null)}>Cancel</button>
        <button class="btn btn-primary" onclick={doRebuild}>Rebuild</button>
      </div>
    </div>
  </div>
{/if}

{#if confirmDelete}
  <div class="modal-backdrop" role="presentation" onclick={(e) => { if (e.target === e.currentTarget) confirmDelete = null; }}>
    <div class="modal card" role="dialog" aria-modal="true" aria-labelledby="del-title"
         tabindex="-1" use:dialog={() => { confirmDelete = null; }}>
      <h3 id="del-title">
        Delete {confirmDelete.length === 1
          ? 'presentation'
          : `${confirmDelete.length} presentations`}?
      </h3>
      {#if confirmDelete.length === 1}
        <p class="small">
          <strong>{confirmDelete[0].title || `Lesson ${confirmDelete[0].lesson_idx + 1}`}</strong>
          (Module {confirmDelete[0].module_idx + 1}, Lesson {confirmDelete[0].lesson_idx + 1}) —
          {confirmDelete[0].slide_count} slides and {Math.round(confirmDelete[0].duration_s / 60)} minutes
          of narration will be removed from disk. The lesson itself is not affected.
        </p>
      {:else}
        <p class="small">
          {confirmDelete.length} presentations will be removed from disk, freeing
          {deleteCost(confirmDelete)}. <strong>This cannot be undone</strong> — rebuilding
          them costs roughly {confirmDelete.length}–{confirmDelete.length * 3} minutes.
          The lessons themselves are not affected.
        </p>
        <ul class="rb-list small muted">
          {#each confirmDelete.slice(0, 6) as a (a.id)}
            <li>{a.title || `Lesson ${a.lesson_idx + 1}`}</li>
          {/each}
          {#if confirmDelete.length > 6}
            <li>…and {confirmDelete.length - 6} more</li>
          {/if}
        </ul>
      {/if}
      <div class="modal-actions">
        <button class="btn" onclick={() => (confirmDelete = null)}>Cancel</button>
        <button class="btn btn-danger" onclick={() => confirmDelete && doDelete(confirmDelete)}>
          Delete{confirmDelete.length > 1 ? ` ${confirmDelete.length}` : ''}
        </button>
      </div>
    </div>
  </div>
{/if}

<style>
  .media-panel { padding: 0; margin-bottom: 0.75rem; }
  .panel-head {
    display: flex; align-items: center; gap: 0.6rem;
    width: 100%; padding: 0.7rem 0.9rem;
    background: none; border: none; cursor: pointer;
    color: var(--text); text-align: left; font: inherit;
  }
  .panel-head:hover { background: var(--bg-alt); }
  .twist { color: var(--text-dim); transition: transform 0.15s ease; }
  .twist.open { transform: rotate(90deg); }
  .counts { margin-left: auto; }
  .panel-body { padding: 0 0.9rem 0.9rem; border-top: 1px solid var(--border); }
  .controls { display: flex; align-items: flex-end; gap: 0.8rem; flex-wrap: wrap; margin: 0.8rem 0 0.4rem; }
  .ctl { display: flex; flex-direction: column; gap: 0.2rem; }
  .ctl select {
    background: var(--bg-card); color: var(--text);
    border: 1px solid var(--border); border-radius: 6px; padding: 0.35rem 0.5rem;
  }
  .ctl-check { display: flex; align-items: center; gap: 0.35rem; }
  .theme-block { margin: 0.7rem 0 0.2rem; }
  .theme-head { display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.35rem; }
  .theme-row {
    display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap;
    margin-bottom: 0.35rem;
  }
  .theme-label { min-width: 3.2rem; }
  .mode-label { min-width: 3.2rem; font-size: 0.78rem; }
  .swatch {
    display: flex; align-items: center; gap: 0.45rem;
    padding: 0.3rem 0.55rem;
    background: var(--bg-card); color: var(--text);
    border: 1px solid var(--border); border-radius: 7px;
    cursor: pointer; font: inherit; font-size: 0.85rem;
  }
  .swatch:hover:not(:disabled) { border-color: var(--border-strong); }
  .swatch.sel { border-color: var(--accent); color: var(--accent); }
  .swatch:disabled { opacity: 0.55; cursor: default; }
  .chips { display: flex; border-radius: 3px; overflow: hidden; }
  .chip { width: 9px; height: 14px; }
  .sw-name { white-space: nowrap; }
  .tune-btn { margin-left: auto; font-size: 0.85rem; }
  .tuner {
    display: flex; gap: 1.2rem; flex-wrap: wrap; align-items: flex-start;
    margin-top: 0.7rem; padding-top: 0.7rem; border-top: 1px solid var(--border);
  }
  .pickers {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(6.6rem, 1fr));
    gap: 0.5rem 0.7rem; flex: 1 1 18rem;
  }
  .pick { display: flex; align-items: center; gap: 0.4rem; }
  .pick input[type='color'] {
    width: 1.6rem; height: 1.6rem; padding: 0;
    border: 1px solid var(--border); border-radius: 4px;
    background: none; cursor: pointer; flex: none;
  }
  /* Without these, the browser's own padding around the swatch dominates at
     this size and a near-black colour renders as a white box — the opposite of
     what the control is reporting. */
  .pick input[type='color']::-webkit-color-swatch-wrapper { padding: 0; }
  .pick input[type='color']::-webkit-color-swatch { border: none; border-radius: 3px; }
  .pick input[type='color']::-moz-color-swatch { border: none; border-radius: 3px; }
  .reset-btn { justify-self: start; align-self: center; font-size: 0.8rem; }
  .preview {
    flex: 0 0 15rem; border: 1px solid; border-radius: 8px;
    padding: 0.75rem 0.85rem; font-size: 0.72rem; line-height: 1.45;
  }
  .pv-h { font-family: Georgia, serif; font-size: 1rem; line-height: 1.2; }
  .pv-sub { font-size: 0.7rem; margin-bottom: 0.4rem; }
  .pv-list { list-style: none; padding: 0; margin: 0 0 0.5rem; }
  .pv-card { border: 1px solid; border-left-width: 3px; border-radius: 5px; padding: 0.35rem 0.5rem; }
  .storage-live { color: var(--text-bright); }
  .progress-header { display: flex; justify-content: space-between; margin-top: 0.6rem; }
  .progress-bar {
    height: 5px; background: var(--bg-alt); border-radius: 3px;
    overflow: hidden; margin: 0.3rem 0;
  }
  .progress-fill { height: 100%; background: var(--accent-dim); transition: width 0.3s ease; }
  .progress-fill.pulsing { animation: pulse 1.6s ease-in-out infinite; }
  @keyframes pulse { 50% { opacity: 0.55; } }
  .rebuild-bar {
    display: flex; align-items: center; gap: 0.6rem; flex-wrap: wrap;
    margin-top: 0.8rem; padding-top: 0.7rem;
    border-top: 1px solid var(--border);
  }
  .rebuild-bar .ctl-check { margin-right: auto; }
  .btn-small { padding: 0.25rem 0.6rem; font-size: 0.85rem; }
  .asset-list { list-style: none; padding: 0; margin: 0.4rem 0 0; }
  .asset-row {
    display: flex; align-items: center; gap: 0.55rem;
    padding: 0.3rem 0; border-top: 1px solid var(--border);
  }
  .asset-row.picked { background: var(--bg-alt); }
  .a-pick { flex: none; margin: 0; cursor: pointer; }
  .rb-list { margin: 0.4rem 0 0; padding-left: 1.1rem; }
  .a-status {
    width: 6px; height: 6px; border-radius: 50%;
    background: var(--text-dim); flex: none;
  }
  .a-status.ready { background: var(--success); }
  .a-status.failed { background: var(--danger); }
  .a-pos {
    font-variant-numeric: tabular-nums; min-width: 4.2rem;
    color: var(--text-dim); font-size: 0.8rem; flex: none;
  }
  .a-title {
    flex: 1 1 auto; min-width: 0;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .a-meta { flex: none; }
  .panel-total {
    display: flex; flex-wrap: wrap; gap: 1.1rem;
    margin-top: 0.6rem; padding-top: 0.55rem;
    border-top: 1px solid var(--border-strong);
    font-size: 0.85rem; color: var(--text-dim);
  }
  .panel-total strong { color: var(--text); font-variant-numeric: tabular-nums; }
  .link-btn {
    background: none; border: none; padding: 0; cursor: pointer;
    color: var(--accent); font: inherit;
  }
  .link-btn:hover { text-decoration: underline; }
  .link-btn.danger { color: var(--text-dim); }
  .link-btn.danger:hover { color: var(--danger); }
  .pill {
    font-size: 0.7rem; padding: 0.1rem 0.45rem; border-radius: 999px;
    border: 1px solid var(--border); color: var(--text-dim);
  }
  .stale-pill { border-color: var(--warning); color: var(--warning); }
  .cov-pill { border-color: var(--accent); color: var(--accent); }
  .warn-pill { border-color: var(--border-strong); }
  .fail-pill { border-color: var(--danger); color: var(--danger); }
  .building-pill { border-color: var(--accent-dim); color: var(--accent); }
  .warn { color: var(--warning); }
  .error { color: var(--danger); }
  .modal-backdrop {
    position: fixed; inset: 0; background: var(--overlay);
    display: flex; align-items: center; justify-content: center; z-index: 100;
  }
  .modal { max-width: 30rem; padding: 1.2rem; }
  .modal h3 { margin: 0 0 0.5rem; }
  .modal-actions { display: flex; justify-content: flex-end; gap: 0.6rem; margin-top: 1rem; }
  .btn-danger { border-color: var(--danger); color: var(--danger); }
</style>
