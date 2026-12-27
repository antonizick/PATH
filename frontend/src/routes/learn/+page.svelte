<script lang="ts">
  import { dialog, clicks } from '$lib/dom';
  import { onMount, onDestroy } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { apiGet, apiPost, apiPut, apiUpload, apiDownload, streamChat, pollJob, API_BASE } from '$lib/api';
  import { renderMarkdown } from '$lib/markdown';
  import { curriculumGroups } from '$lib/curricula';
  import { user } from '$lib/stores';
  import LessonMedia from '$lib/LessonMedia.svelte';
  import type { LessonAsset, BuildStatus } from '$lib/LessonMedia.svelte';

  // lucent: single-page layout ceiling — split into components if complexity grows

  interface LessonSummary {
    module_idx: number;
    lesson_idx: number;
    title: string;
    status: string;
    completed: boolean;
  }
  interface ModuleNav {
    title: string;
    module_idx: number;
    lessons: LessonSummary[];
  }
  interface CurriculumNav {
    curriculum_id: number;
    title: string;
    modules: ModuleNav[];
  }
  interface LessonDetail {
    id: number;
    curriculum_id: number;
    module_idx: number;
    lesson_idx: number;
    title: string;
    body: string;
    citations: { source_id?: number; quote?: string; url?: string }[];
    model: string;
    version: number;
    status: string;
    completed: boolean;
    edited: boolean;
  }
  interface CompileStatus {
    curriculum_id: number;
    running: boolean;
    total: number;
    compiled: number;
    skipped: number;
    failed: number;
    current_lesson: string | null;
    current_stage: string | null;
    elapsed_s: number | null;
    lessons: { module_idx: number; lesson_idx: number; title: string; status: string; skipped: boolean }[];
  }

  let mediaPanel = $state<LessonMedia | null>(null);
  let mediaAssets = $state<LessonAsset[]>([]);
  let mediaBuilding = $state(false);
  let mediaStatus = $state<BuildStatus | null>(null);
  // Presentations picked on the tile, by asset id. Empty -> exports use every
  // deck; non-empty -> Export Video / Export Slides scope to just these.
  let mediaSelectedIds = $state<number[]>([]);

  /** Asset ids -> their lesson ids, deduped. Empty selection -> null (no filter). */
  function selectedLessonIds(): number[] | null {
    if (!mediaSelectedIds.length) return null;
    const ids = mediaAssets
      .filter((a) => mediaSelectedIds.includes(a.id))
      .map((a) => a.lesson_id);
    return [...new Set(ids)];
  }
  let curricula = $state<any[]>([]);
  const curriculumOpts = $derived(curriculumGroups(curricula));
  let curriculumId = $state<number | null>(null);
  let nav = $state<CurriculumNav | null>(null);
  let lesson = $state<LessonDetail | null>(null);
  const lessonDeck = $derived(
    lesson
      ? mediaAssets.find(
          (a) =>
            a.module_idx === lesson!.module_idx &&
            a.lesson_idx === lesson!.lesson_idx &&
            a.kind === 'slides' &&
            !!a.url
        )
      : undefined
  );
  const hasAnyDeck = $derived(mediaAssets.some((a) => a.kind === 'slides' && !!a.url));

  // ── Video export (Phase 5) ──────────────────────────────────────────────
  // Ephemeral on the backend: nothing is written to a persistent asset row,
  // so there is no "already built" state to reflect here — every click
  // renders fresh and the file is gone from the server the moment it lands
  // in the browser's downloads.
  interface VideoExportStatus {
    running: boolean;
    ready: boolean;
    total: number;
    done: number;
    current_lesson: string | null;
    current_stage: string | null;
    elapsed_s: number;
    eta_s: number | null;
    error: string | null;
  }
  let videoExporting = $state(false);
  let videoExportStatus = $state<VideoExportStatus | null>(null);
  let videoExportError = $state('');
  let exportMessage = $state('');
  let exportWithProgress = $state(false);
  async function exportFile(path: string) {
    exportMessage = '';
    try { await apiDownload(path); } catch (e: any) { exportMessage = e?.message ?? 'Export failed'; }
  }
  let videoExportTimer: ReturnType<typeof setInterval> | null = null;

  function fmtDuration(seconds: number): string {
    const s = Math.round(seconds);
    const m = Math.floor(s / 60);
    return m > 0 ? `${m}m ${s % 60}s` : `${s}s`;
  }

  function stopVideoExportPoll() {
    if (videoExportTimer) clearInterval(videoExportTimer);
    videoExportTimer = null;
  }

  async function exportVideo() {
    if (!curriculumId || videoExporting) return;
    videoExporting = true;
    videoExportError = '';
    videoExportStatus = null;
    try {
      const lessonIds = selectedLessonIds();
      videoExportStatus = await apiPost(
        `/api/learn/${curriculumId}/media/video-export`,
        lessonIds ? { lesson_ids: lessonIds } : undefined
      );
      await new Promise<void>((resolve, reject) => {
        stopVideoExportPoll();
        videoExportTimer = setInterval(async () => {
          try {
            const st: VideoExportStatus = await apiGet(`/api/learn/${curriculumId}/media/video-export/status`);
            videoExportStatus = st;
            if (!st.running) {
              stopVideoExportPoll();
              if (st.error && st.error !== 'Cancelled') reject(new Error(st.error));
              else resolve();
            }
          } catch (e) {
            stopVideoExportPoll();
            reject(e);
          }
        }, 2000);
      });
      if (videoExportStatus?.ready) {
        videoExportStatus = { ...videoExportStatus, current_stage: 'Downloading…' };
        await apiDownload(`/api/learn/${curriculumId}/media/video-export/download`, 'course.mp4');
      }
    } catch (e: any) {
      videoExportError = e?.message ?? 'Video export failed';
    } finally {
      videoExporting = false;
      videoExportStatus = null;
    }
  }

  async function cancelVideoExport() {
    if (!curriculumId) return;
    try {
      await apiPost(`/api/learn/${curriculumId}/media/video-export/cancel`);
    } catch { /* the poll will catch up */ }
  }

  let loading = $state(true);
  let compiling = $state(false);
  let compileStatus = $state<CompileStatus | null>(null);
  let compileError = $state('');
  let gapFill = $state(true);
  let regenerating = $state(false);
  let regenProgress = $state<{ stage: string; message: string; pct: number; elapsed_s?: number } | null>(null);
  let regenError = $state('');
  let pollTimer: ReturnType<typeof setInterval> | null = null;
  let showCompileConfirm = $state(false);
  let compileBuildSlides = $state(false);

  // Docked professor
  let profMessages = $state<{ role: string; content: string }[]>([]);
  let profDraft = $state('');
  let profStreaming = $state(false);
  let profSessionId = $state<number | null>(null);
  let profListEl = $state<HTMLDivElement | null>(null);
  let showProf = $state(false);
  let widened = $state(false);

  onMount(async () => {
    try {
      curricula = await apiGet('/api/curricula');
      const q = $page.url.searchParams.get('curriculum');
      // One curriculum (a fresh install with the demo course): open it, no picking needed.
      const only = curricula.length === 1 ? curricula[0].id : null;
      if (q || only) {
        curriculumId = q ? Number(q) : only;
        await loadNav();
        if (!q && nav) {
          // ...and its first unfinished lesson, so the slides are one click away.
          const next = nav.modules.flatMap((m) => m.lessons)
            .find((l) => l.status === 'ready' && !l.completed);
          if (next) await selectLesson(next.module_idx, next.lesson_idx);
        }
      }
    } catch {
      // Curricula endpoint failed — show empty state
    } finally {
      loading = false;
    }
  });

  onDestroy(() => { stopPolling(); stopTts(); });

  function stopPolling() {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  }

  let pollFailStreak = 0;

  async function pollCompileStatus() {
    if (!curriculumId) return;
    try {
      const status: CompileStatus = await apiGet(`/api/learn/compile/${curriculumId}/status`);
      pollFailStreak = 0;
      compileStatus = status;
      await loadNav();
      if (!status.running) {
        stopPolling();
        compiling = false;
        await mediaPanel?.load();
      }
    } catch {
      pollFailStreak++;
      if (pollFailStreak >= 3) {
        stopPolling();
        compiling = false;
        compileError = 'Lost connection to the server. The compile may still be running — click Retry to check.';
      }
    }
  }

  async function loadNav() {
    if (!curriculumId) { nav = null; return; }
    try {
      nav = await apiGet(`/api/learn/${curriculumId}`);
    } catch {
      nav = null;
    }
  }

  async function selectCurriculum() {
    lesson = null;
    compileStatus = null;
    compileError = '';
    resetProf();
    stopPolling();
    compiling = false;
    await loadNav();
  }

  async function compile() {
    if (!curriculumId || compiling) return;
    compiling = true;
    compileStatus = null;
    compileError = '';
    try {
      compileStatus = await apiPost(`/api/learn/compile/${curriculumId}`, {
        gap_fill: gapFill,
        build_slides: compileBuildSlides
      });
      // Start polling for progress
      pollTimer = setInterval(pollCompileStatus, 2000);
    } catch (e: any) {
      compileError = e?.message ?? 'Compile failed. Is the backend running? Is Ollama up?';
      compiling = false;
    }
  }

  async function selectLesson(modIdx: number, lesIdx: number) {
    if (!curriculumId) return;
    try {
      lesson = await apiGet(`/api/learn/${curriculumId}/lesson/${modIdx}/${lesIdx}`);
      showRegenInput = false;
      editing = false;
      resetProf();
    } catch {
      lesson = null;
    }
  }

  let regenModIdx = $state<number | null>(null);
  let regenLesIdx = $state<number | null>(null);
  let showRegenInput = $state(false);
  let regenGuidance = $state('');

  // Manual lesson editing
  let editing = $state(false);
  let editDraft = $state('');
  let savingEdit = $state(false);
  let editError = $state('');
  let editTextarea = $state<HTMLTextAreaElement | null>(null);
  let imgInput = $state<HTMLInputElement | null>(null);

  function startEdit() {
    if (!lesson) return;
    editDraft = lesson.body;
    editError = '';
    editing = true;
  }

  async function saveEdit() {
    if (!lesson || !curriculumId || savingEdit) return;
    savingEdit = true;
    editError = '';
    try {
      await apiPut(
        `/api/learn/${curriculumId}/lesson/${lesson.module_idx}/${lesson.lesson_idx}/body`,
        { body: editDraft }
      );
      lesson.body = editDraft;
      lesson.edited = true;
      editing = false;
    } catch (e: any) {
      editError = e?.message ?? 'Save failed';
    } finally {
      savingEdit = false;
    }
  }

  async function insertImage(e: Event) {
    const input = e.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    editError = '';
    try {
      const res = await apiUpload('/api/learn/media', file);
      const alt = file.name.replace(/\.[^.]+$/, '');
      const md = `\n![${alt}](${res.url})\n`;
      const pos = editTextarea?.selectionStart ?? editDraft.length;
      editDraft = editDraft.slice(0, pos) + md + editDraft.slice(pos);
    } catch (err: any) {
      editError = err?.message ?? 'Image upload failed';
    }
  }

  async function regenerateLesson() {
    if (!lesson || !curriculumId || regenerating) return;
    if (lesson.edited && !confirm('This lesson has manual edits — regenerating will overwrite them. Continue?')) {
      showRegenInput = false;
      return;
    }
    editing = false;
    showRegenInput = false;
    regenerating = true;
    regenModIdx = lesson.module_idx;
    regenLesIdx = lesson.lesson_idx;
    regenProgress = null;
    regenError = '';
    try {
      const jobRes = await apiPost(
        `/api/learn/${curriculumId}/lesson/${lesson.module_idx}/${lesson.lesson_idx}/regenerate/async`,
        { gap_fill: gapFill, guidance: regenGuidance.trim() || null }
      );
      await loadNav();
      await pollJob(
        jobRes.job_id,
        (_status, progress) => { if (progress) regenProgress = progress; },
        2000,
        7200000,
        '/api/learn/regenerate/job'
      );
      regenProgress = null;
      regenGuidance = '';
      await selectLesson(lesson.module_idx, lesson.lesson_idx);
      await loadNav();
    } catch (e: any) {
      regenError = e?.message ?? 'Regeneration failed';
      regenProgress = null;
      await loadNav();
    } finally {
      regenerating = false;
      regenModIdx = null;
      regenLesIdx = null;
    }
  }

  function isRegenerating(modIdx: number, lesIdx: number): boolean {
    return regenerating && regenModIdx === modIdx && regenLesIdx === lesIdx;
  }

  async function toggleComplete() {
    if (!lesson || !curriculumId) return;
    const newVal = !lesson.completed;
    await apiPut(
      `/api/learn/${curriculumId}/lesson/${lesson.module_idx}/${lesson.lesson_idx}/progress`,
      { completed: newVal }
    );
    lesson.completed = newVal;
    // Update nav sidebar
    if (nav) {
      for (const m of nav.modules) {
        for (const l of m.lessons) {
          if (l.module_idx === lesson.module_idx && l.lesson_idx === lesson.lesson_idx) {
            l.completed = newVal;
          }
        }
      }
    }
  }

  function renderMd(src: string): string {
    // Uploaded lesson images live on the backend; rewrite to its origin
    return renderMarkdown(src).replaceAll('src="/media/', `src="${API_BASE}/media/`);
  }

  // ── Docked Professor ──────────────────────────────────────────────────────
  function resetProf() {
    profSessionId = null;
    profMessages = [];
    if (lesson) {
      profMessages = [{
        role: 'assistant',
        content: `I'm your Professor for this lesson: "${lesson.title}". Ask me anything about what you're reading.`
      }];
    }
  }

  function profAutoscroll() {
    if (profListEl) profListEl.scrollTop = profListEl.scrollHeight;
  }

  async function profSend() {
    const text = profDraft.trim();
    if (!text || profStreaming) return;
    profDraft = '';
    profMessages = [...profMessages, { role: 'user', content: text }, { role: 'assistant', content: '' }];
    const idx = profMessages.length - 1;
    profStreaming = true;
    profAutoscroll();

    const history = profMessages.slice(0, -1).map(m => ({ role: m.role, content: m.content }));
    try {
      const result = await streamChat(
        '/api/professor/chat',
        {
          curriculum_id: curriculumId,
          session_id: profSessionId,
          messages: history,
          personality: 'direct',
          lesson_context: lesson?.body ?? null
        },
        (delta) => {
          profMessages[idx].content += delta;
          profAutoscroll();
        }
      );
      if (result.session_id != null) profSessionId = result.session_id;
    } catch (e) {
      profMessages[idx].content += `\n\nError: ${e instanceof Error ? e.message : 'stream error'}`;
    } finally {
      profStreaming = false;
    }
  }

  function profOnKey(e: KeyboardEvent) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      profSend();
    }
  }

  function formatElapsed(seconds: number): string {
    if (seconds < 60) return `${seconds}s`;
    const m = Math.floor(seconds / 60);
    const s = seconds % 60;
    return s > 0 ? `${m}m ${s}s` : `${m}m`;
  }

  function retryCompile() {
    compileError = '';
    pollFailStreak = 0;
    compile();
  }

  // Flat ordered lesson list + prev/next for widened nav
  const flatLessons = $derived(
    nav ? nav.modules.flatMap(m => m.lessons) : []
  );
  const curIdx = $derived(
    lesson ? flatLessons.findIndex(l => l.module_idx === lesson!.module_idx && l.lesson_idx === lesson!.lesson_idx) : -1
  );
  const prevLesson = $derived(curIdx > 0 ? flatLessons[curIdx - 1] : null);
  const nextLesson = $derived(curIdx >= 0 && curIdx < flatLessons.length - 1 ? flatLessons[curIdx + 1] : null);

  // Derived progress percentage
  const compilePercent = $derived(
    compileStatus && compileStatus.total > 0
      ? Math.round((compileStatus.compiled / compileStatus.total) * 100)
      : 0
  );

  // ── TTS ──────────────────────────────────────────────────────────────────
  const ttsSupported = typeof window !== 'undefined' && 'speechSynthesis' in window;
  let ttsMode = $state<'off' | 'click' | 'auto'>('off');
  let ttsSpeaking = $state(false);
  let ttsPaused = $state(false);
  let ttsCurrentIdx = $state(-1);
  let ttsRate = $state(1.2);
  let ttsVoices = $state<SpeechSynthesisVoice[]>([]);
  let ttsVoiceName = $state('');
  let lessonBodyEl = $state<HTMLElement | null>(null);

  interface TtsSection { name: string; text: string; }
  let ttsSections = $state<TtsSection[]>([]);

  $effect(() => {
    if (!ttsSupported) return;
    function loadVoices() {
      const en = window.speechSynthesis.getVoices().filter(v => v.lang.startsWith('en'));
      if (!en.length) return;
      ttsVoices = en;
      if (!ttsVoiceName) {
        const zira = en.find(v => v.name.includes('Zira'));
        ttsVoiceName = (zira ?? en[0]).name;
      }
    }
    loadVoices();
    window.speechSynthesis.addEventListener('voiceschanged', loadVoices);
    return () => window.speechSynthesis.removeEventListener('voiceschanged', loadVoices);
  });

  function voiceLabel(v: SpeechSynthesisVoice): string {
    return v.name
      .replace(/^Microsoft\s+/, '')
      .replace(/\s+Online\s+\(Natural\).*/i, '')
      .replace(/\s+Desktop.*/i, '')
      .replace(/\s+-\s+.*/, '')
      .trim();
  }

  // Build sections and mark DOM elements in one pass so indices always match.
  // h1–h4 start new sections; content before the first heading becomes section 0 if non-empty.
  function buildTtsSections(container: HTMLElement): TtsSection[] {
    container.querySelectorAll('[data-tts-section]').forEach(el => {
      delete (el as HTMLElement).dataset.ttsSection;
    });

    type Group = { marker: Element; name: string; buf: string[] };
    const groups: Group[] = [];
    let cur: Group | null = null;
    const HEADING = new Set(['H1', 'H2', 'H3', 'H4']);

    for (const child of Array.from(container.children)) {
      const text = child.tagName === 'PRE' ? '' : (child.textContent?.trim() ?? '');
      if (HEADING.has(child.tagName)) {
        if (cur) groups.push(cur);
        cur = { marker: child, name: text, buf: [text] };
      } else if (cur) {
        if (text) cur.buf.push(text);
      } else if (text) {
        // Intro content before first heading
        cur = { marker: child, name: '', buf: [text] };
      }
    }
    if (cur) groups.push(cur);

    return groups
      .filter(g => g.buf.join(' ').trim())
      .map((g, idx) => {
        (g.marker as HTMLElement).dataset.ttsSection = String(idx);
        return { name: g.name, text: g.buf.join(' ') };
      });
  }

  $effect(() => {
    if (!lessonBodyEl) return;
    const body = lesson?.body;
    stopTts();
    if (!body) { ttsSections = []; return; }
    ttsSections = buildTtsSections(lessonBodyEl);
  });

  function highlightSection(idx: number) {
    if (!lessonBodyEl) return;
    lessonBodyEl.querySelectorAll('[data-tts-section]').forEach(el => el.classList.remove('tts-active'));
    if (idx >= 0) {
      const el = lessonBodyEl.querySelector(`[data-tts-section="${idx}"]`);
      el?.classList.add('tts-active');
      el?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }

  function speakSection(idx: number) {
    if (!ttsSupported || idx < 0 || idx >= ttsSections.length) {
      ttsSpeaking = false;
      ttsCurrentIdx = -1;
      highlightSection(-1);
      return;
    }
    ttsCurrentIdx = idx;
    highlightSection(idx);
    window.speechSynthesis.cancel();
    const utt = new SpeechSynthesisUtterance(ttsSections[idx].text);
    utt.rate = ttsRate;
    const voice = ttsVoices.find(v => v.name === ttsVoiceName);
    if (voice) utt.voice = voice;
    utt.onend = () => {
      if (ttsMode === 'auto') {
        speakSection(idx + 1);
      } else {
        ttsSpeaking = false;
        ttsCurrentIdx = -1;
        highlightSection(-1);
      }
    };
    utt.onerror = () => { ttsSpeaking = false; ttsCurrentIdx = -1; };
    ttsSpeaking = true;
    ttsPaused = false;
    window.speechSynthesis.speak(utt);
  }

  function stopTts() {
    if (ttsSupported) window.speechSynthesis.cancel();
    ttsSpeaking = false;
    ttsPaused = false;
    ttsCurrentIdx = -1;
    highlightSection(-1);
  }

  function pauseResumeTts() {
    if (!ttsSupported) return;
    if (ttsPaused) {
      window.speechSynthesis.resume();
      ttsPaused = false;
    } else {
      window.speechSynthesis.pause();
      ttsPaused = true;
    }
  }

  function cycleTtsMode() {
    stopTts();
    if (ttsMode === 'off') ttsMode = 'click';
    else if (ttsMode === 'click') ttsMode = 'auto';
    else ttsMode = 'off';
  }

  function handleBodyClick(e: MouseEvent) {
    if (ttsMode !== 'click' || !lessonBodyEl) return;
    const headings = Array.from(lessonBodyEl.querySelectorAll('[data-tts-section]'));
    if (!headings.length) return;
    const clickY = e.clientY;
    let matchIdx = 0;
    for (const h of headings) {
      if (h.getBoundingClientRect().top <= clickY) {
        matchIdx = parseInt((h as HTMLElement).dataset.ttsSection ?? '0', 10);
      }
    }
    speakSection(matchIdx);
  }

  const ttsCurrentName = $derived(
    ttsCurrentIdx >= 0 && ttsCurrentIdx < ttsSections.length
      ? ttsSections[ttsCurrentIdx].name
      : ''
  );
</script>

<div class="learn-header">
  <h1>Learn</h1>
  <div class="controls">
    <select class="input sel" aria-label="Curriculum" bind:value={curriculumId} onchange={selectCurriculum}>
      <option value={null}>Select a curriculum</option>
      <optgroup label="Recent">
        {#each curriculumOpts.recent as c}<option value={c.id}>{c.title}</option>{/each}
      </optgroup>
      <optgroup label="All curriculums (A–Z)">
        {#each curriculumOpts.all as c}<option value={c.id}>{c.title}</option>{/each}
      </optgroup>
    </select>
    {#if curriculumId}
      <button class="btn" onclick={() => goto('/designer?edit=' + curriculumId)}>Edit</button>
      <label class="gap-fill-toggle">
        <input type="checkbox" bind:checked={gapFill} />
        <span class="small muted">Auto research</span>
      </label>
      <button class="btn btn-primary" onclick={() => showCompileConfirm = true} disabled={compiling}>
        {compiling ? 'Compiling...' : 'Compile Lessons'}
      </button>
      <div class="export-btns">
        <button class="btn btn-export" onclick={() => apiDownload(`/api/export/curriculum/${curriculumId}/md`)}>Export MD</button>
        <button class="btn btn-export" onclick={() => apiDownload(`/api/export/curriculum/${curriculumId}/pdf`)}>Export PDF</button>
        <button class="btn btn-export"
                title="Download this curriculum's test questions as an Anki deck (.apkg)"
                onclick={() => exportFile(`/api/export/curriculum/${curriculumId}/anki`)}>Export Anki</button>
        <button class="btn btn-export"
                title="Download a JSON copy that PATH can import again (Dashboard → Import)"
                onclick={() => exportFile(`/api/export/curriculum/${curriculumId}/json?include_progress=${exportWithProgress}`)}>Export JSON</button>
        <label class="gap-fill-toggle" title="Also include your review cards and test results in the JSON file">
          <input type="checkbox" bind:checked={exportWithProgress} />
          <span class="small muted">with my progress</span>
        </label>
        {#if hasAnyDeck}
          <button class="btn btn-export" disabled={videoExporting}
                  title={mediaSelectedIds.length
                    ? `Render the ${mediaSelectedIds.length} selected presentation(s) into one narrated video`
                    : "Render every lesson's presentation and combine them into one narrated course video"}
                  onclick={exportVideo}>
            {videoExporting ? 'Exporting…' : mediaSelectedIds.length ? `Export Video (${mediaSelectedIds.length})` : 'Export Video'}
          </button>
          <button class="btn btn-export"
                  title={mediaSelectedIds.length
                    ? `Download the ${mediaSelectedIds.length} selected narrated deck(s) as a self-contained ZIP`
                    : 'Download every narrated deck in this curriculum as a self-contained ZIP'}
                  onclick={() => {
                    const lessonIds = selectedLessonIds();
                    const qs = lessonIds ? `?${lessonIds.map((id) => `lesson_ids=${id}`).join('&')}` : '';
                    apiDownload(`/api/export/curriculum/${curriculumId}/slides${qs}`, 'presentations.zip');
                  }}>{mediaSelectedIds.length ? `Export Slides (${mediaSelectedIds.length})` : 'Export Slides'}</button>
        {/if}
      </div>
    {/if}
  </div>
  {#if exportMessage}<p class="error" role="alert">{exportMessage}</p>{/if}
  {#if videoExporting || videoExportError}
    <div class="video-export-progress">
      {#if videoExportError}
        <p class="small error">{videoExportError}</p>
      {:else if videoExportStatus}
        <div class="progress-header">
          <span class="small">
            {#if videoExportStatus.total > 0}
              Rendering video: lesson {Math.min(videoExportStatus.done + 1, videoExportStatus.total)} of {videoExportStatus.total}
            {:else}
              Starting video export…
            {/if}
          </span>
          <span class="muted small">
            {fmtDuration(videoExportStatus.elapsed_s)} elapsed
            {#if videoExportStatus.eta_s != null}&nbsp;·&nbsp;~{fmtDuration(videoExportStatus.eta_s)} remaining{/if}
          </span>
        </div>
        <div class="progress-bar">
          <div class="progress-fill pulsing"
               style="width: {videoExportStatus.total > 0 ? Math.round((videoExportStatus.done / videoExportStatus.total) * 100) : 4}%"></div>
        </div>
        <div class="progress-header">
          <span class="small muted">
            {#if videoExportStatus.current_lesson}
              <strong>{videoExportStatus.current_lesson}</strong>{#if videoExportStatus.current_stage} — {videoExportStatus.current_stage}{/if}
            {:else}
              Combining lessons into one video…
            {/if}
          </span>
          <button class="link-btn-export" onclick={cancelVideoExport}>Cancel</button>
        </div>
      {/if}
    </div>
  {/if}
</div>

{#if loading}
  <p class="muted">Loading...</p>
{:else if curricula.length === 0}
  <div class="card empty-state">
    <h2>Nothing to learn yet</h2>
    <p>Tell PATH what you want to learn in the <a href="/designer">Curriculum Designer</a>: it plans the
      lessons with you, finds sources, and then teaches them here, with narrated slides and an AI tutor.</p>
    {#if $user?.role === 'admin'}
      <p class="muted small">Want to see it working first? Add the short demo course from a terminal in the
        PATH folder: <code>./manage.sh demo install</code></p>
    {/if}
  </div>
{:else if !curriculumId}
  <div class="card empty-state">
    <p>Select a curriculum above to start learning, or <a href="/designer">design one first</a>.</p>
  </div>
{:else}
  {#if compileError}
    <div class="card error-banner">
      <p class="error">{compileError}</p>
      <p class="muted small">Check that the backend is running and that the AI provider is reachable (an admin can see its status under Admin → Model Router).</p>
      <button class="btn btn-primary" onclick={retryCompile} disabled={compiling}>Retry compilation</button>
    </div>
  {/if}

  <!-- Compile progress bar -->
  {#if compiling && compileStatus}
    <div class="card compile-progress">
      <div class="progress-header">
        <span>Compiling: {compileStatus.compiled} / {compileStatus.total} lessons</span>
        <div class="progress-right">
          {#if compileStatus.elapsed_s != null}
            <span class="muted elapsed">{formatElapsed(compileStatus.elapsed_s)}</span>
          {/if}
          <span class="muted">{compilePercent}%</span>
        </div>
      </div>
      <div class="progress-bar">
        <div class="progress-fill" class:pulsing={compileStatus.running} style="width: {compilePercent}%"></div>
      </div>
      {#if compileStatus.current_lesson}
        <p class="small muted compile-stage">
          <strong>{compileStatus.current_lesson}</strong>
          {#if compileStatus.current_stage} — {compileStatus.current_stage}{/if}
        </p>
      {/if}
      {#if compileStatus.failed > 0}
        <p class="small error">{compileStatus.failed} lesson(s) failed</p>
      {/if}
    </div>
  {/if}

  <LessonMedia bind:this={mediaPanel} bind:assets={mediaAssets} bind:building={mediaBuilding}
               bind:status={mediaStatus} bind:selectedIds={mediaSelectedIds} {curriculumId} {compiling} />

  <div class="learn-layout" class:widened>
    <!-- Sidebar: module/lesson tree -->
    <aside class="sidebar card">
      {#if nav && nav.modules.length > 0}
        {#each nav.modules as mod}
          <div class="module">
            <div class="mod-title">{mod.title}</div>
            {#each mod.lessons as l}
              {@const regen = isRegenerating(l.module_idx, l.lesson_idx)}
              <button
                class="lesson-btn"
                class:active={lesson?.module_idx === l.module_idx && lesson?.lesson_idx === l.lesson_idx}
                class:ready={l.status === 'ready' && !regen}
                class:pending={l.status === 'pending'}
                class:compiling={l.status === 'compiling' || regen}
                class:failed={l.status === 'failed' && !regen}
                onclick={() => (l.status === 'ready' || l.status === 'failed' || l.status === 'compiling' || regen) && selectLesson(l.module_idx, l.lesson_idx)}
                disabled={l.status === 'pending'}
              >
                <span class="check">{l.completed && !regen ? '✓' : (l.status === 'compiling' || regen) ? '⟳' : '○'}</span>
                <span class="ltitle">{l.title}</span>
                {#if regen}<span class="pill compiling-pill">regenerating</span>
                {:else if l.status === 'pending'}<span class="pill">pending</span>
                {:else if l.status === 'compiling'}<span class="pill compiling-pill">compiling</span>
                {:else if l.status === 'failed'}<span class="pill fail-pill">failed</span>
                {/if}
              </button>
              {#if l.status === 'ready'}
                {@const asset = mediaAssets.find((a) => a.module_idx === l.module_idx && a.lesson_idx === l.lesson_idx && a.kind === 'slides')}
                <div class="media-chips">
                  {#if asset?.url}
                    {#if asset.stale}
                      <button class="chip chip-stale" title="The lesson changed after this deck was built"
                              onclick={() => mediaPanel?.buildLesson(l.module_idx, l.lesson_idx)}>rebuild</button>
                    {/if}
                  {:else if asset?.status === 'building'}
                    <span class="chip chip-busy">building…</span>
                  {:else if asset?.status === 'failed'}
                    <button class="chip chip-fail" title={asset.error ?? 'Build failed'}
                            onclick={() => mediaPanel?.buildLesson(l.module_idx, l.lesson_idx)}>retry slides</button>
                  {/if}
                </div>
              {/if}
            {/each}
          </div>
        {/each}
      {:else}
        <p class="muted">No structure yet. <a href="/designer">Design the curriculum</a>, then compile.</p>
      {/if}
    </aside>

    <!-- Main pane: lesson content + professor -->
    <div class="main-pane">
      {#if lesson}
        <!-- Docked Professor panel (at top, above everything) -->
        {#if showProf}
          <div class="professor-dock card">
            <div class="dock-header">
              <h3>Professor</h3>
              <button class="btn" onclick={() => showProf = false}>Close</button>
            </div>
            <div class="prof-chat chat list" bind:this={profListEl}>
              {#each profMessages as m}
                <div class="msg {m.role}">{m.content}{#if profStreaming && m === profMessages[profMessages.length - 1] && m.role === 'assistant'}<span class="caret">|</span>{/if}</div>
              {/each}
            </div>
            <div class="composer">
              <textarea class="input" rows="2" bind:value={profDraft} onkeydown={profOnKey}
                placeholder="Ask about this lesson..." disabled={profStreaming}></textarea>
              <button class="btn btn-primary" onclick={profSend} disabled={profStreaming || !profDraft.trim()}>Send</button>
            </div>
          </div>
        {/if}

        {#snippet lessonNav()}
          {#if widened && (prevLesson || nextLesson)}
            <div class="lesson-nav">
              {#if prevLesson}
                <button class="nav-link prev" onclick={() => selectLesson(prevLesson.module_idx, prevLesson.lesson_idx)}>
                  ← {prevLesson.title}
                </button>
              {:else}
                <span></span>
              {/if}
              {#if nextLesson}
                <button class="nav-link next" onclick={() => selectLesson(nextLesson.module_idx, nextLesson.lesson_idx)}>
                  {nextLesson.title} →
                </button>
              {/if}
            </div>
          {/if}
        {/snippet}

        {@render lessonNav()}

        <!-- Lesson content card (with header) -->
        <div class="lesson-content card" class:tts-click={ttsMode === 'click'}>
          <div class="lesson-header">
            <h2>{lesson.title}{#if lesson.edited}<span class="edited-badge" title="Manually edited — regenerate will ask before overwriting">edited</span>{/if}</h2>
            <button class="btn" onclick={toggleComplete}>
              {lesson.completed ? '✓ Completed' : 'Mark complete'}
            </button>
            <button class="btn" onclick={() => editing ? (editing = false) : startEdit()} disabled={regenerating || lesson.status === 'failed'}>
              {editing ? 'Cancel edit' : '✎ Edit'}
            </button>
            <button class="btn" onclick={() => showRegenInput = !showRegenInput} disabled={regenerating}>
              {regenerating ? 'Regenerating...' : '↻ Regenerate'}
            </button>
            <button class="btn" onclick={() => showProf = !showProf}>
              {showProf ? 'Hide Professor' : 'Ask Professor'}
            </button>
            <button class="btn btn-widen" onclick={() => widened = !widened} title={widened ? 'Show sidebar' : 'Widen reading pane'}>
              {widened ? '⇤' : '⇥'}
            </button>
            {#if ttsSupported}
              <div class="tts-controls">
                <button
                  class="btn btn-tts"
                  class:tts-on={ttsMode !== 'off'}
                  onclick={cycleTtsMode}
                  title={ttsMode === 'off' ? 'Enable read aloud' : ttsMode === 'click' ? 'Click mode — click to cycle to Read All' : 'Read All mode — click to disable'}
                >
                  {ttsMode === 'off' ? 'Read' : ttsMode === 'click' ? 'Click·Read' : 'Read·All'}
                </button>
                {#if ttsMode === 'auto'}
                  <button
                    class="btn btn-tts-play"
                    class:playing={ttsSpeaking}
                    onclick={ttsSpeaking ? stopTts : () => speakSection(0)}
                    title={ttsSpeaking ? 'Stop reading' : 'Play all sections'}
                  >{ttsSpeaking ? '⏹' : '▶'}</button>
                {:else if ttsMode === 'click' && (ttsSpeaking || ttsCurrentIdx >= 0)}
                  <button class="btn btn-tts-ctrl" onclick={pauseResumeTts} title={ttsPaused ? 'Resume' : 'Pause'}>{ttsPaused ? '▶' : '⏸'}</button>
                  <button class="btn btn-tts-ctrl" onclick={stopTts} title="Stop">⏹</button>
                {/if}
                {#if ttsMode !== 'off'}
                  <label class="tts-speed" title="Reading speed">
                    <input type="range" min="0.5" max="2" step="0.1" bind:value={ttsRate} />
                    <span class="tts-rate-label">{ttsRate.toFixed(1)}×</span>
                  </label>
                {/if}
              </div>
            {/if}
          </div>

          {#if lessonDeck}
            <div class="deck-actions">
              <button class="btn btn-deck" onclick={() => mediaPanel?.launch(lessonDeck)}
                      title="{lessonDeck.slide_count} slides · {Math.round(lessonDeck.duration_s / 60)} min narration">
                ▶ Slides
              </button>
              <button class="btn btn-deck" title="Download this deck as a self-contained ZIP"
                      onclick={() => apiDownload(`/api/export/curriculum/${curriculumId}/lesson/${lessonDeck.module_idx}/${lessonDeck.lesson_idx}/slides`, 'slides.zip')}>
                ⤓ D/L Slides
              </button>
              {#if lessonDeck.stale}
                <span class="deck-note">deck predates the current lesson text</span>
              {/if}
            </div>
          {:else if mediaBuilding}
            <div class="deck-actions">
              <button class="btn btn-deck btn-deck-build" disabled
                      title={mediaStatus?.current_lesson === lesson?.title
                        ? (mediaStatus?.current_stage ?? 'Building…')
                        : 'A presentation build is already running for this curriculum'}>
                ⟳ {mediaStatus?.current_lesson === lesson?.title
                  ? (mediaStatus?.current_stage ?? 'Building…')
                  : 'Building…'}
              </button>
            </div>
          {:else}
            <div class="deck-actions">
              <button class="btn btn-deck btn-deck-build"
                      onclick={() => lesson && mediaPanel?.buildLesson(lesson.module_idx, lesson.lesson_idx)}
                      title="Build slides for this lesson">
                + Slides
              </button>
            </div>
          {/if}
          {#if ttsMode !== 'off' && ttsVoices.length > 1}
            <div class="tts-voice-row">
              {#each ttsVoices as v}
                <label class="tts-voice-opt" class:selected={ttsVoiceName === v.name}>
                  <input type="radio" name="tts-voice" value={v.name} bind:group={ttsVoiceName} />
                  <span>{voiceLabel(v)}</span>
                </label>
              {/each}
            </div>
          {/if}
          {#if ttsSpeaking && ttsCurrentName}
            <div class="tts-status">
              <span class="tts-dot"></span>
              <span class="tts-name">{ttsCurrentName}</span>
              <span class="muted small">{ttsMode === 'auto' ? `${ttsCurrentIdx + 1} / ${ttsSections.length}` : ''}</span>
            </div>
          {/if}
          {#if showRegenInput && !regenerating}
            <div class="regen-guidance">
              <textarea
                class="input"
                bind:value={regenGuidance}
                rows="2"
                maxlength="2000"
                placeholder="Optional: guide the rewrite — e.g. “more worked examples”, “less math, more intuition”, “add a code sample”. The lesson stays within the curriculum."
              ></textarea>
              <div class="regen-guidance-actions">
                <button class="btn btn-primary" onclick={regenerateLesson}>↻ Regenerate</button>
                <button class="btn" onclick={() => { showRegenInput = false; regenGuidance = ''; }}>Cancel</button>
              </div>
            </div>
          {/if}
          {#if regenerating && regenProgress}
            <div class="regen-progress">
              <div class="progress-bar">
                <div class="progress-fill pulsing" style="width: {regenProgress.pct}%"></div>
              </div>
              <div class="regen-meta">
                <span class="muted small">{regenProgress.message}</span>
                {#if regenProgress.elapsed_s}
                  <span class="muted small elapsed">{formatElapsed(regenProgress.elapsed_s)}</span>
                {/if}
              </div>
            </div>
          {/if}
          {#if regenError}
            <div class="error-banner card">
              <p class="error">{regenError}</p>
              <button class="btn btn-primary" onclick={() => { regenError = ''; regenerateLesson(); }} disabled={regenerating}>
                Retry
              </button>
            </div>
          {/if}
          {#if lesson.status === 'failed'}
            <div class="error-banner card">
              <p class="error">This lesson failed to compile.</p>
              <p class="muted small">{lesson.body}</p>
              <button class="btn btn-primary" onclick={regenerateLesson} disabled={regenerating}>
                {regenerating ? 'Retrying...' : 'Retry compilation'}
              </button>
            </div>
          {:else if editing}
            <div class="lesson-edit">
              <div class="lesson-edit-actions">
                <button class="btn btn-primary" onclick={saveEdit} disabled={savingEdit}>
                  {savingEdit ? 'Saving…' : '💾 Save'}
                </button>
                <button class="btn" onclick={() => imgInput?.click()} disabled={savingEdit}>🖼 Insert image</button>
                <button class="btn" onclick={() => { editing = false; editError = ''; }} disabled={savingEdit}>Cancel</button>
                <input type="file" accept={'.png,.jpg,.jpeg,.gif,.webp,.svg'} bind:this={imgInput} onchange={insertImage} hidden />
                {#if editError}<span class="error small">{editError}</span>{/if}
              </div>
              <textarea class="input lesson-edit-area" bind:this={editTextarea} bind:value={editDraft} spellcheck="false"></textarea>
              <p class="muted small">Markdown. Images insert at the cursor as <code>![alt](/media/…)</code>.</p>
            </div>
          {:else}
            <div class="lesson-body" bind:this={lessonBodyEl} use:clicks={handleBodyClick}>{@html renderMd(lesson.body)}</div>
            {#if lesson.citations.length > 0}
              <div class="citations">
                <h3>References</h3>
                <ol>
                  {#each lesson.citations as cite, i}
                    <li>
                      {#if cite.url}<a href={cite.url} target="_blank" rel="noopener">{cite.quote || cite.url}</a>
                      {:else}<span class="muted">{cite.quote || '(source)'}</span>{/if}
                    </li>
                  {/each}
                </ol>
              </div>
            {/if}
          {/if}
        </div>

        {@render lessonNav()}
      {:else}
        <div class="card empty-state">
          {#if nav && nav.modules.length > 0}
            {#if nav.modules.some(m => m.lessons.some(l => l.status === 'ready'))}
              <p>Select a lesson from the sidebar to start reading.</p>
            {:else if compiling}
              <p>Lessons are being compiled. Progress is shown above.</p>
            {:else}
              <p>No lessons compiled yet. Click <strong>Compile Lessons</strong> to generate lesson content from your knowledge sources.</p>
            {/if}
          {:else}
            <p>Compile lessons first, then select one to read.</p>
          {/if}
        </div>
      {/if}

      {#if compileStatus && !compileStatus.running && compileStatus.lessons.length > 0}
        <div class="card compile-summary">
          <h3>Compile results</h3>
          <ul>
            {#each compileStatus.lessons as r}
              <li>
                <span class:ready={r.status === 'ready'} class:failed={r.status === 'failed'}>
                  {r.title}
                </span>
                — {r.skipped ? 'skipped (already ready)' : r.status}
              </li>
            {/each}
          </ul>
        </div>
      {/if}
    </div>
  </div>
{/if}

{#if showCompileConfirm}
  <div class="modal-overlay" role="presentation"
    onclick={(e) => { if (e.target === e.currentTarget) showCompileConfirm = false; }}>
    <div class="modal card" role="dialog" aria-modal="true" aria-labelledby="compile-title" use:dialog={() => { showCompileConfirm = false; }}>
      <h2 id="compile-title">Compile Lessons</h2>
      <p>Lesson compilation uses your <strong>local AI model</strong> to author full lesson
        content for every lesson in this curriculum. This is computationally intensive.</p>
      <div class="modal-details">
        <p><strong>What to expect:</strong></p>
        <ul>
          <li>Each lesson takes 2–10 minutes depending on model and complexity</li>
          <li>A full curriculum can take <strong>30 minutes to several hours</strong></li>
          <li>You can navigate away — compilation continues in the background</li>
          <li>Already-compiled lessons are skipped automatically</li>
          <li>Failed lessons are retried once, then marked for manual retry</li>
        </ul>
      </div>
      <label class="gap-fill-toggle modal-gap">
        <input type="checkbox" bind:checked={gapFill} />
        <span>Auto-research the web for thin topics (adds time but improves quality)</span>
      </label>
      <label class="gap-fill-toggle modal-gap">
        <input type="checkbox" bind:checked={compileBuildSlides} />
        <span>Also build narrated presentations when compilation finishes
          (about 1–3 more minutes per lesson — set it going once and walk away)</span>
      </label>
      <div class="modal-actions">
        <button class="btn" onclick={() => showCompileConfirm = false}>Cancel</button>
        <button class="btn btn-primary" onclick={() => { showCompileConfirm = false; compile(); }}>
          Start compilation
        </button>
      </div>
    </div>
  </div>
{/if}

<style>
  .learn-header { display: flex; justify-content: space-between; align-items: center; gap: 1rem; flex-wrap: wrap; margin-bottom: 1rem; }
  .controls { display: flex; gap: 0.6rem; align-items: center; }
  .sel { width: auto; min-width: 200px; }
  .empty-state { color: var(--text-dim); }
  .small { font-size: 0.82rem; }

  .gap-fill-toggle { display: flex; align-items: center; gap: 0.3rem; cursor: pointer; }
  .gap-fill-toggle input { margin: 0; }
  .export-btns { display: flex; gap: 0.4rem; }
  .deck-actions {
    display: flex; align-items: center; gap: 0.5rem;
    padding: 0.5rem 0 0; margin-top: 0.5rem;
    border-top: 1px solid var(--border);
  }
  .btn-deck { border-color: var(--accent-dim); color: var(--accent); }
  .btn-deck:hover { background: var(--bg-alt); }
  .btn-deck-build { border-style: dashed; }
  .deck-note { font-size: 0.75rem; color: var(--warning); }
  .media-chips { display: flex; gap: 0.3rem; padding: 0 0 0.35rem 1.6rem; }
  .chip {
    font-size: 0.68rem; padding: 0.08rem 0.42rem; border-radius: 999px;
    border: 1px solid var(--border); background: none; color: var(--text-dim);
    cursor: pointer; font-family: inherit;
  }
  .chip:hover { border-color: var(--accent-dim); color: var(--accent); }
  .chip-add { border-style: dashed; }
  .chip-stale { border-color: var(--warning); color: var(--warning); }
  .chip-fail { border-color: var(--danger); color: var(--danger); }
  .chip-busy { border-color: var(--accent-dim); color: var(--accent); cursor: default; }
  .btn-export {
    background: transparent; border: 1px solid var(--border); color: var(--text-dim);
    padding: 0.3rem 0.6rem; border-radius: 5px; cursor: pointer; font: inherit; font-size: 0.8rem;
  }
  .btn-export:hover { border-color: var(--accent-dim); color: var(--text); }
  .btn-widen {
    padding: 0.3rem 0.5rem; font-size: 1rem; line-height: 1;
    background: transparent; border: 1px solid var(--border); color: var(--text-dim);
    border-radius: 5px; cursor: pointer;
  }
  .btn-widen:hover { border-color: var(--accent-dim); color: var(--text); }

  .lesson-nav {
    display: flex; justify-content: space-between; align-items: center;
    padding: 0.4rem 0; font-size: 0.84rem;
  }
  .nav-link {
    background: none; border: none; color: var(--text-dim); font: inherit;
    font-size: 0.84rem; cursor: pointer; padding: 0.3rem 0.5rem; border-radius: 5px;
    max-width: 45%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .nav-link:hover { color: var(--accent); background: var(--bg-alt); }
  .nav-link.next { margin-left: auto; text-align: right; }

  .error-banner { border-left: 3px solid var(--danger); margin-bottom: 0.5rem; }

  .compile-progress { margin-bottom: 1rem; }
  .video-export-progress {
    margin: 0.3rem 0 0.6rem; padding: 0.55rem 0.7rem;
    background: var(--bg-alt); border-radius: 6px;
  }
  .video-export-progress .error { color: var(--danger); }
  .link-btn-export {
    background: none; border: none; padding: 0; cursor: pointer;
    color: var(--text-dim); font: inherit; font-size: 0.8rem;
  }
  .link-btn-export:hover { color: var(--danger); text-decoration: underline; }
  .progress-header { display: flex; justify-content: space-between; margin-bottom: 0.4rem; font-size: 0.9rem; }
  .progress-right { display: flex; gap: 0.7rem; align-items: center; }
  .elapsed { font-variant-numeric: tabular-nums; }
  .progress-bar { height: 8px; background: var(--bg-alt); border-radius: 4px; overflow: hidden; }
  .progress-fill { height: 100%; background: var(--accent); border-radius: 4px; transition: width 0.3s ease; }
  .progress-fill.pulsing { animation: pulse 2s ease-in-out infinite; }
  @keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.5; } }
  .compile-stage { margin-top: 0.4rem; }
  .error-banner .btn { margin-top: 0.5rem; }
  .edited-badge {
    margin-left: 0.5rem; padding: 0.1rem 0.45rem; font-size: 0.65rem; font-weight: 600;
    vertical-align: middle; border-radius: 999px; letter-spacing: 0.05em;
    background: var(--tint); color: var(--accent);
    border: 1px solid currentColor; opacity: 0.85;
  }
  .lesson-edit { display: flex; flex-direction: column; gap: 0.5rem; }
  .lesson-edit-actions { display: flex; gap: 0.5rem; align-items: center; flex-wrap: wrap; }
  .lesson-edit-area {
    width: 100%; min-height: 60vh; resize: vertical;
    font-family: ui-monospace, 'Cascadia Code', monospace; font-size: 0.85rem; line-height: 1.5;
  }
  .regen-guidance { margin-bottom: 0.8rem; display: flex; flex-direction: column; gap: 0.4rem; }
  .regen-guidance textarea { resize: vertical; width: 100%; }
  .regen-guidance-actions { display: flex; gap: 0.5rem; }
  .regen-progress { margin-bottom: 0.8rem; display: flex; flex-direction: column; gap: 0.3rem; }
  .regen-meta { display: flex; justify-content: space-between; align-items: center; }

  .learn-layout { display: grid; grid-template-columns: 260px 1fr; gap: 1rem; align-items: start; transition: grid-template-columns 0.2s ease; }
  .learn-layout.widened { grid-template-columns: 1fr; }
  .learn-layout.widened .sidebar { display: none; }
  :global(.content:has(.learn-layout.widened)) { max-width: 90vw; }

  /* Sidebar */
  .sidebar { padding: 0.8rem; max-height: 80vh; overflow-y: auto; position: sticky; top: 70px; }
  .module { margin-bottom: 0.8rem; }
  .mod-title { font-family: var(--serif); font-size: 0.88rem; color: var(--text-bright); margin-bottom: 0.3rem; padding: 0.2rem 0.4rem; }
  .lesson-btn {
    display: flex; align-items: center; gap: 0.4rem; width: 100%;
    padding: 0.35rem 0.5rem; border: none; background: transparent;
    color: var(--text-dim); font: inherit; font-size: 0.84rem;
    border-radius: 6px; cursor: pointer; text-align: left;
  }
  .lesson-btn:hover:not(:disabled) { background: var(--bg-alt); color: var(--text-bright); }
  .lesson-btn.active { background: var(--bg-alt); color: var(--accent); border-left: 2px solid var(--accent); }
  .lesson-btn:disabled { cursor: default; opacity: 0.5; }
  .lesson-btn.ready { color: var(--text); }
  .lesson-btn.compiling { color: var(--accent-dim); }
  .check { font-size: 0.9rem; width: 1.1rem; text-align: center; }
  .lesson-btn.active .check, .lesson-btn.ready .check { color: var(--success); }
  .ltitle { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .fail-pill { border-color: var(--danger); color: var(--danger); }
  .compiling-pill { border-color: var(--accent-dim); color: var(--accent-dim); }

  /* Lesson content */
  .main-pane { display: flex; flex-direction: column; gap: 1rem; min-width: 0; }
  .lesson-content { overflow-x: auto; }
  .lesson-header { display: flex; align-items: center; gap: 0.6rem; margin-bottom: 1rem; flex-wrap: wrap; }
  .lesson-header h2 { flex: 1 1 100%; margin: 0; }
  .lesson-body { line-height: 1.7; }
  .lesson-body :global(h2) { font-family: var(--serif); color: var(--text-bright); margin: 1.5rem 0 0.5rem; font-size: 1.2rem; }
  .lesson-body :global(h3) { font-family: var(--serif); color: var(--text-bright); margin: 1.2rem 0 0.4rem; font-size: 1.05rem; }
  .lesson-body :global(pre) { background: var(--bg); border: 1px solid var(--border); border-radius: 8px; padding: 0.8rem; overflow-x: auto; }
  .lesson-body :global(code) { font-family: var(--mono); font-size: 0.9em; color: var(--accent); }
  .lesson-body :global(pre code) { color: var(--text); }
  .lesson-body :global(ul), .lesson-body :global(ol) { padding-left: 1.5rem; }
  .lesson-body :global(blockquote) { border-left: 3px solid var(--accent-dim); padding-left: 1rem; color: var(--text-dim); margin: 1rem 0; }
  .citations { margin-top: 1.5rem; padding-top: 1rem; border-top: 1px solid var(--border); }
  .citations h3 { font-size: 0.95rem; color: var(--text-dim); }
  .citations ol { padding-left: 1.2rem; font-size: 0.88rem; }
  .citations li { margin-bottom: 0.3rem; }

  /* Professor dock */
  .professor-dock { margin-top: 0; }
  .dock-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem; }
  .dock-header h3 { margin: 0; font-size: 1rem; }
  .prof-chat { height: 30vh; overflow-y: auto; padding: 0.4rem 0.2rem 0.5rem; }
  .composer { display: flex; gap: 0.6rem; align-items: flex-end; }
  .composer textarea { resize: none; }
  .caret { animation: blink 1s steps(1) infinite; color: var(--accent); }
  @keyframes blink { 50% { opacity: 0; } }

  /* Compile summary */
  .compile-summary ul { list-style: none; padding: 0; }
  .compile-summary li { padding: 0.2rem 0; font-size: 0.88rem; }
  .ready { color: var(--success); }
  .failed { color: var(--danger); }

  .modal-overlay {
    position: fixed; inset: 0; background: var(--overlay); display: flex;
    align-items: center; justify-content: center; z-index: 100; padding: 1rem;
  }
  .modal { max-width: 520px; width: 100%; }
  .modal h2 { margin-top: 0; }
  .modal-details { background: var(--bg-alt); border-radius: 8px; padding: 0.8rem 1rem; margin: 0.8rem 0; }
  .modal-details ul { margin: 0.4rem 0 0; padding-left: 1.2rem; }
  .modal-details li { margin-bottom: 0.3rem; font-size: 0.9rem; }
  .modal-gap { display: flex; align-items: center; gap: 0.4rem; margin: 0.8rem 0; font-size: 0.9rem; }
  .modal-gap input { margin: 0; }
  .modal-actions { display: flex; justify-content: flex-end; gap: 0.6rem; margin-top: 1rem; }

  @media (max-width: 720px) {
    .learn-layout { grid-template-columns: 1fr; }
    .sidebar { position: static; max-height: none; }
  }

  /* TTS controls */
  .tts-controls { display: flex; align-items: center; gap: 0.3rem; }
  .btn-tts {
    padding: 0.3rem 0.6rem; border-radius: 5px; cursor: pointer;
    font: inherit; font-size: 0.8rem;
    background: transparent; border: 1px solid var(--border); color: var(--text-dim);
    transition: border-color 0.15s, color 0.15s, background 0.15s;
  }
  .btn-tts:hover { border-color: var(--accent-dim); color: var(--text); }
  .btn-tts.tts-on { border-color: var(--accent-dim); color: var(--accent); background: color-mix(in srgb, var(--accent) 8%, transparent); }
  .btn-tts-ctrl {
    padding: 0.3rem 0.45rem; font-size: 0.75rem;
    background: transparent; border: 1px solid var(--border); color: var(--text-dim);
    border-radius: 5px; cursor: pointer;
  }
  .btn-tts-ctrl:hover { border-color: var(--accent-dim); color: var(--text); }

  .btn-tts-play {
    padding: 0.3rem 0.6rem; font-size: 0.8rem;
    background: transparent; border: 1px solid var(--accent-dim); color: var(--accent);
    border-radius: 5px; cursor: pointer; transition: all 0.15s;
    background: color-mix(in srgb, var(--accent) 8%, transparent);
  }
  .btn-tts-play:hover { background: color-mix(in srgb, var(--accent) 16%, transparent); }
  .btn-tts-play.playing { border-color: var(--danger); color: var(--danger); background: color-mix(in srgb, var(--danger) 8%, transparent); }
  .btn-tts-play.playing:hover { background: color-mix(in srgb, var(--danger) 16%, transparent); }

  .tts-speed {
    display: flex; align-items: center; gap: 0.35rem;
    cursor: default;
  }
  .tts-speed input[type="range"] {
    width: 72px;
    accent-color: var(--accent); cursor: pointer;
  }
  .tts-rate-label {
    font-size: 0.75rem; color: var(--text-dim);
    min-width: 2.4ch; text-align: right; font-variant-numeric: tabular-nums;
  }

  /* TTS status bar */
  .tts-status {
    display: flex; align-items: center; gap: 0.5rem;
    padding: 0.35rem 0.6rem; margin-bottom: 0.5rem;
    background: var(--bg-alt); border-radius: 6px; font-size: 0.82rem;
    border: 1px solid color-mix(in srgb, var(--accent) 25%, transparent);
  }
  .tts-dot {
    width: 6px; height: 6px; border-radius: 50%; background: var(--accent); flex-shrink: 0;
    animation: tts-pulse 1.2s ease-in-out infinite;
  }
  @keyframes tts-pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.2; } }
  .tts-name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-dim); }

  .tts-voice-row {
    display: flex; flex-wrap: wrap; gap: 0.2rem 0.4rem; align-items: center;
    padding: 0.35rem 0.6rem; margin-bottom: 0.4rem;
    background: var(--bg-alt); border-radius: 6px; font-size: 0.78rem;
    border: 1px solid var(--border);
  }
  .tts-voice-opt {
    display: flex; align-items: center; gap: 0.2rem;
    cursor: pointer; padding: 0.15rem 0.45rem;
    border-radius: 4px; border: 1px solid transparent;
    color: var(--text-dim); transition: all 0.12s;
    user-select: none;
  }
  .tts-voice-opt:hover { background: var(--bg); color: var(--text); }
  .tts-voice-opt.selected { border-color: var(--accent-dim, color-mix(in srgb, var(--accent) 40%, transparent)); color: var(--accent); }
  .tts-voice-opt input[type="radio"] { accent-color: var(--accent); cursor: pointer; width: 12px; height: 12px; margin: 0; flex-shrink: 0; }

  /* TTS section highlighting — active heading */
  .lesson-body :global([data-tts-section].tts-active) {
    color: var(--accent);
  }

  /* Click mode: pointer cursor + heading hover affordance */
  .tts-click .lesson-body { cursor: pointer; }
  .tts-click .lesson-body :global(h2),
  .tts-click .lesson-body :global(h3) {
    border-radius: 4px;
    margin-left: -0.3rem;
    padding-left: 0.3rem;
    transition: background 0.15s, color 0.15s;
  }
  .tts-click .lesson-body :global(h2:hover),
  .tts-click .lesson-body :global(h3:hover) {
    background: color-mix(in srgb, var(--accent) 10%, transparent);
    color: var(--accent);
  }
</style>
