<script lang="ts">
  import { dialog } from '$lib/dom';
  import { onMount } from 'svelte';
  import { browser } from '$app/environment';
  import { chartColors, themeVersion } from '$lib/theme';
  import { goto } from '$app/navigation';
  import { user } from '$lib/stores';
  import { apiGet, apiPost, apiPut, apiDelete, apiUpload, pollJob } from '$lib/api';
  import { Chart, registerables } from 'chart.js';

  Chart.register(...registerables);

  interface Curriculum {
    id: number;
    title: string;
    status: string;
    version: number;
    subject?: string;
    description?: string;
  }

  interface Stats {
    curricula_count: number;
    tests_generated: number;
    tests_completed: number;
    total_questions_answered: number;
    total_correct: number;
    average_score: number | null;
    best_score: number | null;
    worst_score: number | null;
    recent_scores: { id: number; title: string; score: number; date: string; num_questions: number; suppressed: boolean }[];
    topic_performance: { topic: string; tests_taken: number; avg_score: number; total_questions: number; total_correct: number; mastery: number }[];
    bloom_performance: { level: string; tests_taken: number; avg_score: number; total_questions: number; total_correct: number; mastery: number }[];
  }

  interface SRSStats {
    total_cards: number;
    due_now: number;
    due_today: number;
    due_week: number;
    avg_stability: number;
    avg_difficulty: number;
    total_reviews: number;
    total_lapses: number;
    retention_rate: number;
    cards_by_curriculum: { curriculum_id: number; title: string; total: number; due: number; avg_stability: number }[];
  }

  interface StorageStats {
    total_used_bytes: number;
    total_quota_bytes: number;
    percent_used: number;
    top_curricula: { curriculum_id: number; title: string; bytes: number }[];
    documents_bytes?: number;
  }

  interface Document {
    id: number;
    origin: string;
    kind: string;
    title: string;
    bytes: number;
    status: string;
    created_at: string;
  }

  let curricula = $state<Curriculum[]>([]);
  let tests = $state<any[]>([]);
  let stats = $state<Stats | null>(null);
  let srsStats = $state<SRSStats | null>(null);
  let storageStats = $state<StorageStats | null>(null);
  let documents = $state<Document[]>([]);
  let loading = $state(true);

  // Document deletion state
  let deletingDocId = $state<number | null>(null);
  let deletingDocTitle = $state('');
  let documentDeleteLoading = $state(false);

  // Edit state
  let editingId = $state<number | null>(null);
  let editForm = $state({ title: '', subject: '', description: '' });
  let showConfirmDelete = $state<number | null>(null);
  let deleting = $state(false);
  let saving = $state(false);
  let error = $state('');
  let importMessage = $state('');
  let importing = $state(false);
  let importInput = $state<HTMLInputElement | null>(null);
  async function importCurriculum(ev: Event) {
    const input = ev.currentTarget as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    importing = true;
    importMessage = '';
    try {
      const r = await apiUpload('/api/import/curriculum', file);
      importMessage = `Imported “${r.title}” as a new draft (${r.lessons} lessons, ${r.tests} tests` +
        (r.sources_to_add ? `; ${r.sources_to_add} sources to add again from Sources` : '') + ').';
      curricula = await apiGet('/api/curricula');
    } catch (e: any) {
      importMessage = e?.message ?? 'Import failed';
    } finally {
      importing = false;
    }
  }

  // Test action state
  let actionTarget = $state<{ id: number; title: string; generation_params?: any } | null>(null);
  let actionModal = $state<'retake' | 'scramble' | 'regenerate' | null>(null);
  let actionLoading = $state(false);
  let regenProgress = $state<{ stage: string; message: string; pct: number } | null>(null);

  // Pagination
  const PAGE_SIZE = 5;
  let curriculaPage = $state(0);
  let testsPage = $state(0);
  let recentPage = $state(0);

  // Charts
  let trendCanvas = $state<HTMLCanvasElement | null>(null);
  let topicCanvas = $state<HTMLCanvasElement | null>(null);
  let bloomCanvas = $state<HTMLCanvasElement | null>(null);
  let srsCanvas = $state<HTMLCanvasElement | null>(null);
  let storageCanvas = $state<HTMLCanvasElement | null>(null);
  let charts: Chart[] = [];

  // Resolved from the theme tokens; refreshed (with the charts) when the theme changes.
  let { grid: gridColor, tick: tickColor, accent: accentColor, accentGlow, danger: dangerColor, warning: warningColor, success: successColor, docs: docsColor, free: freeColor } = $state(browser ? chartColors() : {} as ReturnType<typeof chartColors>);

  function scoreColor(v: number): string {
    if (v < 50) return dangerColor;
    if (v < 75) return warningColor;
    return successColor;
  }

  onMount(async () => {
    try {
      [curricula, tests, stats, srsStats, storageStats] = await Promise.all([
        apiGet('/api/curricula'),
        apiGet('/api/tests'),
        apiGet('/api/tests/stats'),
        apiGet('/api/srs/stats').catch(() => null),
        apiGet('/api/curricula/storage/stats').catch(() => null),
      ]);
      const allSources = await apiGet('/api/sources').catch(() => []);
      documents = allSources.filter((s: any) => s.origin === 'upload').sort((a: any, b: any) => b.bytes - a.bytes);
    } finally {
      loading = false;
    }
  });

  function destroyCharts() { charts.forEach(c => c.destroy()); charts = []; }

  $effect(() => {
    if (!stats || loading) return;
    void $themeVersion;
    ({ grid: gridColor, tick: tickColor, accent: accentColor, accentGlow, danger: dangerColor, warning: warningColor, success: successColor, docs: docsColor, free: freeColor } = chartColors());
    destroyCharts();

    if (trendCanvas && activeScores.length > 1) {
      const sorted = [...activeScores].sort((a, b) => new Date(a.date).getTime() - new Date(b.date).getTime());
      charts.push(new Chart(trendCanvas, {
        type: 'line',
        data: {
          labels: sorted.map(s => new Date(s.date).toLocaleDateString()),
          datasets: [{
            label: 'Score %', data: sorted.map(s => s.score),
            borderColor: accentColor, backgroundColor: accentGlow,
            fill: true, tension: 0.3, pointRadius: 4, pointHoverRadius: 6,
          }]
        },
        options: {
          responsive: true, maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: {
            y: { min: 0, max: 100, grid: { color: gridColor }, ticks: { color: tickColor } },
            x: { grid: { color: gridColor }, ticks: { color: tickColor, maxRotation: 45 } }
          }
        }
      }));
    }

    if (topicCanvas && stats.topic_performance.length > 0) {
      const topics = stats.topic_performance;
      charts.push(new Chart(topicCanvas, {
        type: 'bar',
        data: {
          labels: topics.map(t => t.topic.length > 30 ? t.topic.slice(0, 28) + '...' : t.topic),
          datasets: [{
            label: 'Mastery %', data: topics.map(t => t.mastery),
            backgroundColor: topics.map(t => scoreColor(t.mastery)), borderRadius: 4,
          }]
        },
        options: {
          responsive: true, maintainAspectRatio: false, indexAxis: 'y',
          plugins: { legend: { display: false } },
          scales: {
            x: { min: 0, max: 100, grid: { color: gridColor }, ticks: { color: tickColor } },
            y: { grid: { display: false }, ticks: { color: tickColor } }
          }
        }
      }));
    }

    if (bloomCanvas && stats.bloom_performance.length >= 3) {
      const levels = stats.bloom_performance;
      charts.push(new Chart(bloomCanvas, {
        type: 'radar',
        data: {
          labels: levels.map(b => b.level.charAt(0).toUpperCase() + b.level.slice(1)),
          datasets: [{
            label: 'Mastery %', data: levels.map(b => b.mastery),
            borderColor: accentColor, backgroundColor: accentGlow,
            pointBackgroundColor: accentColor, pointRadius: 4,
          }]
        },
        options: {
          responsive: true, maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: { r: {
            min: 0, max: 100, grid: { color: gridColor }, angleLines: { color: gridColor },
            pointLabels: { color: tickColor, font: { size: 12 } },
            ticks: { color: tickColor, backdropColor: 'transparent', stepSize: 25 }
          }}
        }
      }));
    }

    if (srsCanvas && srsStats && srsStats.cards_by_curriculum.length > 0) {
      const cbc = srsStats.cards_by_curriculum;
      charts.push(new Chart(srsCanvas, {
        type: 'bar',
        data: {
          labels: cbc.map(c => c.title.length > 25 ? c.title.slice(0, 23) + '...' : c.title),
          datasets: [
            { label: 'Due', data: cbc.map(c => c.due), backgroundColor: warningColor, borderRadius: 4 },
            { label: 'Reviewed', data: cbc.map(c => c.total - c.due), backgroundColor: successColor, borderRadius: 4 }
          ]
        },
        options: {
          responsive: true, maintainAspectRatio: false,
          plugins: { legend: { labels: { color: tickColor } } },
          scales: {
            x: { stacked: true, grid: { display: false }, ticks: { color: tickColor } },
            y: { stacked: true, grid: { color: gridColor }, ticks: { color: tickColor } }
          }
        }
      }));
    }

    if (storageCanvas && storageStats && storageStats.total_quota_bytes > 0) {
      const used = storageStats.total_used_bytes;
      const quota = storageStats.total_quota_bytes;
      const remaining = quota - used;
      const docBytes = storageStats.documents_bytes || 0;
      const curriculaBytes = used - docBytes;
      charts.push(new Chart(storageCanvas, {
        type: 'bar',
        data: {
          labels: ['Storage'],
          datasets: [
            { label: 'Curricula', data: [curriculaBytes], backgroundColor: accentColor, borderRadius: 4 },
            { label: 'Documents', data: [docBytes], backgroundColor: docsColor, borderRadius: 4 },
            { label: 'Available', data: [remaining], backgroundColor: freeColor, borderRadius: 4 }
          ]
        },
        options: {
          indexAxis: 'x',
          responsive: true, maintainAspectRatio: false,
          plugins: { legend: { labels: { color: tickColor } } },
          scales: {
            x: { stacked: true, grid: { display: false }, ticks: { color: tickColor } },
            y: { stacked: true, grid: { color: gridColor }, ticks: { color: tickColor, callback: (v) => {
              const mb = (v as number) / (1024 * 1024);
              return mb >= 1024 ? (mb / 1024).toFixed(1) + ' GB' : mb.toFixed(0) + ' MB';
            } } }
          }
        }
      }));
    }

    return destroyCharts;
  });

  // ── Curriculum editing ──────────────────────────────────────────────────
  function openEdit(c: Curriculum) {
    editingId = c.id;
    editForm = { title: c.title, subject: c.subject || '', description: c.description || '' };
    error = '';
  }
  function closeEdit() { editingId = null; error = ''; }

  async function saveEdit() {
    if (!editingId || !editForm.title.trim()) return;
    saving = true; error = '';
    try {
      const updated = await apiPut(`/api/curricula/${editingId}`, editForm);
      const idx = curricula.findIndex(c => c.id === editingId);
      if (idx >= 0) curricula[idx] = { ...curricula[idx], ...updated };
      closeEdit();
    } catch (e: any) { error = e?.message ?? 'Save failed'; }
    finally { saving = false; }
  }

  async function confirmDelete(id: number) {
    deleting = true; error = '';
    try {
      await apiDelete(`/api/curricula/${id}`);
      curricula = curricula.filter(c => c.id !== id);
      showConfirmDelete = null;
      closeEdit(); // deleted curriculum's Edit modal (if open underneath) must close too
    } catch (e: any) {
      error = e?.message ?? 'Delete failed';
    } finally {
      deleting = false;
    }
  }

  // ── Test actions ────────────────────────────────────────────────────────
  function openAction(testId: number, action: 'retake' | 'scramble' | 'regenerate') {
    const t = tests.find(t => t.id === testId);
    if (!t) return;
    actionTarget = { id: t.id, title: t.title, generation_params: t.generation_params };
    actionModal = action;
  }

  function canRegenerate(testId: number): boolean {
    const t = tests.find(t => t.id === testId);
    return t?.generation_params && t.generation_params.mode !== 'csv';
  }

  async function performAction() {
    if (!actionTarget || !actionModal) return;
    const id = actionTarget.id;
    const action = actionModal;
    actionModal = null;
    actionLoading = true; error = '';
    try {
      let newTest: any;
      if (action === 'retake') {
        newTest = await apiPost(`/api/tests/${id}/retake`, {});
      } else if (action === 'scramble') {
        newTest = await apiPost(`/api/tests/${id}/scramble`, {});
      } else if (action === 'regenerate') {
        regenProgress = null;
        const jobRes = await apiPost(`/api/tests/${id}/regenerate/async`, {});
        newTest = await pollJob(jobRes.job_id, (_s, p) => { if (p) regenProgress = p; }, 1500, 3600000, '/api/tests/job');
      }
      if (newTest?.id) { goto(`/tests?id=${newTest.id}`); return; }
    } catch (e: any) { error = e?.message ?? `${action} failed`; }
    finally { actionLoading = false; actionTarget = null; regenProgress = null; }
  }

  function fmtDateTime(iso: string): string {
    const d = new Date(iso);
    return d.toLocaleDateString() + ' ' + d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }

  // ── Document deletion ───────────────────────────────────────────────────
  function openDeleteDocument(id: number, title: string) {
    deletingDocId = id;
    deletingDocTitle = title;
  }

  async function confirmDeleteDocument() {
    if (deletingDocId === null) return;
    documentDeleteLoading = true;
    try {
      await apiDelete(`/api/sources/${deletingDocId}`);
      documents = documents.filter(d => d.id !== deletingDocId);
      deletingDocId = null;
      deletingDocTitle = '';
    } catch (e: any) {
      error = e?.message ?? 'Delete failed';
    } finally {
      documentDeleteLoading = false;
    }
  }

  // ── Suppress toggle ─────────────────────────────────────────────────────
  let suppressBusy = $state<number | null>(null);
  async function toggleSuppress(id: number) {
    suppressBusy = id; error = '';
    try {
      await apiPost(`/api/tests/${id}/suppress`, {});
      stats = await apiGet('/api/tests/stats');
    } catch (e: any) { error = e?.message ?? 'Suppress toggle failed'; }
    finally { suppressBusy = null; }
  }

  // lucent: dev/test account gate for hard-delete, for development and testing purposes.
  const isDevTestAccount = $derived.by(() => {
    const email = $user?.email ?? '';
    const [local, domain = ''] = email.split('@');
    const needle = 'antonizick';
    return local.toLowerCase().includes(needle) || domain.toLowerCase().includes(needle);
  });

  let deleteBusy = $state<number | null>(null);
  async function deleteScore(id: number) {
    if (!confirm('Permanently delete this score? This cannot be undone.')) return;
    deleteBusy = id; error = '';
    try {
      await apiDelete(`/api/tests/${id}`);
      stats = await apiGet('/api/tests/stats');
    } catch (e: any) { error = e?.message ?? 'Delete failed'; }
    finally { deleteBusy = null; }
  }

  // ── Derived / pagination ────────────────────────────────────────────────
  const activeScores = $derived(stats?.recent_scores.filter(s => !s.suppressed) ?? []);
  const recentTotal = $derived(stats?.recent_scores.length ?? 0);
  const recentPages = $derived(Math.ceil(recentTotal / PAGE_SIZE));
  const recentSlice = $derived(
    stats?.recent_scores.slice(recentPage * PAGE_SIZE, (recentPage + 1) * PAGE_SIZE) ?? []
  );

  const sortedCurricula = $derived([...curricula].sort((a, b) => b.id - a.id));
  const curriculaTotal = $derived(sortedCurricula.length);
  const curriculaPages = $derived(Math.ceil(curriculaTotal / PAGE_SIZE));
  const curriculaSlice = $derived(
    sortedCurricula.slice(curriculaPage * PAGE_SIZE, (curriculaPage + 1) * PAGE_SIZE)
  );

  const sortedTests = $derived([...tests].sort((a, b) => b.id - a.id));
  const testsTotal = $derived(sortedTests.length);
  const testsPages = $derived(Math.ceil(testsTotal / PAGE_SIZE));
  const testsSlice = $derived(
    sortedTests.slice(testsPage * PAGE_SIZE, (testsPage + 1) * PAGE_SIZE)
  );

  const tiles = [
    { href: '/designer', title: 'Curriculum Designer', body: 'Co-create a course with an AI architect — structured, versioned, yours.' },
    { href: '/sources', title: 'Knowledge Sources', body: 'Upload documents and URLs to build your knowledge corpus for learning.' },
    { href: '/learn', title: 'Learn Mode', body: 'Read compiled lessons with cited sources and a docked Professor for questions.' },
    { href: '/professor', title: 'Professor Mode', body: 'A 1:1 Socratic tutor that adapts to how you learn.' },
    { href: '/tests', title: 'Adaptive Testing', body: 'Auto-generated multiple choice with instant, explained grading.' },
    { href: '/review', title: 'Spaced Review', body: 'FSRS-powered spaced repetition — review what you\'ve learned at optimal intervals.' }
  ];
