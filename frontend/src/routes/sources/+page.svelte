<script lang="ts">
  import { dialog } from '$lib/dom';
  import { onMount } from 'svelte';
  import { apiGet, apiGetText, apiPost, apiDelete, apiUpload, pollJob } from '$lib/api';

  interface Source {
    id: number;
    origin: string;
    kind: string;
    title: string;
    url: string | null;
    bytes: number;
    status: string;
    error: string | null;
    extracted_text_length: number;
    credibility: { score?: number; rationale?: string } | null;
    created_at: string;
  }

  let sources = $state<Source[]>([]);
  let loading = $state(true);
  let uploading = $state(false);
  let urlIngesting = $state(false);
  let error = $state('');
  let urlInput = $state('');
  let dragover = $state(false);
  let retrying = $state<number | null>(null);

  // Research mode
  // Text viewer
  let viewingSource = $state<Source | null>(null);
  let viewerText = $state('');
  let viewerLoading = $state(false);
  let viewerError = $state('');

  // Research mode
  let researchQuery = $state('');
  let researching = $state(false);
  let researchError = $state('');
  let researchResults = $state<any | null>(null);

  const ALLOWED = '.pdf,.docx,.pptx,.xlsx,.txt,.md';
  const KIND_LABELS: Record<string, string> = {
    pdf: 'PDF', docx: 'DOCX', pptx: 'PPTX', xlsx: 'XLSX',
    txt: 'TXT', md: 'MD', url: 'URL', web_search: 'WEB'
  };
  const ORIGIN_LABELS: Record<string, string> = {
    upload: 'Upload', web: 'Web', generated: 'Generated'
  };
  const STATUS_LABELS: Record<string, string> = {
    pending: 'Pending', extracting: 'Extracting...', chunked: 'Chunked',
    embedded: 'Embedded', failed: 'Failed'
  };

  onMount(async () => {
    await refresh();
    startPollingExtractingSources();
  });

  async function refresh() {
    loading = true;
    error = '';
    try {
      sources = await apiGet('/api/sources');
    } catch (e: any) {
      error = e?.message ?? 'Failed to load sources. Is the backend running?';
    } finally {
      loading = false;
    }
  }

  async function handleFiles(files: FileList | null) {
    if (!files?.length) return;
    error = '';
    uploading = true;
    try {
      for (const file of files) {
        await apiUpload('/api/sources/upload', file);
      }
      await refresh();
    } catch (e: any) {
      error = e.message ?? 'Upload failed';
    } finally {
      uploading = false;
    }
  }

  function onFileInput(e: Event) {
    const input = e.target as HTMLInputElement;
    handleFiles(input.files);
    input.value = '';
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    dragover = false;
    handleFiles(e.dataTransfer?.files ?? null);
  }

  async function ingestUrl() {
    if (!urlInput.trim()) return;
    error = '';
    urlIngesting = true;
    try {
      await apiPost('/api/sources/url', { url: urlInput.trim() });
      urlInput = '';
      await refresh();
    } catch (e: any) {
      error = e.message ?? 'URL ingest failed';
    } finally {
      urlIngesting = false;
    }
    startPollingExtractingSources();
  }

  let pollTimer: ReturnType<typeof setTimeout> | null = null;

  function startPollingExtractingSources() {
    if (pollTimer) return;
    pollExtractingSources();
  }

  async function pollExtractingSources() {
    pollTimer = null;
    const extracting = sources.filter(s => s.status === 'extracting' || s.status === 'pending');
    if (extracting.length === 0) return;
    let changed = false;
    for (const s of extracting) {
      try {
        const updated = await apiGet(`/api/sources/${s.id}`);
        if (updated.status !== s.status) {
          const idx = sources.findIndex(x => x.id === s.id);
          if (idx >= 0) sources[idx] = updated;
          changed = true;
        }
      } catch { /* ignore */ }
    }
    if (changed) sources = [...sources];
    const stillPending = sources.some(s => s.status === 'extracting' || s.status === 'pending');
    if (stillPending) {
      pollTimer = setTimeout(pollExtractingSources, 2000);
    }
  }

  async function remove(id: number) {
    try {
      await apiDelete(`/api/sources/${id}`);
      sources = sources.filter(s => s.id !== id);
    } catch (e: any) {
      error = e?.message ?? 'Delete failed';
    }
  }

  async function retrySource(id: number) {
    retrying = id;
    error = '';
    try {
      await apiPost(`/api/sources/${id}/retry`);
      await refresh();
    } catch (e: any) {
      error = e?.message ?? 'Retry failed';
    } finally {
      retrying = null;
    }
  }

  let researchProgress = $state<{ stage: string; message: string; pct: number } | null>(null);

  async function doResearch() {
    if (!researchQuery.trim()) return;
    researchError = '';
    researching = true;
    researchResults = null;
    researchProgress = null;
    try {
      const { job_id } = await apiPost('/api/sources/research/async', {
        query: researchQuery.trim(),
        n: 6
      });
      researchResults = await pollJob(
        job_id,
        (_status, progress) => { if (progress) researchProgress = progress; },
        2000, 600000, '/api/sources/research/job'
      );
      await refresh();
    } catch (e: any) {
      researchError = e?.message ?? 'Research failed. Is the backend running?';
    } finally {
      researching = false;
      researchProgress = null;
    }
  }

  async function viewSource(src: Source) {
    if (src.extracted_text_length === 0) return;
    viewingSource = src;
    viewerText = '';
    viewerError = '';
    viewerLoading = true;
    try {
      viewerText = await apiGetText(`/api/sources/${src.id}/text`);
    } catch (e: any) {
      viewerError = e?.message ?? 'Failed to load text';
    } finally {
      viewerLoading = false;
    }
  }

  function closeViewer() {
    viewingSource = null;
    viewerText = '';
    viewerError = '';
  }

  function fmtBytes(b: number): string {
    if (b < 1024) return `${b} B`;
    if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
    return `${(b / (1024 * 1024)).toFixed(1)} MB`;
  }

  function fmtLen(n: number): string {
    if (n < 1000) return `${n} chars`;
    return `${(n / 1000).toFixed(1)}k chars`;
  }
