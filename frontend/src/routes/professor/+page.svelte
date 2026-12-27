<script lang="ts">
  import { clicks } from '$lib/dom';
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { apiGet, streamChat } from '$lib/api';
  import { renderMarkdown } from '$lib/markdown';
  import { curriculumGroups } from '$lib/curricula';

  let curricula = $state<any[]>([]);
  const curriculumOpts = $derived(curriculumGroups(curricula));
  let curriculumId = $state<number | null>(null);
  let personality = $state('direct');
  let messages = $state<Message[]>([]);
  let draft = $state('');
  let streaming = $state(false);
  let listEl = $state<HTMLDivElement | null>(null);
  let sessionId = $state<number | null>(null);
  let professorModel = $state<string | null>(null);

  type Message = { role: string; content: string; personality?: string };

  const personalities = ['direct', 'encouraging', 'rigorous', 'socratic', 'playful'];

  onMount(async () => {
    [curricula] = await Promise.all([
      apiGet('/api/curricula'),
      apiGet('/api/admin/model-router').then((cfg: any) => { professorModel = cfg.model_professor ?? null; }).catch(() => {}),
    ]);
    const q = $page.url.searchParams.get('curriculum');
    if (q) curriculumId = Number(q);
    greet();
  });

  function greet() {
    const c = curricula.find((x) => x.id === curriculumId);
    sessionId = null;
    messages = [
      {
        role: 'assistant',
        personality,
        content: c
          ? `I'm your Professor for "${c.title}". Where shall we start — or what's confusing you right now?`
          : `I'm your Professor. Pick a curriculum above for focused tutoring, or just ask me anything.`
      }
    ];
  }

  function autoscroll() {
    if (listEl) listEl.scrollTop = listEl.scrollHeight;
  }

  async function send() {
    const text = draft.trim();
    if (!text || streaming) return;
    draft = '';
    messages = [...messages, { role: 'user', content: text }, { role: 'assistant', content: '', personality }];
    const idx = messages.length - 1;
    streaming = true;
    autoscroll();

    // Send everything except the empty placeholder we just added.
    const history = messages.slice(0, -1).map((m) => ({ role: m.role, content: m.content }));
    try {
      const result = await streamChat(
        '/api/professor/chat',
        { curriculum_id: curriculumId, session_id: sessionId, messages: history, personality },
        (delta) => {
          messages[idx].content += delta;
          autoscroll();
        }
      );
      if (result.session_id != null) sessionId = result.session_id;
    } catch (e) {
      messages[idx].content += `\n\n⚠️ ${e instanceof Error ? e.message : 'stream error'}`;
    } finally {
      streaming = false;
    }
  }

  function onListClick(e: MouseEvent) {
    const btn = (e.target as Element).closest('[data-copy]') as HTMLElement | null;
    if (!btn) return;
    const text = decodeURIComponent(btn.getAttribute('data-copy') ?? '');
    navigator.clipboard.writeText(text).then(() => {
      const orig = btn.textContent;
      btn.textContent = 'Copied!';
      btn.style.opacity = '1';
      btn.style.color = 'var(--accent)';
      setTimeout(() => { btn.textContent = orig; btn.style.opacity = ''; btn.style.color = ''; }, 1500);
    });
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  }
</script>