</script>

<h1>Welcome back, {$user?.display_name}.</h1>
<p class="muted">Pick up where you left off, or start something new.</p>

<!-- ── Primary action buttons ──────────────────────────────────────────── -->
<div class="action-buttons">
  <a href="/designer" class="action-btn">
    <div class="action-icon" style="background: var(--chart-docs);">💡</div>
    <div class="action-title">Create a curriculum</div>
    <div class="action-subtitle">Tell AI what you want to learn next, and it will collaborate with you to design your next course.</div>
  </a>
  <a href="/learn" class="action-btn">
    <div class="action-icon" style="background: var(--accent);">📖</div>
    <div class="action-title">Learn and study</div>
    <div class="action-subtitle">Read your curriculum lesson plans, create presentations, passively watch a video. Ask the AI Professor verifying questions.</div>
  </a>
  <a href="/tests" class="action-btn">
    <div class="action-icon" style="background: var(--success);">✓</div>
    <div class="action-title">Take a test</div>
    <div class="action-subtitle">Test your knowledge, track your progress, understand your strengths and weaknesses.</div>
  </a>
</div>

<!-- ── Progress overview ──────────────────────────────────────────────── -->
{#if stats && (stats.tests_completed > 0 || stats.curricula_count > 0)}
  <div class="stat-cards">
    <div class="card stat-card">
      <span class="stat-value">{stats.curricula_count}</span>
      <span class="stat-label">Curricula</span>
    </div>
    <div class="card stat-card">
      <span class="stat-value">{stats.tests_completed}</span>
      <span class="stat-label">Tests completed</span>
    </div>
    <div class="card stat-card">
      <span class="stat-value">{stats.average_score != null ? `${stats.average_score}%` : '—'}</span>
      <span class="stat-label">Avg score</span>
    </div>
    <div class="card stat-card">
      <span class="stat-value">{stats.total_questions_answered > 0 ? `${Math.round(stats.total_correct / stats.total_questions_answered * 100)}%` : '—'}</span>
      <span class="stat-label">Accuracy</span>
    </div>
    <div class="card stat-card">
      <span class="stat-value">{stats.best_score != null ? `${stats.best_score}%` : '—'}</span>
      <span class="stat-label">Best score</span>
    </div>
    {#if srsStats}
      <div class="card stat-card">
        <span class="stat-value">{srsStats.retention_rate}%</span>
        <span class="stat-label">SRS retention</span>
      </div>
    {/if}
  </div>
{/if}

<!-- ── Charts ─────────────────────────────────────────────────────────── -->
{#if stats && stats.tests_completed > 0}
  <div class="charts">
    {#if activeScores.length > 1}
      <section class="card chart-card">
        <h2>Score trend</h2>
        <div class="chart-wrap"><canvas bind:this={trendCanvas}></canvas></div>
      </section>
    {/if}

    {#if stats.topic_performance.length > 0}
      <section class="card chart-card">
        <h2>Mastery by topic</h2>
        <div class="chart-wrap" style="height: {Math.max(200, stats.topic_performance.length * 36)}px"><canvas bind:this={topicCanvas}></canvas></div>
      </section>
    {/if}

    {#if stats.bloom_performance.length >= 3}
      <section class="card chart-card">
        <h2>Bloom's taxonomy</h2>
        <div class="chart-wrap radar"><canvas bind:this={bloomCanvas}></canvas></div>
      </section>
    {/if}

    {#if srsStats && srsStats.cards_by_curriculum.length > 0}
      <section class="card chart-card">
        <h2>Review cards by curriculum</h2>
        <div class="chart-wrap"><canvas bind:this={srsCanvas}></canvas></div>
      </section>
    {/if}
  </div>

  {#if storageStats && storageStats.total_quota_bytes > 0}
    <section class="card storage-summary">
      <h2>Account Storage Space Utilization</h2>
      <div class="storage-container">
        <div class="storage-chart">
          <div class="chart-wrap" style="height: 200px"><canvas bind:this={storageCanvas}></canvas></div>
        </div>
        <div class="storage-list">
          <div class="storage-info">
            <span class="muted">Used</span>
            <strong>{(storageStats.total_used_bytes / (1024 * 1024 * 1024)).toFixed(2)} GB</strong>
          </div>
          <div class="storage-info">
            <span class="muted">Quota</span>
            <strong>{(storageStats.total_quota_bytes / (1024 * 1024 * 1024)).toFixed(2)} GB</strong>
          </div>
          <div class="storage-info">
            <span class="muted">Usage</span>
            <strong style="color: {storageStats.percent_used > 80 ? dangerColor : storageStats.percent_used > 50 ? warningColor : successColor}">{storageStats.percent_used}%</strong>
          </div>
          {#if storageStats.documents_bytes && storageStats.documents_bytes > 0}
            <div class="divider"></div>
            <div class="storage-breakdown">
              <div class="storage-item">
                <span class="storage-label">Curricula</span>
                <span class="muted storage-val">{((storageStats.total_used_bytes - storageStats.documents_bytes) / (1024 * 1024)).toFixed(1)} MB</span>
              </div>
              <div class="storage-item">
                <span class="storage-label">Documents</span>
                <span class="muted storage-val">{(storageStats.documents_bytes / (1024 * 1024)).toFixed(1)} MB</span>
              </div>
            </div>
          {/if}
          {#if storageStats.top_curricula.length > 0}
            <div class="divider"></div>
            <div class="top-curricula">
              <span class="muted" style="display: block; margin-bottom: 0.4rem">Top curricula by storage</span>
              {#each storageStats.top_curricula as curr, idx}
                <a href={`/learn?curriculum=${curr.curriculum_id}`} class="curriculum-item">
                  <span class="rank">{idx + 1}.</span>
                  <span class="title" title={curr.title}>{curr.title}</span>
                  <span class="muted size">{(curr.bytes / (1024 * 1024)).toFixed(1)} MB</span>
                </a>
              {/each}
            </div>
          {/if}
        </div>
      </div>
    </section>
  {/if}

  {#if srsStats && srsStats.total_reviews > 0}
    <section class="card srs-summary">
      <h2>Spaced repetition</h2>
      <div class="srs-grid">
        <div><span class="muted">Total reviews</span><strong>{srsStats.total_reviews}</strong></div>
        <div><span class="muted">Retention rate</span><strong style="color: {scoreColor(srsStats.retention_rate)}">{srsStats.retention_rate}%</strong></div>
        <div><span class="muted">Avg stability</span><strong>{srsStats.avg_stability} days</strong></div>
        <div><span class="muted">Avg difficulty</span><strong>{srsStats.avg_difficulty}</strong></div>
        <div><span class="muted">Lapses</span><strong>{srsStats.total_lapses}</strong></div>
        <div><span class="muted">Due now</span><strong style="color: {srsStats.due_now > 0 ? warningColor : successColor}">{srsStats.due_now}</strong></div>
        <div><span class="muted">Due today</span><strong>{srsStats.due_today}</strong></div>
        <div><span class="muted">Due this week</span><strong>{srsStats.due_week}</strong></div>
      </div>
    </section>
  {/if}

  {#if documents.length > 0}
    <section class="card documents-summary">
      <h2>Uploaded Documents</h2>
      <div class="documents-list">
        {#each documents as doc, idx}
          <div class="doc-item">
            <div class="doc-rank">{idx + 1}.</div>
            <div class="doc-info">
              <a href="/sources" class="doc-title" title={doc.title}>{doc.title}</a>
              <div class="doc-meta">
                <span class="doc-kind">{doc.kind.toUpperCase()}</span>
                <span class="muted">·</span>
                <span class="doc-status">{doc.status}</span>
              </div>
            </div>
            <div class="doc-size">{(doc.bytes / (1024 * 1024)).toFixed(2)} MB</div>
            <button class="doc-delete-btn" title="Delete document" onclick={() => openDeleteDocument(doc.id, doc.title)} disabled={documentDeleteLoading}>✕</button>
          </div>
        {/each}
      </div>
    </section>
  {/if}
{/if}

<!-- ── Curricula + tests lists ────────────────────────────────────────── -->
<div class="cols">
  <section>
    <div class="sec-head"><h2>Your curricula</h2>
      <span>
        <button class="import-btn" disabled={importing} onclick={() => importInput?.click()}
                title="Create a new curriculum from a PATH JSON export">{importing ? 'Importing…' : 'Import'}</button>
        <input bind:this={importInput} type="file" accept=".json,application/json" onchange={importCurriculum} hidden />
        · <a href="/designer">+ New</a>
      </span>
    </div>
    {#if importMessage}<p class="muted" role="status">{importMessage}</p>{/if}
    {#if loading}
      <p class="muted">Loading…</p>
    {:else if curricula.length === 0}
      <div class="card empty">No curricula yet. <a href="/designer">Design your first course →</a></div>
    {:else}
      {#each curriculaSlice as c}
        <div class="card row-wrapper">
          <a class="card row" href={`/learn?curriculum=${c.id}`}>
            <div>
              <strong>{c.title}</strong>
              <span class="pill">{c.status}</span>
              <span class="pill">v{c.version}</span>
            </div>
            <span class="muted">{c.subject || '—'}</span>
          </a>
          <button class="menu-btn" onclick={() => openEdit(c)} title="Edit curriculum">⋮</button>
        </div>
      {/each}
      {#if curriculaPages > 1}
        <div class="pagination">
          <button class="pg-btn" onclick={() => curriculaPage = 0} disabled={curriculaPage === 0} title="First page">⟨⟨</button>
          <button class="pg-btn" onclick={() => curriculaPage--} disabled={curriculaPage === 0} title="Previous page">⟨</button>
          <div class="pg-numbers">
            {#each Array(curriculaPages) as _, i}
              <button class="pg-num" class:active={i === curriculaPage} onclick={() => curriculaPage = i}>{i + 1}</button>
            {/each}
          </div>
          <button class="pg-btn" onclick={() => curriculaPage++} disabled={curriculaPage >= curriculaPages - 1} title="Next page">⟩</button>
          <button class="pg-btn" onclick={() => curriculaPage = curriculaPages - 1} disabled={curriculaPage >= curriculaPages - 1} title="Last page">⟩⟩</button>
          <span class="muted pg-count">{curriculaPage * PAGE_SIZE + 1}–{Math.min((curriculaPage + 1) * PAGE_SIZE, curriculaTotal)} of {curriculaTotal}</span>
        </div>
      {/if}
    {/if}
  </section>

  <section>
    <div class="sec-head"><h2>Recent tests</h2><a href="/tests">+ New</a></div>
    {#if loading}
      <p class="muted">Loading…</p>
    {:else if tests.length === 0}
      <div class="card empty">No tests yet. <a href="/tests">Generate one →</a></div>
    {:else}
      {#each testsSlice as t}
        <a class="card row" href={`/tests?id=${t.id}`}>
          <div><strong>{t.title}</strong> <span class="pill">{t.kind.toUpperCase()}</span></div>
          <span class="muted">{t.completed ? `${t.score}%` : 'not taken'}</span>
        </a>
      {/each}
      {#if testsPages > 1}
        <div class="pagination">
          <button class="pg-btn" onclick={() => testsPage = 0} disabled={testsPage === 0} title="First page">⟨⟨</button>
          <button class="pg-btn" onclick={() => testsPage--} disabled={testsPage === 0} title="Previous page">⟨</button>
          <div class="pg-numbers">
            {#each Array(testsPages) as _, i}
              <button class="pg-num" class:active={i === testsPage} onclick={() => testsPage = i}>{i + 1}</button>
            {/each}
          </div>
          <button class="pg-btn" onclick={() => testsPage++} disabled={testsPage >= testsPages - 1} title="Next page">⟩</button>
          <button class="pg-btn" onclick={() => testsPage = testsPages - 1} disabled={testsPage >= testsPages - 1} title="Last page">⟩⟩</button>
          <span class="muted pg-count">{testsPage * PAGE_SIZE + 1}–{Math.min((testsPage + 1) * PAGE_SIZE, testsTotal)} of {testsTotal}</span>
        </div>
      {/if}
    {/if}
  </section>
</div>

<!-- ── Navigation tiles ───────────────────────────────────────────────── -->
<div class="tiles">
  {#each tiles as t}
    <a class="card tile" href={t.href}>
      <h2>{t.title}</h2>
      <p class="muted">{t.body}</p>
    </a>
  {/each}
</div>

<!-- ── Recent scores (with retake/scramble/regenerate actions) ─────── -->
{#if stats && recentTotal > 0}
  <section class="recent-scores-section">
    <h2>Recent scores</h2>
    {#if error}<p class="error" style="margin: 0 0 0.5rem">{error}</p>{/if}
    {#if actionLoading && regenProgress}
      <div class="regen-bar">
        <div class="progress-bar"><div class="progress-fill" style="width: {regenProgress.pct}%"></div></div>
        <span class="muted" style="font-size: 0.8rem">{regenProgress.message}</span>
      </div>
    {/if}
    <div class="perf-list">
      {#each recentSlice as s}
        <div class="card perf-row-wrap" class:suppressed={s.suppressed}>
          <a class="perf-row-link" href={`/tests?id=${s.id}`}>
            <strong class="perf-title">{s.title}</strong>
            <div class="perf-meta">
              <span class="muted">{fmtDateTime(s.date)} · {s.num_questions} question{s.num_questions === 1 ? '' : 's'}{s.suppressed ? ' · excluded from stats' : ''}</span>
              <div class="perf-bar-wrap">
                <div class="perf-bar" style="width: {s.score}%; background: {s.suppressed ? 'var(--text-dim)' : s.score < 50 ? 'var(--danger)' : s.score < 75 ? 'var(--warning)' : 'var(--success)'}"></div>
              </div>
              <span class="perf-pct" style="color: {s.suppressed ? 'var(--text-dim)' : s.score < 50 ? 'var(--danger)' : s.score < 75 ? 'var(--warning)' : 'var(--success)'}">{s.score}%</span>
            </div>
          </a>
          <div class="row-actions">
            <button class="act-btn" title="Retake (identical)" onclick={() => openAction(s.id, 'retake')} disabled={actionLoading}>↻</button>
            <button class="act-btn" title="Scramble (randomized)" onclick={() => openAction(s.id, 'scramble')} disabled={actionLoading}>⧉</button>
            {#if canRegenerate(s.id)}
              <button class="act-btn" title="Regenerate (new questions)" onclick={() => openAction(s.id, 'regenerate')} disabled={actionLoading}>✦</button>
            {/if}
            <button class="act-btn" class:supp-on={s.suppressed}
              title={s.suppressed ? 'Reactivate (include in stats)' : 'Suppress (exclude from stats)'}
              onclick={() => toggleSuppress(s.id)} disabled={actionLoading || suppressBusy === s.id}>⊘</button>
            {#if s.suppressed && isDevTestAccount}
              <!-- lucent: dev/test account only, for development and testing purposes -->
              <button class="act-btn act-btn-danger" title="Delete permanently (dev/test only)"
                onclick={() => deleteScore(s.id)} disabled={actionLoading || deleteBusy === s.id}>🗑</button>
            {/if}
          </div>
        </div>
      {/each}
    </div>
    {#if recentPages > 1}
      <div class="pagination">
        <button class="pg-btn" onclick={() => recentPage = 0} disabled={recentPage === 0} title="First page">⟨⟨</button>
        <button class="pg-btn" onclick={() => recentPage--} disabled={recentPage === 0} title="Previous page">⟨</button>
        <div class="pg-numbers">
          {#each Array(recentPages) as _, i}
            <button class="pg-num" class:active={i === recentPage} onclick={() => recentPage = i}>{i + 1}</button>
          {/each}
        </div>
        <button class="pg-btn" onclick={() => recentPage++} disabled={recentPage >= recentPages - 1} title="Next page">⟩</button>
        <button class="pg-btn" onclick={() => recentPage = recentPages - 1} disabled={recentPage >= recentPages - 1} title="Last page">⟩⟩</button>
        <span class="muted pg-count">{recentPage * PAGE_SIZE + 1}–{Math.min((recentPage + 1) * PAGE_SIZE, recentTotal)} of {recentTotal}</span>
      </div>
    {/if}
  </section>
{/if}

<!-- ── Modals ─────────────────────────────────────────────────────────── -->
{#if actionModal && actionTarget}
  <div class="modal-overlay" role="presentation" onclick={(e) => { if (e.target === e.currentTarget) { actionModal = null; } }}>
    <div class="modal" role="dialog" aria-modal="true" tabindex="-1" use:dialog={() => { actionModal = null; }}>
      {#if actionModal === 'retake'}
        <h2>Retake this test?</h2>
        <p class="muted">Take the exact same questions again. Both attempts are saved separately.</p>
      {:else if actionModal === 'scramble'}
        <h2>Scramble this test?</h2>
        <p class="muted">Same questions with randomized order and shuffled answer choices. Both versions saved.</p>
      {:else if actionModal === 'regenerate'}
        <h2>Regenerate this test?</h2>
        <p class="muted">Generate brand new questions using the same topic, difficulty, and parameters. This may take a moment.</p>
      {/if}
      <p style="font-size: 0.85rem; color: var(--text-dim)"><strong>{actionTarget.title}</strong></p>
      <div class="modal-footer">
        <div>
          <button class="btn" onclick={() => actionModal = null}>Cancel</button>
          <button class="btn btn-primary" onclick={performAction}>
            {actionModal === 'retake' ? 'Retake' : actionModal === 'scramble' ? 'Scramble' : 'Regenerate'}
          </button>
        </div>
      </div>
    </div>
  </div>
{/if}

{#if editingId !== null}
  <div class="modal-overlay" role="presentation" onclick={(e) => { if (e.target === e.currentTarget) { closeEdit(); } }}>
    <div class="modal" role="dialog" aria-modal="true" tabindex="-1" onclick={e => e.stopPropagation()} onkeydown={e => e.stopPropagation()}>
      <h2>Edit Curriculum</h2>
      {#if error}<p class="error" style="margin: 0.5rem 0;">{error}</p>{/if}
      <div class="form-group">
        <label for="f1">Title</label>
        <input id="f1" type="text" class="input" bind:value={editForm.title} />
      </div>
      <div class="form-group">
        <label for="f2">Subject</label>
        <input id="f2" type="text" class="input" bind:value={editForm.subject} />
      </div>
      <div class="form-group">
        <label for="f3">Description</label>
        <textarea id="f3" class="input" rows="3" bind:value={editForm.description}></textarea>
      </div>
      <div class="modal-footer">
        <button class="btn btn-danger" onclick={() => showConfirmDelete = editingId} disabled={saving || deleting}>
          Delete
        </button>
        <div>
          <button class="btn" onclick={closeEdit} disabled={saving || deleting}>Cancel</button>
          <button class="btn btn-primary" onclick={saveEdit} disabled={saving || deleting || !editForm.title.trim()}>
            {saving ? 'Saving...' : 'Save'}
          </button>
        </div>
      </div>
    </div>
  </div>
{/if}

{#if showConfirmDelete !== null}
  <div class="modal-overlay" role="presentation" onclick={(e) => { if (e.target === e.currentTarget) { showConfirmDelete = null; } }}>
    <div class="modal" role="dialog" aria-modal="true" tabindex="-1" onclick={e => e.stopPropagation()} onkeydown={e => e.stopPropagation()}>
      <h2>Delete Curriculum?</h2>
      <p class="muted">This action cannot be undone. All lessons, tests, and progress for this curriculum will be deleted.</p>
      {#if error}<p class="error" style="margin: 0.5rem 0;">{error}</p>{/if}
      <div class="modal-footer">
        <div>
          <button class="btn" onclick={() => showConfirmDelete = null} disabled={deleting}>Cancel</button>
          <button class="btn btn-danger" onclick={() => showConfirmDelete != null && confirmDelete(showConfirmDelete)} disabled={deleting}>
            {deleting ? 'Deleting...' : 'Delete'}
          </button>
        </div>
      </div>
    </div>
  </div>
{/if}

{#if deletingDocId !== null}
  <div class="modal-overlay" role="presentation" onclick={(e) => { if (e.target === e.currentTarget) { deletingDocId = null; } }}>
    <div class="modal" role="dialog" aria-modal="true" tabindex="-1" onclick={e => e.stopPropagation()} onkeydown={e => e.stopPropagation()}>
      <h2>Delete Document?</h2>
      <p class="muted">This document will be permanently deleted.</p>
      <p style="font-size: 0.9rem; color: var(--text-bright)"><strong>{deletingDocTitle}</strong></p>
      <div class="modal-footer">
        <div>
          <button class="btn" onclick={() => deletingDocId = null} disabled={documentDeleteLoading}>Cancel</button>
          <button class="btn btn-danger" onclick={confirmDeleteDocument} disabled={documentDeleteLoading}>
            {documentDeleteLoading ? 'Deleting...' : 'Delete'}
          </button>
        </div>
      </div>
    </div>
  </div>
{/if}

<!-- ── Cards due for review (pinned to bottom) ──────────────────────── -->
{#if srsStats && srsStats.due_now > 0}
  <a href="/review" class="card due-banner">
    <strong>{srsStats.due_now} card{srsStats.due_now === 1 ? '' : 's'} due for review</strong>
    <span class="muted">{srsStats.due_today} due today · {srsStats.total_cards} total cards</span>
    <span class="btn btn-primary" style="margin-left: auto">Study now</span>
  </a>
{/if}

<style>
  /* ── Action buttons ────────────────────────────────────────────────── */
  .action-buttons { display: grid; grid-template-columns: repeat(3, 1fr); gap: 1rem; margin: 2rem 0 1.5rem; }
  .action-btn {
    display: flex; flex-direction: column; gap: 0.6rem; padding: 1.5rem 1.4rem;
    background: linear-gradient(135deg, var(--tint) 0%, var(--accent-glow) 100%);
    border: 1px solid var(--accent-dim); border-radius: 8px;
    text-decoration: none; color: inherit; cursor: pointer;
    transition: all 0.2s ease; position: relative;
  }
  .action-btn:hover {
    border-color: var(--accent);
    background: linear-gradient(135deg, var(--accent-glow) 0%, var(--tint) 100%);
    box-shadow: 0 4px 16px var(--accent-glow);
  }
  .action-btn:active { transform: translateY(1px); }
  .action-icon {
    position: absolute; top: 0.8rem; right: 0.8rem;
    width: 2.5rem; height: 2.5rem; border-radius: 6px;
    display: flex; align-items: center; justify-content: center;
    font-size: 1.3rem; font-weight: 600; color: white;
    box-shadow: 0 2px 8px var(--shadow);
  }
  .action-title { font-size: 1.1rem; font-weight: 600; color: var(--text-bright); }
  .action-subtitle { font-size: 0.9rem; color: var(--text-dim); line-height: 1.5; }

  /* ── Stat overview ─────────────────────────────────────────────────── */
  .stat-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 0.8rem; margin: 1.5rem 0; }
  .stat-card { text-align: center; padding: 1rem 0.6rem; display: flex; flex-direction: column; gap: 0.3rem; }
  .stat-value { font-family: var(--serif); font-size: 1.8rem; color: var(--text-bright); }
  .stat-label { font-size: 0.78rem; color: var(--text-dim); text-transform: uppercase; letter-spacing: 0.5px; }

  .due-banner {
    display: flex; align-items: center; gap: 1rem; padding: 0.8rem 1.2rem;
    border-color: var(--accent-dim); margin: 1rem 0;
    transition: border-color 0.15s, box-shadow 0.15s;
  }
  .due-banner:hover { text-decoration: none; box-shadow: 0 0 18px var(--accent-glow); }

  /* ── Charts ────────────────────────────────────────────────────────── */
  .charts { display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; margin: 1rem 0 1.5rem; }
  .chart-card { padding: 1rem 1.2rem; }
  .chart-card h2 { margin: 0 0 0.8rem; font-size: 1.05rem; }
  .chart-wrap { position: relative; height: 280px; }
  .chart-wrap.radar { height: 320px; }

  .storage-summary { margin-bottom: 1.5rem; }
  .storage-summary h2 { margin: 0 0 0.8rem; font-size: 1.05rem; }
  .storage-container { display: grid; grid-template-columns: 1fr 3fr; gap: 1.2rem; }
  .storage-chart { min-width: 0; }
  .storage-list { display: flex; flex-direction: column; gap: 0.6rem; }
  .storage-info { display: flex; justify-content: space-between; align-items: center; font-size: 0.9rem; }
  .storage-info span:first-child { color: var(--text-dim); }
  .storage-info strong { font-size: 1rem; }
  .divider { height: 1px; background: var(--border); margin: 0.2rem 0; }
  .storage-breakdown { display: flex; flex-direction: column; gap: 0.4rem; font-size: 0.85rem; }
  .storage-item { display: flex; justify-content: space-between; align-items: center; padding: 0.2rem 0; }
  .storage-label { color: var(--text-dim); }
  .storage-val { text-align: right; min-width: 4rem; }
  .top-curricula { font-size: 0.85rem; }
  .curriculum-item { display: flex; gap: 0.3rem; align-items: center; line-height: 1.3; padding: 0.3rem; border-radius: 4px; text-decoration: none; color: inherit; transition: background-color 0.15s; }
  .curriculum-item:hover { background-color: var(--bg-alt); }
  .curriculum-item .rank { color: var(--text-dim); min-width: 1.2rem; flex-shrink: 0; }
  .curriculum-item .title { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .curriculum-item .size { color: var(--text-dim); flex-shrink: 0; }

  .srs-summary { margin-bottom: 1.5rem; }
  .srs-summary h2 { margin: 0 0 0.8rem; font-size: 1.05rem; }
  .srs-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 0.8rem; }
  .srs-grid > div { display: flex; flex-direction: column; gap: 0.2rem; }
  .srs-grid strong { font-size: 1.1rem; }

  .documents-summary { margin-bottom: 1.5rem; }
  .documents-summary h2 { margin: 0 0 0.8rem; font-size: 1.05rem; }
  .documents-list { display: flex; flex-direction: column; gap: 0.5rem; }
  .doc-item { display: flex; gap: 0.8rem; align-items: center; padding: 0.6rem 0.8rem; border-radius: 4px; background: var(--bg-alt); }
  .doc-rank { color: var(--text-dim); min-width: 1.5rem; text-align: right; font-size: 0.9rem; font-weight: 600; }
  .doc-info { flex: 1; min-width: 0; }
  .doc-title { font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 0.95rem; color: inherit; text-decoration: none; border-bottom: 1px solid var(--accent); transition: color 0.15s, opacity 0.15s; cursor: pointer; }
  .doc-title:hover { color: var(--accent); opacity: 0.8; }
  .doc-meta { display: flex; align-items: center; gap: 0.4rem; font-size: 0.8rem; color: var(--text-dim); margin-top: 0.2rem; }
  .doc-kind { background: var(--accent-glow); color: var(--accent); padding: 0.1rem 0.4rem; border-radius: 3px; font-weight: 500; }
  .doc-status { font-size: 0.75rem; text-transform: capitalize; }
  .doc-size { text-align: right; min-width: 4.5rem; font-family: var(--mono); font-size: 0.9rem; color: var(--text-bright); font-weight: 500; }
  .doc-delete-btn { padding: 0.3rem 0.5rem; border: 1px solid transparent; background: transparent; color: var(--text-dim); font-size: 0.9rem; cursor: pointer; border-radius: 4px; transition: color 0.15s, border-color 0.15s, background 0.15s; flex-shrink: 0; }
  .doc-delete-btn:hover:not(:disabled) { color: var(--danger); border-color: var(--danger); background: var(--danger-tint); }
  .doc-delete-btn:disabled { opacity: 0.4; cursor: not-allowed; }

  /* ── Tiles ──────────────────────────────────────────────────────────── */
  .tiles { display: grid; grid-template-columns: repeat(3, 1fr); gap: 1rem; margin: 1rem 0 2rem; }
  .tile { display: flex; flex-direction: column; gap: 0.25rem; padding: 0.85rem 1.2rem; transition: border-color 0.15s, box-shadow 0.15s; }
  .tile h2 { margin: 0; font-size: 1.15rem; }
  .tile p { margin: 0; font-size: 0.88rem; }
  .tile:hover { text-decoration: none; border-color: var(--accent-dim); box-shadow: 0 0 22px var(--accent-glow); }

  /* ── Lists ──────────────────────────────────────────────────────────── */
  .cols { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 1.5rem; margin-top: 1.5rem; }
  .sec-head { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 0.7rem; }

  .row-wrapper { display: flex; align-items: center; gap: 0.6rem; margin-bottom: 0.6rem; padding: 0; }
  .row { display: flex; justify-content: space-between; align-items: center; flex: 1; margin-bottom: 0; }
  .row:hover { text-decoration: none; border-color: var(--accent-dim); }
  .row div { display: flex; align-items: center; gap: 0.5rem; }

  .menu-btn {
    padding: 0.4rem 0.6rem; border: none; background: transparent; color: var(--text-dim);
    font: inherit; font-size: 1rem; cursor: pointer; border-radius: 4px;
    transition: color 0.15s, background 0.15s;
  }
  .menu-btn:hover { background: var(--bg-alt); color: var(--text); }
  .menu-btn:active { background: var(--accent); color: var(--bg); }

  /* ── Recent scores ─────────────────────────────────────────────────── */
  .recent-scores-section { margin-top: 1.5rem; }
  .recent-scores-section h2 { margin-bottom: 0.7rem; }
  .perf-list { display: flex; flex-direction: column; gap: 0.5rem; }
  .perf-title { display: block; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
  .perf-meta { display: flex; align-items: center; gap: 0.6rem; }
  .perf-meta .muted { flex: 1; min-width: 0; font-size: 0.8rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .perf-bar-wrap { width: 80px; height: 6px; background: var(--border); border-radius: 3px; overflow: hidden; flex-shrink: 0; }
  .perf-bar { height: 100%; border-radius: 3px; transition: width 0.4s ease; }
  .perf-pct { font-family: var(--mono); font-size: 0.85rem; font-weight: 600; width: 3.5rem; text-align: right; flex-shrink: 0; }
  .perf-row-wrap { display: flex; align-items: center; gap: 0; padding: 0; margin: 0; }
  .perf-row-link {
    display: flex; flex-direction: column; gap: 0.15rem; padding: 0.6rem 1rem; flex: 1; min-width: 0;
    text-decoration: none; color: inherit; transition: opacity 0.15s;
  }
  .perf-row-link:hover { opacity: 0.85; }
  .row-actions { display: flex; gap: 0.2rem; padding: 0 0.5rem; flex-shrink: 0; }
  .act-btn {
    padding: 0.3rem 0.45rem; border: 1px solid transparent; background: transparent;
    color: var(--text-dim); font-size: 0.85rem; cursor: pointer; border-radius: 4px;
    transition: color 0.15s, border-color 0.15s, background 0.15s;
  }
  .act-btn:hover:not(:disabled) { color: var(--text); border-color: var(--accent-dim); background: var(--bg-alt); }
  .act-btn:disabled { opacity: 0.4; cursor: not-allowed; }
  .act-btn.supp-on { color: var(--warning); border-color: var(--warning); }
  .act-btn-danger:hover:not(:disabled) { color: var(--danger); border-color: var(--danger); background: var(--bg-alt); }

  .perf-row-wrap.suppressed .perf-row-link { opacity: 0.45; }
  .perf-row-wrap.suppressed .perf-title { color: var(--text-dim); font-weight: 400; }

  .regen-bar { display: flex; flex-direction: column; gap: 0.2rem; margin-bottom: 0.5rem; }
  .progress-bar { height: 5px; border-radius: 3px; background: var(--border); overflow: hidden; }
  .progress-fill { height: 100%; border-radius: 3px; background: var(--accent); transition: width 0.4s ease; }

  /* ── Modals ─────────────────────────────────────────────────────────── */
  .modal-overlay {
    position: fixed; top: 0; left: 0; right: 0; bottom: 0;
    background: var(--overlay); display: flex; align-items: center; justify-content: center;
    z-index: 1000;
  }
  .modal {
    background: var(--bg); border: 1px solid var(--border); border-radius: 8px;
    padding: 1.5rem; max-width: 400px; width: 90%; box-shadow: 0 10px 40px var(--shadow);
  }
  .modal h2 { margin: 0 0 1rem; }
  .form-group { margin-bottom: 1rem; }
  .form-group label { display: block; margin-bottom: 0.3rem; font-size: 0.9rem; color: var(--text-bright); }
  .form-group .input { width: 100%; }
  .modal-footer {
    display: flex; justify-content: space-between; align-items: center; gap: 0.6rem; margin-top: 1.5rem;
  }
  .modal-footer > div { display: flex; gap: 0.6rem; }

  .error { color: var(--danger); font-size: 0.9rem; }
  .empty { color: var(--text-dim); }

  /* ── Pagination ─────────────────────────────────────────────────────── */
  .pagination { display: flex; align-items: center; justify-content: center; gap: 0.4rem; margin-top: 0.6rem; }
  .pg-btn {
    padding: 0.3rem 0.5rem; border: 1px solid var(--border); background: var(--bg-alt);
    color: var(--text-dim); border-radius: 4px; cursor: pointer; font: inherit; font-size: 0.82rem;
    transition: border-color 0.15s, color 0.15s, background 0.15s;
  }
  .pg-btn:hover:not(:disabled) { border-color: var(--accent-dim); color: var(--text); }
  .pg-btn:disabled { opacity: 0.3; cursor: not-allowed; }
  .pg-numbers { display: flex; gap: 0.2rem; }
  .pg-num {
    width: 1.7rem; height: 1.7rem; display: grid; place-items: center;
    border: 1px solid var(--border); background: var(--bg-alt); color: var(--text-dim);
    border-radius: 4px; cursor: pointer; font: inherit; font-size: 0.82rem;
    transition: border-color 0.15s, color 0.15s, background 0.15s;
  }
  .pg-num:hover { border-color: var(--accent-dim); color: var(--text); }
  .pg-num.active { border-color: var(--accent); color: var(--accent); background: var(--tint); }
  .pg-count { font-size: 0.78rem; margin-left: 0.4rem; white-space: nowrap; }

  @media (max-width: 720px) { .tiles, .cols, .charts, .action-buttons { grid-template-columns: 1fr; } .srs-grid { grid-template-columns: repeat(2, 1fr); } .storage-container { grid-template-columns: 1fr; } }
.import-btn { cursor: pointer; background: none; border: 0; padding: 0; font: inherit; color: var(--accent); text-decoration: underline; }
</style>
