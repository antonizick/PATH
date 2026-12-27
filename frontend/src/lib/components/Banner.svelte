<script lang="ts">
  import { onMount } from 'svelte';
  import DOMPurify from 'dompurify';
  import { getBanner, dismissBanner } from '$lib/api';

  let banner = $state<{ html_content: string; version: number } | null>(null);
  let dismissed = $state(false);
  let dontShowAgain = $state(false);

  onMount(async () => {
    try {
      banner = await getBanner();
    } catch {
      banner = null;
    }
  });

  async function close() {
    dismissed = true;
    if (dontShowAgain) {
      try {
        await dismissBanner();
      } catch {
        // Non-fatal — worst case the banner shows again next load.
      }
    }
  }
</script>

{#if banner && !dismissed}
  <div class="banner">
    <div class="content">{@html DOMPurify.sanitize(banner.html_content)}</div>
    <label class="check">
      <input type="checkbox" bind:checked={dontShowAgain} />
      Don't show again
    </label>
    <button class="dismiss" onclick={close} aria-label="Dismiss">✕</button>
  </div>
{/if}

<style>
  .banner {
    display: flex;
    align-items: center;
    gap: 1rem;
    padding: 0.55rem 1.2rem;
    background: var(--accent-glow);
    border-bottom: 1px solid var(--accent-dim);
    color: var(--text-bright);
    font-size: 0.88rem;
  }
  .content { flex: 1; min-width: 0; }
  .content :global(p) { margin: 0; }
  .check {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    font-size: 0.78rem;
    color: var(--text-dim);
    white-space: nowrap;
    flex-shrink: 0;
  }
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