</script>

<h1>Knowledge Sources</h1>
<p class="muted">Upload documents, paste URLs, or research topics to build your knowledge corpus.</p>

<div class="notice">
  <strong>These sources power more than curriculum creation.</strong>
  Lessons, Professor chat, and source-based tests all pull from this corpus.
  Removing a source degrades grounding and citations in those features.
</div>

<!-- Upload zone -->
<div
  class="card drop-zone" class:dragover
  role="button" tabindex="0"
  ondragover={(e) => { e.preventDefault(); dragover = true; }}
  ondragleave={() => (dragover = false)}
  ondrop={onDrop}
>
  <p>{uploading ? 'Uploading...' : 'Drag & drop files here, or'}</p>
  <label class="btn btn-primary file-btn">
    Browse files
    <input type="file" accept={ALLOWED} multiple onchange={onFileInput} hidden />
  </label>
  <p class="muted small">PDF, DOCX, PPTX, XLSX, TXT, MD</p>
</div>

<!-- URL input -->
<div class="card url-row">
  <input
    class="input"
    bind:value={urlInput}
    placeholder="Paste a URL to extract article text..."
    onkeydown={(e) => e.key === 'Enter' && ingestUrl()}
  />
  <button class="btn btn-primary" onclick={ingestUrl} disabled={urlIngesting || !urlInput.trim()}>
    {urlIngesting ? 'Fetching...' : 'Ingest URL'}
  </button>
</div>

