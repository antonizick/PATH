<script lang="ts">
  import { clicks } from '$lib/dom';
  /** Reusable message list + composer. Parent owns the messages array and the
      send handler so it can drive turn-based or streaming backends. */
  import { renderMarkdown } from '$lib/markdown';
  interface Msg { role: string; content: string; }
  let {
    messages = $bindable<Msg[]>([]),
    onsend,
    busy = false,
    placeholder = 'Type a message…',
    disabled = false,
    rows = 2
  }: {
    messages: Msg[];
    onsend: (text: string) => void;
    busy?: boolean;
    placeholder?: string;
    disabled?: boolean;
    rows?: number;
  } = $props();

  let draft = $state('');
  let listEl = $state<HTMLDivElement | null>(null);
  function onListClick(e: MouseEvent) {
    const btn = (e.target as Element).closest('[data-copy]') as HTMLElement | null;
    if (!btn) return;
    const text = decodeURIComponent(btn.getAttribute('data-copy') ?? '');
    navigator.clipboard.writeText(text).then(() => {
      const orig = btn.textContent;
      btn.textContent = 'Copied!';
      btn.style.opacity = '1';
      btn.style.color = 'var(--accent)';
      setTimeout(() => {
        btn.textContent = orig;
        btn.style.opacity = '';
        btn.style.color = '';
      }, 1500);
    });
  }

  function send() {
    const text = draft.trim();
    if (!text || busy || disabled) return;
    draft = '';
    onsend(text);
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  }

  // Autoscroll when messages change.
  $effect(() => {
    void messages.length;
    if (listEl) listEl.scrollTop = listEl.scrollHeight;
  });
</script>

<div class="panel">
  <div class="chat list" bind:this={listEl} use:clicks={onListClick} role="log" aria-live="polite" aria-relevant="additions text" aria-label="Conversation">
    {#each messages as m}
      {#if m.role !== 'system'}
        <div class="msg {m.role}">
          {#if m.role === 'assistant'}
            {#if m.content && !busy}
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
          {:else}
            {m.content}
          {/if}
        </div>
      {/if}
    {/each}
    {#if busy}<div class="msg assistant typing">…</div>{/if}
  </div>

  <div class="composer">
    <textarea
      class="input"
      {rows}
      bind:value={draft}
      onkeydown={onKey}
      {placeholder}
      disabled={disabled || busy}
    ></textarea>
    <button class="btn btn-primary" onclick={send} disabled={disabled || busy || !draft.trim()}>Send</button>
  </div>
</div>

<style>
  .panel { display: flex; flex-direction: column; height: 62vh; }
  .list { flex: 1; overflow-y: auto; padding: 0.5rem 0.2rem 1rem; }
  .composer { display: flex; gap: 0.6rem; align-items: flex-end; }
  .composer textarea { resize: vertical; min-height: 2.4rem; max-height: 50vh; }
  .composer .btn { white-space: nowrap; }
  .typing { letter-spacing: 3px; color: var(--text-dim); }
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
</style>
