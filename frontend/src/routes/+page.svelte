<script lang="ts">
  import { dialog } from '$lib/dom';
  import { onMount } from 'svelte';
  import { browser } from '$app/environment';
  import { chartColors, themeVersion } from '$lib/theme';
  import { user } from '$lib/stores';
  import { apiGet, apiPut, apiDelete } from '$lib/api';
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

  interface StorageStats {
    total_used_bytes: number;
    total_quota_bytes: number;
    percent_used: number;
    top_curricula: { curriculum_id: number; title: string; bytes: number }[];
    documents_bytes?: number;
  }

  let curricula = $state<Curriculum[]>([]);
  let storageStats = $state<StorageStats | null>(null);
  let loading = $state(true);

  // Edit state
  let editingId = $state<number | null>(null);
  let editForm = $state({ title: '', subject: '', description: '' });
  let showConfirmDelete = $state<number | null>(null);
  let deleting = $state(false);
  let saving = $state(false);
  let error = $state('');

  // Pagination
  const PAGE_SIZE = 8;
  let curriculaPage = $state(0);

  // Chart
  let storageCanvas = $state<HTMLCanvasElement | null>(null);
  let charts: Chart[] = [];

  // Resolved from the theme tokens; refreshed (with the charts) when the theme changes.
  let { tick: tickColor, accent: accentColor, danger: dangerColor, warning: warningColor, success: successColor, grid: gridColor, docs: docsColor, free: freeColor } = $state(browser ? chartColors() : {} as ReturnType<typeof chartColors>);

  onMount(async () => {
    try {
      [curricula, storageStats] = await Promise.all([
        apiGet('/api/curricula'),
        apiGet('/api/curricula/storage/stats').catch(() => null),
      ]);
    } finally {
      loading = false;
    }
  });

  function destroyCharts() { charts.forEach(c => c.destroy()); charts = []; }

  $effect(() => {
    if (loading) return;
    void $themeVersion;
    ({ tick: tickColor, accent: accentColor, danger: dangerColor, warning: warningColor, success: successColor, grid: gridColor, docs: docsColor, free: freeColor } = chartColors());
    destroyCharts();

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

  // ── Derived / pagination ────────────────────────────────────────────────
  const sortedCurricula = $derived([...curricula].sort((a, b) => b.id - a.id));
  const curriculaTotal = $derived(sortedCurricula.length);
  const curriculaPages = $derived(Math.ceil(curriculaTotal / PAGE_SIZE));
  const curriculaSlice = $derived(
    sortedCurricula.slice(curriculaPage * PAGE_SIZE, (curriculaPage + 1) * PAGE_SIZE)
  );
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

<!-- ── Storage utilization ───────────────────────────────────────────── -->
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

<!-- ── Your curricula (full width — no recent tests on Home) ───────────── -->
<section class="curricula-full">
  <div class="sec-head"><h2>Your curricula</h2><a href="/designer">+ New</a></div>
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

<!-- ── Modals ─────────────────────────────────────────────────────────── -->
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

  /* ── Storage ───────────────────────────────────────────────────────── */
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

  /* ── Your curricula ────────────────────────────────────────────────── */
  .curricula-full { margin-top: 1.5rem; }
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

  @media (max-width: 720px) { .action-buttons { grid-template-columns: 1fr; } .storage-container { grid-template-columns: 1fr; } }
</style>