<!-- Research input -->
<div class="card url-row">
  <input
    class="input"
    bind:value={researchQuery}
    placeholder="Research a topic (searches the web, scores credibility, ingests vetted sources)..."
    onkeydown={(e) => e.key === 'Enter' && doResearch()}
  />
  <button class="btn btn-primary" onclick={doResearch} disabled={researching || !researchQuery.trim()}>
    {researching ? 'Researching...' : 'Research'}
  </button>
</div>

{#if researching && researchProgress}
  <div class="card regen-bar">
    <div class="progress-bar"><div class="progress-fill" style="width: {researchProgress.pct}%"></div></div>
    <span class="muted small">{researchProgress.message}</span>
  </div>
{/if}

{#if researchError}<p class="error">{researchError}</p>{/if}

<!-- Research results -->
{#if researchResults}
  <div class="card research-results">
    <h3>Research: "{researchResults.query}"</h3>
    <p class="muted small">Threshold: {researchResults.threshold?.toFixed(2)} | Accepted: {researchResults.accepted?.length ?? 0} | Rejected: {researchResults.rejected?.length ?? 0}</p>
    {#if researchResults.accepted?.length}
      {#each researchResults.accepted as c}
        <div class="res-row accepted">
          <span class="pill score ok">{c.score.toFixed(2)}</span>
          <a href={c.url} target="_blank" rel="noopener" class="res-title">{c.title}</a>
          <span class="pill" class:ok={c.status === 'embedded'}>{c.status ?? 'pending'}</span>
        </div>
      {/each}
    {/if}
    {#if researchResults.rejected?.length}
      <details class="rejected-details">
        <summary class="muted small">{researchResults.rejected.length} rejected</summary>
        {#each researchResults.rejected as c}
          <div class="res-row rejected">
            <span class="pill score bad">{c.score.toFixed(2)}</span>
            <span class="res-title muted">{c.title}</span>
            <span class="muted small">{c.fetch_error ?? c.rationale}</span>
          </div>
        {/each}
      </details>
    {/if}
  </div>
{/if}

{#if error}<p class="error">{error}</p>{/if}

<!-- Source list -->
{#if loading}
  <p class="muted">Loading sources...</p>
{:else if sources.length === 0}
  <div class="card empty">
    <p><b>No sources yet.</b> Sources are what PATH teaches from: its lessons quote them, and the AI tutor
      cites them with [1], [2]… so you can check every claim.</p>
    <p>Upload a PDF, Word or text file, paste a web address, or let PATH research a topic above. Sources
      you add while designing a curriculum show up here too.</p>
  </div>
{:else}
  <div class="source-list">
    {#each sources as src}
      <div class="card source-row">
        <div class="source-info">
          <div class="source-top">
            <span class="pill kind">{KIND_LABELS[src.kind] ?? src.kind}</span>
            <span class="pill origin">{ORIGIN_LABELS[src.origin] ?? src.origin}</span>
            <button class="source-title-btn" class:viewable={src.extracted_text_length > 0}
              onclick={() => viewSource(src)}
              disabled={src.extracted_text_length === 0}
              title={src.extracted_text_length > 0 ? 'View extracted text' : 'No text available'}>
              {src.title}
            </button>
            <span class="pill status"
              class:failed={src.status === 'failed'}
              class:ok={src.status === 'embedded'}
              class:chunked={src.status === 'chunked'}>
              {STATUS_LABELS[src.status] ?? src.status}
            </span>
          </div>
          <div class="source-meta muted small">
            {fmtBytes(src.bytes)}
            {#if src.extracted_text_length > 0}
              &middot; {fmtLen(src.extracted_text_length)} extracted
            {/if}
            {#if src.credibility?.score != null}
              &middot; credibility: {src.credibility.score.toFixed(2)}
              {#if src.credibility.rationale}
                <span class="cred-rationale" title={src.credibility.rationale}>({src.credibility.rationale.slice(0, 60)}{src.credibility.rationale.length > 60 ? '...' : ''})</span>
              {/if}
            {/if}
            {#if src.error}
              &middot; <span class="error">{src.error}</span>
            {/if}
          </div>
        </div>
        <div class="source-actions">
          {#if src.status === 'failed'}
            <button class="btn btn-retry" onclick={() => retrySource(src.id)} disabled={retrying === src.id}
              title="Retry ingestion">
              {retrying === src.id ? '...' : '↻'}
            </button>
          {/if}
          <button class="btn btn-del" onclick={() => remove(src.id)} title="Delete source">&times;</button>
        </div>
      </div>
    {/each}
  </div>
{/if}

{#if viewingSource}
  <div class="viewer-backdrop" role="presentation" onclick={closeViewer}></div>
  <div class="viewer-panel" role="dialog" aria-modal="true" aria-label="Source viewer" tabindex="-1" use:dialog={closeViewer}>
    <div class="viewer-header">
      <div class="viewer-title-row">
        <span class="pill kind">{KIND_LABELS[viewingSource.kind] ?? viewingSource.kind}</span>
        <strong class="viewer-title">{viewingSource.title}</strong>
      </div>
      <div class="viewer-meta muted small">
        {fmtBytes(viewingSource.bytes)}
        {#if viewingSource.extracted_text_length > 0}
          &middot; {fmtLen(viewingSource.extracted_text_length)}
        {/if}
        {#if viewingSource.url}
          &middot; <a href={viewingSource.url} target="_blank" rel="noopener">original</a>
        {/if}
      </div>
      <button class="btn-close" onclick={closeViewer} title="Close">&times;</button>
    </div>
    <div class="viewer-body">
      {#if viewerLoading}
        <p class="muted">Loading text...</p>
      {:else if viewerError}
        <p class="error">{viewerError}</p>
      {:else}
        <pre class="viewer-text">{viewerText}</pre>
      {/if}
    </div>
  </div>
{/if}

<svelte:window onkeydown={(e) => e.key === 'Escape' && viewingSource && closeViewer()} />

<style>
  .notice {
    margin-top: 1rem; padding: 0.75rem 1rem;
    border: 1px solid var(--accent-dim);
    border-left: 3px solid var(--accent-dim);
    border-radius: var(--radius, 6px);
    background: var(--bg-alt);
    color: var(--text-dim);
    font-size: 0.88rem; line-height: 1.5;
  }
  .notice strong { color: var(--text); }
  .drop-zone {
    display: flex; flex-direction: column; align-items: center; gap: 0.5rem;
    padding: 2rem; margin-top: 1rem;
    border: 2px dashed var(--border-strong); border-radius: var(--radius);
    text-align: center; cursor: pointer;
    transition: border-color 0.15s, background 0.15s;
  }
  .drop-zone.dragover {
    border-color: var(--accent-dim);
    background: var(--accent-glow);
  }
  .file-btn { cursor: pointer; }
  .url-row {
    display: flex; gap: 0.6rem; align-items: center;
    margin-top: 0.7rem; padding: 0.8rem 1rem;
  }
  .url-row .input { flex: 1; }
  .source-list { margin-top: 1.2rem; display: flex; flex-direction: column; gap: 0.5rem; }
  .source-row {
    display: flex; justify-content: space-between; align-items: center;
    padding: 0.8rem 1rem;
  }
  .source-info { flex: 1; min-width: 0; }
  .source-top { display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap; }
  .source-title-btn {
    background: none; border: none; padding: 0; margin: 0; font: inherit; color: inherit;
    text-align: left; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    max-width: 400px; font-weight: 600; cursor: default;
  }
  .source-title-btn.viewable { cursor: pointer; }
  .source-title-btn.viewable:hover { color: var(--accent, var(--text)); text-decoration: underline; }
  .source-meta { margin-top: 0.25rem; }
  .source-actions { display: flex; gap: 0.3rem; flex-shrink: 0; }
  .small { font-size: 0.82rem; }
  .kind { background: var(--bg-alt); }
  .origin { background: var(--bg-alt); font-size: 0.75rem; }
  .status.ok { border-color: var(--success); color: var(--success); }
  .status.chunked { border-color: var(--accent-dim); color: var(--accent-dim); }
  .status.failed { border-color: var(--danger); color: var(--danger); }
  .btn-del {
    background: none; border: 1px solid var(--border); color: var(--text-dim);
    width: 28px; height: 28px; padding: 0; font-size: 1.1rem; line-height: 1;
    border-radius: 6px; flex-shrink: 0;
  }
  .btn-del:hover { border-color: var(--danger); color: var(--danger); }
  .btn-retry {
    background: none; border: 1px solid var(--border); color: var(--text-dim);
    width: 28px; height: 28px; padding: 0; font-size: 1rem; line-height: 1;
    border-radius: 6px; flex-shrink: 0;
  }
  .btn-retry:hover { border-color: var(--accent); color: var(--accent); }
  .empty { color: var(--text-dim); }
  .cred-rationale { font-style: italic; }

  /* Research results */
  .research-results { margin-top: 1rem; }
  .research-results h3 { margin: 0 0 0.4rem; font-size: 1rem; }
  .res-row { display: flex; align-items: center; gap: 0.5rem; padding: 0.4rem 0; }
  .res-row.accepted { border-left: 3px solid var(--success); padding-left: 0.5rem; margin-bottom: 0.3rem; }
  .res-row.rejected { border-left: 3px solid var(--danger); padding-left: 0.5rem; margin-bottom: 0.3rem; opacity: 0.8; }
  .res-title { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-decoration: none; color: var(--text); }
  .res-title:hover { text-decoration: underline; }
  .pill.score { font-variant-numeric: tabular-nums; }
  .pill.score.ok { border-color: var(--success); color: var(--success); }
  .pill.score.bad { border-color: var(--danger); color: var(--danger); }
  .rejected-details { margin-top: 0.5rem; }
  .rejected-details summary { cursor: pointer; }
  .regen-bar { display: flex; flex-direction: column; gap: 0.3rem; margin-top: 0.7rem; padding: 0.8rem 1rem; }
  .progress-bar { height: 5px; border-radius: 3px; background: var(--border); overflow: hidden; }
  .progress-fill { height: 100%; border-radius: 3px; background: var(--accent); transition: width 0.4s ease; }

  /* Text viewer panel */
  .viewer-backdrop {
    position: fixed; inset: 0; background: var(--overlay); z-index: 90;
  }
  .viewer-panel {
    position: fixed; top: 0; right: 0; bottom: 0; width: min(700px, 90vw);
    background: var(--bg); border-left: 1px solid var(--border);
    z-index: 100; display: flex; flex-direction: column;
    box-shadow: -4px 0 20px var(--shadow);
  }
  .viewer-header {
    display: flex; flex-direction: column; gap: 0.3rem;
    padding: 1rem 1.2rem; border-bottom: 1px solid var(--border);
    position: relative; flex-shrink: 0;
  }
  .viewer-title-row { display: flex; align-items: center; gap: 0.5rem; padding-right: 2rem; }
  .viewer-title { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .viewer-meta a { color: var(--accent, var(--text-dim)); }
  .btn-close {
    position: absolute; top: 0.8rem; right: 0.8rem;
    background: none; border: 1px solid var(--border); color: var(--text-dim);
    width: 30px; height: 30px; padding: 0; font-size: 1.2rem; line-height: 1;
    border-radius: 6px; cursor: pointer;
  }
  .btn-close:hover { border-color: var(--danger); color: var(--danger); }
  .viewer-body {
    flex: 1; overflow-y: auto; padding: 1rem 1.2rem;
  }
  .viewer-text {
    white-space: pre-wrap; word-break: break-word; font-family: inherit;
    font-size: 0.88rem; line-height: 1.6; margin: 0; color: var(--text);
  }
</style>
