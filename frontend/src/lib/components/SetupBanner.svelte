<script lang="ts">
  // First-run banner for admins (Phase 11): says what PATH still needs before it can
  // think (an AI lane unset, or its model missing), then suggests inviting someone.
  // Data: GET /api/admin/setup-status (the same lane check as verify check 18).
  import { onMount } from 'svelte';
  import { apiGet } from '$lib/api';

  type Status = {
    ai_ready: boolean;
    problems: string[];
    suggested_tier: string | null;
    users: number;
    invites: number;
  };

  const AI_KEY = 'path_setup_ai_hidden'; // this browser session only: AI problems come back
  const INVITE_KEY = 'path_setup_invite_hidden'; // for good: a hint, not a problem

  let status = $state<Status | null>(null);
  let hidden = $state(false);
  let checking = $state(false);

  async function load(fresh = false) {
    checking = true;
    try {
      status = await apiGet(`/api/admin/setup-status${fresh ? '?fresh=1' : ''}`);
    } catch {
      status = null; // the banner is a convenience; never block the page on it
    } finally {
      checking = false;
    }
  }

  onMount(() => {
    load();
  });

  let showAi = $derived(!!status && !status.ai_ready && !hidden && !sessionStorage.getItem(AI_KEY));
  let showInvite = $derived(
    !!status && status.ai_ready && status.users <= 1 && status.invites === 0 && !hidden &&
      !localStorage.getItem(INVITE_KEY)
  );

  function close() {
    if (showAi) sessionStorage.setItem(AI_KEY, '1');
    else localStorage.setItem(INVITE_KEY, '1');
    hidden = true;
  }
</script>

{#if showAi && status}
  <div class="setup warn" role="status">
    <div class="msg">
      <b>PATH cannot think yet.</b>
      {status.problems[0]}{status.problems.length > 1 ? ` (and ${status.problems.length - 1} more)` : ''}.
      <a href="/admin?tab=models">Set up AI in Admin → Model Router</a>{#if status.suggested_tier}{' '}(suggested
        for this machine: {status.suggested_tier}){/if}.
      Lessons, decks and tests you already have still work.
    </div>
    <button class="btn small" onclick={() => load(true)} disabled={checking}>
      {checking ? 'Checking…' : 'Check again'}
    </button>
    <button class="dismiss" onclick={close} aria-label="Hide until next visit">✕</button>
  </div>
{:else if showInvite}
  <div class="setup" role="status">
    <div class="msg">
      <b>PATH is ready.</b> Want someone else to learn here too?
      <a href="/admin?tab=invites">Create an invite link in Admin → Invites</a>.
    </div>
    <button class="dismiss" onclick={close} aria-label="Don't show this again">✕</button>
  </div>
{/if}

<style>
  .setup {
    display: flex;
    align-items: center;
    gap: 1rem;
    padding: 0.55rem 1.2rem;
    background: var(--bg-raised);
    border-bottom: 1px solid var(--border);
    color: var(--text-bright);
    font-size: 0.88rem;
  }
  .setup.warn {
    background: var(--accent-glow);
    border-bottom-color: var(--accent-dim);
  }
  .msg { flex: 1; min-width: 0; }
  .msg a { color: var(--accent); }
  .small { font-size: 0.78rem; padding: 0.2rem 0.6rem; flex-shrink: 0; }
  .dismiss {
    background: none;
    border: none;
    color: var(--text-dim);
    cursor: pointer;
    font-size: 1rem;
    line-height: 1;
    flex-shrink: 0;
    padding: 0.2rem;
  }
  .dismiss:hover { color: var(--text-bright); }
</style>
