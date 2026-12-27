<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { page } from '$app/stores';
  import { apiGet, apiPost, apiPut, apiDelete, apiUpload, researchTopic, pollJob } from '$lib/api';
  import ChatPanel from '$lib/ChatPanel.svelte';

  const SYNTH_KEY = 'path_synthesis_job';

  // ── Conversation (the spine) ────────────────────────────────────────────
  let subject = $state('');
  let started = $state(false);
  let messages = $state<{ role: string; content: string }[]>([]);
  let busy = $state(false);
  let structure = $state<any | null>(null);
  let saving = $state(false);
  let sessionId = $state<number | null>(null);
  let synthError = $state('');
  let synthProgress = $state<{ stage: string; message: string; pct: number; elapsed_s?: number } | null>(null);
  let synthRetryable = $state(false);
  // Once true, the chat is locked — curriculum has been finalized.
  let done = $state(false);
  // When set, editing an existing curriculum instead of creating a new one.
  let editId = $state<number | null>(null);
  // 'replicate' mirrors a dropped syllabus verbatim instead of designing.
  let mode = $state<'design' | 'replicate'>('design');

  // ── Orphaned design sessions ────────────────────────────────────────────
  interface PastSession { id: number; title: string; message_count: number; updated_at: string; }
  let pastSessions = $state<PastSession[]>([]);
  let loadingPast = $state(true);

  async function loadPastSessions() {
    try { pastSessions = await apiGet('/api/curricula/design/sessions') ?? []; }
    catch { pastSessions = []; }
    finally { loadingPast = false; }
  }

  async function resumeSession(id: number) {
    const data = await apiGet(`/api/curricula/design/sessions/${id}`);
    sessionId = data.id;
    subject = data.subject;
    messages = data.messages.map((m: any) => ({ role: m.role, content: m.content }));
    started = true;
    done = data.messages?.some((m: any) => m.structure_snapshot != null) ?? false;
  }

  async function deleteSession(id: number) {
    await apiDelete(`/api/curricula/design/sessions/${id}`);
    pastSessions = pastSessions.filter((s) => s.id !== id);
  }

  // Readiness checklist — how clear the design intent is before we build.
  let readiness = $state<Record<string, any> | null>(null);

  // Gated web-research proposal raised by the architect (hybrid orchestration).
  let proposal = $state<{ query: string; reason: string } | null>(null);
  let proposalQuery = $state('');
  const readinessItems = [
    { key: 'goals', label: 'Goals' }, { key: 'level', label: 'Level' },
    { key: 'depth', label: 'Depth' }, { key: 'scope', label: 'Scope' },
    { key: 'pedagogy', label: 'Pedagogy' }
  ];

  // ── Attached materials — uploads + vetted web sources, scoped to this session ──
  interface Attached {
    id: number; title: string; kind: string; status: string | null; score?: number; origin: string;
  }
  let attached = $state<Attached[]>([]);
  let uploading = $state(false);
  let uploadError = $state('');
  let fileInput = $state<HTMLInputElement | null>(null);
  let dragging = $state(false);

  // ── Web research (Phase 4 engine, surfaced inline) ──────────────────────
  interface ResearchCandidate {
    url: string; title: string; score: number; rationale: string;
    accepted: boolean; source_id: number | null; status: string | null; fetch_error: string | null;
  }
  let researchQuery = $state('');
  let researching = $state(false);
  let researchError = $state('');
  let rejected = $state<ResearchCandidate[]>([]);
  let threshold = $state(0.5);

  // Sources that made it all the way to embedded are usable for grounded synthesis.
  const usable = $derived(attached.filter((s) => s.status === 'embedded'));

  async function loadCurriculumForEdit(id: number) {
    try {
      const c = await apiGet(`/api/curricula/${id}`);
      subject = c.subject ?? c.title ?? '';
      structure = c.structure;
      started = true;
      done = false;
      messages = [
        { role: 'user', content: `I'm editing my curriculum "${c.title}". The current structure is:\n\n${JSON.stringify(c.structure, null, 2)}` },
        { role: 'assistant', content: `I can see your **${c.title}** curriculum. What would you like to add, remove, or change?` },
      ];
    } catch {
      editId = null;
    }
  }

  function begin() {
    if (!subject.trim()) return;
    started = true;
    messages = [
      { role: 'assistant', content: `Let's design a curriculum on **${subject}**. Tell me what you're after — your goals, your current level, and how deep you want to go — or just think out loud if you're still figuring it out. Attach any materials you want it built from, and I can research the web when we hit a gap.` }
    ];
  }

  // ── Replicate mode: drop a syllabus → extract its exact structure ───────
  let replicateInput = $state<HTMLInputElement | null>(null);
  let repDragging = $state(false);

  function beginReplicate(files: FileList | File[]) {
    const file = Array.from(files)[0];
    if (!file) return;
    mode = 'replicate';
    started = true;
    if (!subject.trim()) subject = file.name.replace(/\.[^.]+$/, '');
    messages = [
      { role: 'assistant', content: `Ingesting **${file.name}** — I'll extract its exact structure for review.` }
    ];
    ingestFiles([file]);
  }

  function onReplicatePick(e: Event) {
    const input = e.target as HTMLInputElement;
    if (input.files?.length) beginReplicate(input.files);
    input.value = '';
  }

  function onReplicateDrop(e: DragEvent) {
    e.preventDefault();
    repDragging = false;
    if (e.dataTransfer?.files?.length) beginReplicate(e.dataTransfer.files);
  }

  function send(text: string) {
    if (done) return;
    messages = [...messages, { role: 'user', content: text }];
    turn();
  }

  function chatMessages() {
    return messages.map((m) => ({ role: m.role, content: m.content }));
  }

  async function turn() {
    busy = true;
    try {
      const res = await apiPost('/api/curricula/design/turn', {
        messages: chatMessages(), subject, session_id: sessionId,
        source_ids: usable.map((s) => s.id)
      });
      messages = [...messages, { role: 'assistant', content: res.reply }];
      if (res.session_id) sessionId = res.session_id;
      if (res.structure) structure = res.structure;
      if (res.readiness) readiness = res.readiness;
      proposal = res.research_proposal ?? null;
      if (proposal) proposalQuery = proposal.query;
    } catch (e: any) {
      const detail = e?.message ?? 'Unknown error';
      messages = [...messages, { role: 'assistant', content: `Design model error: ${detail}` }];
    } finally {
      busy = false;
    }
  }

  // ── Materials: drop/pick → background ingest → poll → nudge for direction ──
  // Upload returns immediately (status=extracting); ingestion runs server-side so a
  // big PDF never freezes the chat. We poll the source until it's embedded/failed.
  async function pollSource(id: number): Promise<string> {
    for (let i = 0; i < 120; i++) {  // ~3 min cap at 1.5s intervals
      await new Promise((r) => setTimeout(r, 1500));
      let s: any;
      try { s = await apiGet(`/api/sources/${id}`); } catch { continue; }
      attached = attached.map((a) => (a.id === id ? { ...a, status: s.status, score: s.credibility?.score } : a));
      if (s.status === 'embedded' || s.status === 'failed') return s.status;
    }
    return 'timeout';
  }

  async function ingestFiles(files: FileList | File[]) {
    uploadError = '';
    for (const file of Array.from(files)) {
      uploading = true;
      let src: any;
      try {
        src = await apiUpload('/api/sources/upload', file);
        attached = [...attached, {
          id: src.id, title: src.title, kind: src.kind, status: src.status,
          score: src.credibility?.score, origin: src.origin
        }];
      } catch (e: any) {
        uploadError = e?.message ?? 'Upload failed.';
        uploading = false;
        continue;
      }
      uploading = false;

      const status = await pollSource(src.id);
      if (mode === 'replicate') {
        if (status === 'embedded') {
          finalize();  // extraction runs immediately — the review step is the preview
        } else {
          messages = [...messages, { role: 'assistant', content: `I couldn't ingest **${src.title}** (${status}). Drop another copy or retry from the Sources page.` }];
        }
        continue;
      }
      const note = status === 'embedded'
        ? `Ingested **${src.title}**. How would you like me to use it — which parts matter, what to emphasize or skip?`
        : status === 'timeout'
          ? `**${src.title}** is still ingesting — it'll become usable once it finishes.`
          : `I couldn't fully ingest **${src.title}** (${status}). Retry it from the Sources page if you want it included.`;
      messages = [...messages, { role: 'assistant', content: note }];
    }
  }

  function onPick(e: Event) {
    const input = e.target as HTMLInputElement;
    if (input.files?.length) ingestFiles(input.files);
    input.value = '';
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    dragging = false;
    if (e.dataTransfer?.files?.length) ingestFiles(e.dataTransfer.files);
  }

  // ── Web research: search → score → ingest vetted, fold into attached ────
  async function acceptProposal() {
    const q = proposalQuery.trim();
    proposal = null;
    if (q) await doResearch(q);
  }

  function skipProposal() {
    proposal = null;  // dismiss; the learner continues the conversation normally
  }

  async function doResearch(override?: string) {
    const q = (override ?? researchQuery).trim();
    if (!q) return;
    researchError = '';
    researching = true;
    rejected = [];
    try {
      const res = await researchTopic(q);
      threshold = res.threshold ?? 0.5;
      rejected = res.rejected ?? [];
      const newOnes: Attached[] = (res.accepted ?? [])
        .filter((c: ResearchCandidate) => c.source_id != null)
        .map((c: ResearchCandidate) => ({
          id: c.source_id as number, title: c.title, kind: 'web_search',
          status: c.status, score: c.score, origin: 'web'
        }));
      // De-dupe against anything already attached.
      const have = new Set(attached.map((s) => s.id));
      attached = [...attached, ...newOnes.filter((s) => !have.has(s.id))];
      const embedded = newOnes.filter((s) => s.status === 'embedded').length;
      messages = [...messages, {
        role: 'assistant',
        content: `Researched **${q}** — vetted and ingested ${embedded} credible source(s) (${rejected.length} dropped below the ${threshold.toFixed(2)} credibility bar). They'll ground the curriculum when we finalize.`
      }];
      researchQuery = '';
    } catch (e: any) {
      researchError = e?.message ?? 'Research failed. Is the backend up?';
    } finally {
      researching = false;
    }
  }

  function removeAttached(id: number) {
    attached = attached.filter((s) => s.id !== id);
  }

  // ── Finalize: ground in attached sources if we have any, else converse-finalize ──
  function saveSynthJob(jobId: string) {
    localStorage.setItem(SYNTH_KEY, JSON.stringify({
      jobId, subject, sessionId, messages, attached, mode
    }));
  }

  function clearSynthJob() {
    localStorage.removeItem(SYNTH_KEY);
    synthProgress = null;
  }

  async function resumePoll(jobId: string) {
    busy = true;
    synthError = '';
    synthRetryable = false;
    synthProgress = null;
    structure = null;
    const lastIdx = messages.length - 1;
    if (lastIdx < 0 || messages[lastIdx].role !== 'assistant' || !messages[lastIdx].content.startsWith('⟳'))
      messages = [...messages, { role: 'assistant', content: '⟳ Resuming synthesis…' }];

    try {
      const res = await pollJob(jobId, (_status, progress) => {
        if (progress) {
          synthProgress = progress;
          const elapsed = progress.elapsed_s ? ` (${formatElapsed(progress.elapsed_s)})` : '';
          messages[messages.length - 1].content = `⟳ ${progress.message}${elapsed}`;
        }
      });
      clearSynthJob();
      if (res.session_id) sessionId = res.session_id;
      structure = res.structure ?? null;
      messages[messages.length - 1] = { role: 'assistant', content: res.reply };
      if (!structure) {
        synthError = 'The model replied but produced no curriculum structure. Add guidance and try again.';
        synthRetryable = true;
      } else {
        done = true;
      }
    } catch (e: any) {
      synthError = e?.message ?? 'Synthesis failed. Is Ollama running?';
      synthRetryable = true;
    } finally {
      busy = false;
    }
  }

  async function finalize() {
    const ids = usable.map((s) => s.id);
    if (ids.length === 0) {
      busy = true;
      // The finalize directive goes to the model but is NOT shown as a fake user
      // message. The learner sees a build-status note we replace with the outcome.
      const convo = chatMessages();
      const buildIdx = messages.length;
      messages = [...messages, { role: 'assistant', content: '🔨 Building your curriculum from our conversation…' }];
      try {
        const res = await apiPost('/api/curricula/design/turn', {
          messages: [...convo, { role: 'user', content: 'I have answered all your questions. Do not ask anything else. Output the complete curriculum as <CURRICULUM> JSON now.' }],
          subject, session_id: sessionId, source_ids: [], finalize: true
        });
        if (res.session_id) sessionId = res.session_id;
        if (res.structure) {
          structure = res.structure;
          done = true;
          messages[buildIdx] = { role: 'assistant', content: '✅ Your curriculum is ready — review it on the right and save when you like.' };
        } else {
          messages[buildIdx] = { role: 'assistant', content: 'I couldn\'t assemble a curriculum from our conversation yet. Add a little more detail, then hit Build again.' };
        }
      } catch (e: any) {
        const detail = e?.message ?? 'Unknown error';
        messages[buildIdx] = { role: 'assistant', content: `Build error: ${detail}` };
      } finally {
        busy = false;
      }
      return;
    }
    synthError = '';
    synthRetryable = false;
    synthProgress = null;
    busy = true;
    structure = null;
    try {
      const jobRes = await apiPost('/api/curricula/design/from-sources/async', {
        source_ids: ids, subject, messages: chatMessages(), session_id: sessionId,
        replicate: mode === 'replicate'
      });
      messages = [...messages, { role: 'assistant', content: mode === 'replicate'
        ? '⟳ Extracting the document\'s structure…'
        : '⟳ Starting synthesis — this may take several minutes…' }];
      saveSynthJob(jobRes.job_id);

      const res = await pollJob(jobRes.job_id, (_status, progress) => {
        if (progress) {
          synthProgress = progress;
          const elapsed = progress.elapsed_s ? ` (${formatElapsed(progress.elapsed_s)})` : '';
          messages[messages.length - 1].content = `⟳ ${progress.message}${elapsed}`;
        }
      });

      clearSynthJob();
      if (res.session_id) sessionId = res.session_id;
      structure = res.structure ?? null;
      messages[messages.length - 1] = { role: 'assistant', content: res.reply };
      if (!structure) {
        synthError = 'The model replied but produced no curriculum structure. Add guidance and try again.';
        synthRetryable = true;
      } else {
        done = true;
      }
    } catch (e: any) {
      synthError = e?.message ?? 'Synthesis failed. Is Ollama running?';
      synthRetryable = true;
    } finally {
      busy = false;
    }
  }

  function retryFinalize() {
    clearSynthJob();
    synthError = '';
    synthRetryable = false;
    finalize();
  }

  function continueDesigning() {
    done = false;
    if (mode === 'replicate' && structure) {
      // Replicate chats never carried the structure JSON — seed it so the
      // architect can apply fix-ups against the real skeleton.
      messages = [...messages, { role: 'user', content: `The current structure is:\n\n${JSON.stringify(structure, null, 2)}` }];
    }
    send('Let\'s refine this curriculum. Here\'s what I want to change:');
  }

  function formatElapsed(seconds: number): string {
    if (seconds < 60) return `${seconds}s`;
    const m = Math.floor(seconds / 60);
    const s = seconds % 60;
    return s > 0 ? `${m}m ${s}s` : `${m}m`;
  }

  onMount(() => {
    loadPastSessions();
    const editParam = $page.url.searchParams.get('edit');
    if (editParam) {
      editId = Number(editParam);
      loadCurriculumForEdit(editId);
      return;
    }
    const raw = localStorage.getItem(SYNTH_KEY);
    if (!raw) return;
    try {
      const saved = JSON.parse(raw);
      if (!saved.jobId) { clearSynthJob(); return; }
      subject = saved.subject ?? '';
      sessionId = saved.sessionId ?? null;
      messages = saved.messages ?? [];
      attached = saved.attached ?? [];
      mode = saved.mode ?? 'design';
      started = true;
      resumePoll(saved.jobId);
    } catch { clearSynthJob(); }
  });

  async function save() {
    if (!structure) return;
    saving = true;
    try {
      if (editId) {
        await apiPut(`/api/curricula/${editId}`, { structure });
        await goto('/learn?curriculum=' + editId);
      } else {
        const created = await apiPost('/api/curricula', {
          title: structure.title ?? subject, subject: structure.subject ?? subject,
          description: '', session_id: sessionId
        });
        await apiPut(`/api/curricula/${created.id}`, { structure });
        await goto(`/learn?curriculum=${created.id}`);
      }
    } finally {
      saving = false;
    }
  }