<div class="bar">
  <h1>Professor</h1>
  <div class="controls">
    <select class="input sel" aria-label="Curriculum" bind:value={curriculumId} onchange={greet}>
      <option value={null}>General tutoring</option>
      <optgroup label="Recent">
        {#each curriculumOpts.recent as c}<option value={c.id}>{c.title}</option>{/each}
      </optgroup>
      <optgroup label="All curriculums (A–Z)">
        {#each curriculumOpts.all as c}<option value={c.id}>{c.title}</option>{/each}
      </optgroup>
    </select>
    <select class="input sel" aria-label="Tutor personality" bind:value={personality}>
      {#each personalities as p}<option value={p}>{p}</option>{/each}
    </select>
  </div>
</div>

<div class="card">
  <div class="chat list" bind:this={listEl} use:clicks={onListClick} role="log" aria-live="polite" aria-relevant="additions text" aria-label="Conversation">
    {#each messages as m}
      <div class="msg {m.role}">
        {#if m.role === 'assistant'}
          {#if m.content && !(streaming && m === messages[messages.length - 1])}
            <button class="copy-msg" aria-label="Copy response"
              onclick={(e) => {
                const btn = e.currentTarget as HTMLButtonElement;
                navigator.clipboard.writeText(m.content).then(() => {
                  btn.textContent = '✓';
                  setTimeout(() => { btn.textContent = '⎘'; }, 1500);
                });
              }}>⎘</button>
          {/if}
          <span class="md-body">{@html renderMarkdown(m.content)}</span>
          {#if streaming && m === messages[messages.length - 1]}<span class="caret">▌</span>{/if}
          {#if m.personality && !(streaming && m === messages[messages.length - 1])}
            <span class="persona-tag">({m.personality})</span>
          {/if}
        {:else}
          {m.content}
        {/if}
      </div>
    {/each}
  </div>
  <div class="composer">
    <textarea class="input" rows="2" bind:value={draft} onkeydown={onKey}
      placeholder="Ask, answer, or think out loud…" disabled={streaming}></textarea>
    <button class="btn btn-primary" onclick={send} disabled={streaming || !draft.trim()}>Send</button>
  </div>
</div>
{#if professorModel}
<p class="muted hint">Professor runs on <code>{professorModel}</code>. First reply may take a moment while the model loads into VRAM.</p>
{/if}

<style>
  .bar { display: flex; justify-content: space-between; align-items: center; gap: 1rem; flex-wrap: wrap; }
  .controls { display: flex; gap: 0.6rem; }
  .sel { width: auto; min-width: 160px; }
  .list { height: 58vh; overflow-y: auto; padding: 0.4rem 0.2rem 1rem; }
  .composer { display: flex; gap: 0.6rem; align-items: flex-end; }
  .composer textarea { resize: none; }
  .caret { animation: blink 1s steps(1) infinite; color: var(--accent); }
  @keyframes blink { 50% { opacity: 0; } }
  .hint { margin-top: 0.7rem; font-size: 0.82rem; }
  .persona-tag { display: block; text-align: right; font-size: 0.75rem; color: var(--text-dim); margin-top: 0.3rem; font-style: italic; }
  .msg { position: relative; }
  .copy-msg {
    position: absolute; top: 0.4rem; right: 0.4rem;
    background: var(--bg-alt); color: var(--text-dim);
    border: 1px solid var(--border); border-radius: 4px;
    padding: 0.1rem 0.4rem; font-size: 0.8rem; cursor: pointer;
    opacity: 0; transition: opacity 0.15s; line-height: 1.5;
  }
  .msg:hover .copy-msg { opacity: 1; }
  .copy-msg:hover { color: var(--text-bright); }
  code { font-family: var(--mono); color: var(--accent); }
  .md-body :global(p) { margin: 0.3em 0; }
  .md-body :global(p:first-child) { margin-top: 0; }
  .md-body :global(p:last-child) { margin-bottom: 0; }
  .md-body :global(.code-block) { position: relative; margin: 0.4em 0; }
  .md-body :global(.code-block pre) { margin: 0; }
  .md-body :global(.copy-btn) {
    position: absolute; top: 0.35rem; right: 0.35rem;
    padding: 0.15rem 0.5rem; font-size: 0.7rem;
    background: var(--bg-alt); color: var(--text-dim);
    border: 1px solid var(--border); border-radius: 4px;
    cursor: pointer; opacity: 0; transition: opacity 0.15s;
    line-height: 1.4;
  }
  .md-body :global(.code-block:hover .copy-btn) { opacity: 1; }
  .md-body :global(.copy-btn:hover) { color: var(--text-bright); }
  .md-body :global(pre) { background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 0.6rem; overflow-x: auto; margin: 0.4em 0; }
  .md-body :global(pre code) { color: var(--text); }
  .md-body :global(code) { font-family: var(--mono); font-size: 0.9em; color: var(--accent); }
  .md-body :global(ol), .md-body :global(ul) { margin: 0.3em 0; padding-left: 1.4em; }
  .md-body :global(blockquote) { border-left: 3px solid var(--accent-dim); margin: 0.4em 0; padding-left: 0.8em; color: var(--text-dim); }
</style>