</script>

<h1>Curriculum Designer</h1>

{#if !started}
  <div class="card start">
    <label for="subj">What do you want to learn?</label>
    <input id="subj" class="input" bind:value={subject}
      placeholder="e.g. GIAC GSEC exam prep, linear algebra, Rust async"
      onkeydown={(e) => e.key === 'Enter' && begin()} />
    <p class="muted small">Describe it, or just start exploring if you're still figuring
      it out. Attach your own materials, let PATH research the web, and we'll keep
      refining together until the curriculum is right — all in one conversation.</p>
    <button class="btn btn-primary" onclick={begin} disabled={!subject.trim()}>
      Start designing →
    </button>

    <div
      class="drop replicate-drop" class:drag={repDragging}
      role="button" tabindex="0"
      ondragover={(e) => { e.preventDefault(); repDragging = true; }}
      ondragleave={() => (repDragging = false)}
      ondrop={onReplicateDrop}
      onclick={() => replicateInput?.click()}
      onkeydown={(e) => (e.key === 'Enter' || e.key === ' ') && replicateInput?.click()}
    >
      <input type="file" hidden bind:this={replicateInput} onchange={onReplicatePick}
        accept=".pdf,.docx,.pptx,.xlsx,.txt,.md" />
      <strong>📋 Replicate a syllabus</strong>
      <span class="muted small">Drop a course outline (PDF, DOCX, MD…) to mirror its structure exactly — lessons filled in by research.</span>
    </div>
  </div>

  {#if !loadingPast && pastSessions.length > 0}
    <details class="card past-sessions" open>
      <summary>Continue a previous design ({pastSessions.length})</summary>
      <div class="past-list">
        {#each pastSessions as s}
          <div class="past-row">
            <button class="past-resume" onclick={() => resumeSession(s.id)}>
              <span class="past-title">{s.title}</span>
              <span class="muted small">{s.message_count} messages · {new Date(s.updated_at).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })}</span>
            </button>
            <button class="x" title="Delete session" onclick={() => deleteSession(s.id)}>×</button>
          </div>
        {/each}
      </div>
    </details>
  {/if}
{:else}
  <div class="layout">
    <div class="left">
      <div class="card chat-card">
        <ChatPanel bind:messages {busy} rows={4} disabled={done} onsend={send} placeholder={done ? 'Curriculum built — save or start fresh' : 'Describe, refine, or tell me how to use a source…'} />

        {#if proposal}
          <div class="proposal">
            <strong>🔎 The architect suggests researching the web</strong>
            {#if proposal.reason}<p class="muted small">{proposal.reason}</p>{/if}
            <div class="prop-row">
              <input class="input" bind:value={proposalQuery}
                onkeydown={(e) => e.key === 'Enter' && acceptProposal()} />
              <button class="btn btn-primary" onclick={acceptProposal} disabled={researching || !proposalQuery.trim()}>
                {researching ? 'Researching…' : 'Research this'}
              </button>
              <button class="btn" onclick={skipProposal} disabled={researching}>Skip</button>
            </div>
          </div>
        {/if}

        {#if !done}
          {#if readiness}
            <div class="readiness" title="Guidance — the more of these are clear, the sharper the build. You can build any time.">
              <span class="muted small ready-count" class:on={readiness.ready}>Design readiness {readiness.met}/{readiness.total}</span>
              {#each readinessItems as it}
                <span class="chip" class:on={readiness[it.key]}>{readiness[it.key] ? '✓' : '○'} {it.label}</span>
              {/each}
              {#if !readiness.ready}
                <span class="muted small hint">Keep refining for a sharper build, or build now with what we have.</span>
              {/if}
            </div>
          {/if}

          {#if mode !== 'replicate'}
            <div class="actions">
              <button class="btn btn-primary" onclick={finalize} disabled={busy}>
                {busy ? 'Working…' : usable.length ? `Build from ${usable.length} source(s) →` : 'Build curriculum →'}
              </button>
            </div>
          {/if}
        {/if}
        {#if synthProgress}
          <div class="synth-progress">
            <div class="progress-bar"><div class="progress-fill" class:pulsing={synthProgress.pct < 90} style="width: {synthProgress.pct}%"></div></div>
            <div class="progress-meta">
              <span class="muted small">{synthProgress.message}</span>
              {#if synthProgress.elapsed_s}
                <span class="muted small elapsed">{formatElapsed(synthProgress.elapsed_s)} elapsed</span>
              {/if}
            </div>
          </div>
        {/if}
        {#if synthError}
          <div class="synth-error">
            <p class="error small">{synthError}</p>
            {#if synthRetryable}
              <button class="btn btn-primary" onclick={retryFinalize} disabled={busy}>Retry synthesis</button>
            {/if}
          </div>
        {/if}
      </div>

      {#if !done}
        <!-- Always-present materials + research dock -->
        <div class="card dock">
          <!-- Replicate is single-document by contract: no extra uploads/research,
               or a retry would send >1 source and 400. -->
          {#if mode !== 'replicate'}
          <div class="dock-grid">
            <div
              class="drop" class:drag={dragging}
              role="button" tabindex="0"
              ondragover={(e) => { e.preventDefault(); dragging = true; }}
              ondragleave={() => (dragging = false)}
              ondrop={onDrop}
              onclick={() => fileInput?.click()}
              onkeydown={(e) => (e.key === 'Enter' || e.key === ' ') && fileInput?.click()}
            >
              <input type="file" multiple hidden bind:this={fileInput} onchange={onPick}
                accept=".pdf,.docx,.pptx,.xlsx,.txt,.md" />
              <strong>📎 Attach materials</strong>
              <span class="muted small">{uploading ? 'Ingesting…' : 'Drop files or click — PDF, DOCX, PPTX, XLSX, TXT, MD'}</span>
            </div>

            <div class="research">
              <div class="url-row">
                <input class="input" bind:value={researchQuery}
                  placeholder="Research the web for credible sources…"
                  onkeydown={(e) => e.key === 'Enter' && doResearch()} />
                <button class="btn" onclick={() => doResearch()} disabled={researching || !researchQuery.trim()}>
                  {researching ? 'Researching…' : 'Research'}
                </button>
              </div>
            </div>
          </div>
          {/if}

          {#if uploadError}<p class="error small">{uploadError}</p>{/if}
          {#if researchError}<p class="error small">{researchError}</p>{/if}

          {#if attached.length}
            <div class="src-list">
              {#each attached as s}
                <div class="src-row">
                  <span class="pill kind">{s.origin === 'web' ? 'WEB' : s.kind.toUpperCase()}</span>
                  <span class="src-title">{s.title}</span>
                  {#if s.score != null}<span class="pill score" class:ok={s.score >= threshold}>{s.score.toFixed(2)}</span>{/if}
                  <span class="pill" class:ok={s.status === 'embedded'}>{s.status ?? 'pending'}</span>
                  <button class="x" title="Remove" onclick={() => removeAttached(s.id)}>×</button>
                </div>
              {/each}
            </div>
          {/if}

          {#if rejected.length}
            <details class="rejected-block">
              <summary class="muted small">{rejected.length} source(s) dropped below the credibility bar</summary>
              {#each rejected as c}
                <div class="rej-row">
                  <span class="pill score bad">{c.score.toFixed(2)}</span>
                  <a class="src-title" href={c.url} target="_blank" rel="noopener">{c.title}</a>
                  <span class="muted small">{c.fetch_error ?? c.rationale}</span>
                </div>
              {/each}
            </details>
          {/if}
        </div>
      {/if}
    </div>

    <aside class="card preview">
      <h2>Preview</h2>
      {#if !structure}
        <p class="muted">As we converge, the structured curriculum appears here. Attach
          materials or research as you go, then click <em>Finalize</em>.</p>
      {:else}
        <h3>{structure.title}</h3>
        <p class="muted">{structure.subject}</p>
        {#each structure.modules ?? [] as mod, i}
          <div class="mod">
            <strong>{i + 1}. {mod.title}</strong>
            {#if mod.summary}<p class="muted small">{mod.summary}</p>{/if}
            <ul>
              {#each mod.lessons ?? [] as lesson}
                <li>{lesson.title}
                  {#if lesson.objectives?.length}<span class="pill">{lesson.objectives.length} obj</span>{/if}
                  {#if lesson.sources?.length}
                    <div class="lesson-src">
                      {#each lesson.sources as src}
                        <a class="pill src-badge" class:scored={src.credibility != null}
                          href={src.url ?? undefined} target={src.url ? '_blank' : undefined} rel="noopener"
                          title={src.url ?? src.title}>
                          {src.title.length > 28 ? src.title.slice(0, 27) + '…' : src.title}{#if src.credibility != null} · {src.credibility.toFixed(2)}{/if}
                        </a>
                      {/each}
                    </div>
                  {/if}
                </li>
              {/each}
            </ul>
          </div>
        {/each}
        <button class="btn btn-primary full" onclick={save} disabled={saving}>
          {saving ? 'Saving…' : editId ? 'Save changes →' : 'Save & start learning →'}
        </button>
        {#if done}
          <button class="btn full" onclick={continueDesigning}>
            Continue designing
          </button>
          <button class="btn full" onclick={() => { started = false; messages = []; sessionId = null; done = false; structure = null; readiness = null; editId = null; history.replaceState(null, '', '/designer'); }}>
            Start a new design
          </button>
        {/if}
      {/if}
    </aside>
  </div>
{/if}

<style>
  .start { max-width: 560px; display: flex; flex-direction: column; gap: 0.7rem; margin-top: 1rem; }
  .start .btn { align-self: flex-start; }
  .layout { display: grid; grid-template-columns: 1fr 1fr; gap: 1.2rem; margin-top: 1rem; }
  .left { display: flex; flex-direction: column; gap: 1rem; min-width: 0; }
  .actions { margin-top: 0.6rem; display: flex; align-items: center; gap: 0.7rem; flex-wrap: wrap; }
  .readiness { display: flex; align-items: center; gap: 0.4rem; flex-wrap: wrap; margin-top: 0.7rem; }
  .ready-count { font-weight: 600; }
  .ready-count.on { color: var(--success); }
  .chip { font-size: 0.74rem; padding: 0.1rem 0.45rem; border: 1px solid var(--border);
    border-radius: 999px; color: var(--text-dim); white-space: nowrap; }
  .chip.on { border-color: var(--success); color: var(--success); }
  .proposal { margin-top: 0.7rem; padding: 0.7rem 0.8rem; border: 1px solid var(--border);
    border-left: 3px solid var(--accent, var(--text-dim)); border-radius: 8px; background: var(--bg-alt); }
  .prop-row { display: flex; gap: 0.5rem; align-items: center; margin-top: 0.5rem; flex-wrap: wrap; }
  .prop-row .input { flex: 1; min-width: 12rem; }
  .preview { max-height: 80vh; overflow-y: auto; min-width: 0; overflow-wrap: break-word; }
  .chat-card { min-width: 0; overflow: hidden; }
  .mod { margin-bottom: 0.9rem; }
  .mod ul { margin: 0.3rem 0 0; padding-left: 1.1rem; }
  .mod li { margin-bottom: 0.35rem; }
  .lesson-src { display: flex; flex-wrap: wrap; gap: 0.3rem; margin: 0.2rem 0 0.1rem; }
  .src-badge { font-size: 0.72rem; text-decoration: none; color: var(--text-dim);
    border: 1px solid var(--border); background: var(--bg-alt); max-width: 100%; }
  .src-badge.scored { border-color: var(--success); color: var(--success); }
  a.src-badge:hover { text-decoration: underline; }
  .small { font-size: 0.82rem; margin: 0.2rem 0; }
  .full { width: 100%; margin-top: 1rem; }

  .dock-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0.7rem; }
  .drop { display: flex; flex-direction: column; gap: 0.25rem; justify-content: center;
    border: 1px dashed var(--border); border-radius: 8px; padding: 0.8rem; cursor: pointer; text-align: center; }
  .drop:hover, .drop.drag { border-color: var(--accent, var(--text-dim)); background: var(--bg-alt); }
  .replicate-drop { margin-top: 1rem; }
  .research { display: flex; align-items: center; }
  .url-row { display: flex; gap: 0.5rem; width: 100%; }
  .url-row .input { flex: 1; }

  .src-list { display: flex; flex-direction: column; gap: 0.35rem; margin-top: 0.7rem; }
  .src-row { display: flex; align-items: center; gap: 0.5rem; }
  .src-title { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .kind { background: var(--bg-alt); }
  .x { background: none; border: none; color: var(--text-dim); cursor: pointer; font-size: 1.1rem; line-height: 1; padding: 0 0.2rem; }
  .x:hover { color: var(--danger); }
  .pill.score { font-variant-numeric: tabular-nums; }
  .pill.score.ok { border-color: var(--success); color: var(--success); }
  .pill.score.bad { border-color: var(--danger); color: var(--danger); }
  .pill.ok { border-color: var(--success); color: var(--success); }

  .rejected-block { margin-top: 0.7rem; }
  .rej-row { display: flex; align-items: center; gap: 0.5rem; margin: 0.3rem 0; }

  .synth-progress { margin-top: 0.5rem; display: flex; flex-direction: column; gap: 0.3rem; }
  .progress-bar { height: 6px; border-radius: 3px; background: var(--border); overflow: hidden; }
  .progress-fill { height: 100%; border-radius: 3px; background: var(--accent, var(--success)); transition: width 0.4s ease; }
  .progress-fill.pulsing { animation: pulse 2s ease-in-out infinite; }
  @keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.5; } }
  .progress-meta { display: flex; justify-content: space-between; align-items: center; }
  .elapsed { font-variant-numeric: tabular-nums; }
  .synth-error { margin-top: 0.5rem; display: flex; align-items: center; gap: 0.7rem; flex-wrap: wrap; }
  .synth-error .error { flex: 1; min-width: 0; }

  .past-sessions { max-width: 560px; margin-top: 1rem; }
  .past-sessions summary { cursor: pointer; font-weight: 600; font-size: 0.9rem; color: var(--text-dim); }
  .past-list { display: flex; flex-direction: column; gap: 0.35rem; margin-top: 0.6rem; }
  .past-row { display: flex; align-items: center; gap: 0.4rem; }
  .past-resume { flex: 1; display: flex; flex-direction: column; gap: 0.15rem; text-align: left;
    background: var(--bg-alt); border: 1px solid var(--border); border-radius: 6px;
    padding: 0.5rem 0.7rem; cursor: pointer; color: var(--text); }
  .past-resume:hover { border-color: var(--accent, var(--text-dim)); }
  .past-title { font-weight: 500; }

  .hint { flex-basis: 100%; margin-top: 0.1rem; }

  @media (max-width: 820px) { .layout { grid-template-columns: 1fr; } .dock-grid { grid-template-columns: 1fr; } }
</style>
