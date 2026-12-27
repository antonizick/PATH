<script lang="ts">
  import { dialog } from '$lib/dom';
  import { onMount } from 'svelte';
  import DOMPurify from 'dompurify';
  import { getNewUserPopup, suppressNewUserPopup } from '$lib/api';

  let popup = $state<{ html_content: string } | null>(null);
  let dismissed = $state(false);
  let showNextTime = $state(true);

  onMount(async () => {
    try {
      popup = await getNewUserPopup();
    } catch {
      popup = null;
    }
  });

  async function acknowledge() {
    dismissed = true;
    if (!showNextTime) {
      try {
        await suppressNewUserPopup();
      } catch {
        // Non-fatal — worst case the popup shows again next login.
      }
    }
  }
</script>

{#if popup && !dismissed}
  <div
    class="overlay"
    role="presentation"
    onclick={(e) => { if (e.target === e.currentTarget) acknowledge(); }}
  >
    <div
      class="modal"
      role="dialog"
      aria-modal="true"
      aria-label="Welcome"
      tabindex="-1"
      use:dialog={acknowledge}
    >
      <div class="brand-header">
        <img class="brand-logo" src="/path-logo.jpg" alt="PATH logo" />
        <div class="brand-name">PATH</div>
        <div class="brand-acronym">Personalized Adaptive Training Hub</div>
      </div>
      <div class="body">{@html DOMPurify.sanitize(popup.html_content)}</div>
      <div class="actions">
        <label class="check">
          <input type="checkbox" bind:checked={showNextTime} />
          Show next time on my dashboard
        </label>
        <button class="btn btn-primary" onclick={acknowledge}>OK</button>
      </div>
    </div>
  </div>
{/if}

<style>
  .overlay {
    position: fixed;
    inset: 0;
    background: var(--overlay);
    display: flex;
    align-items: center;
    justify-content: center;
    z-index: 200;
    padding: 1rem;
  }
  .modal {
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: var(--radius, 10px);
    padding: 1.4rem;
    width: 100%;
    max-width: 30rem;
    max-height: 85vh;
    overflow-y: auto;
  }
  .brand-header {
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
    gap: 0.4rem;
    margin-bottom: 1.2rem;
  }
  .brand-logo {
    width: 72px;
    height: 72px;
    object-fit: cover;
    border: 1px solid var(--accent-dim);
    border-radius: 10px;
    box-shadow: 0 0 14px var(--accent-glow);
  }
  .brand-name {
    font-family: var(--serif);
    font-size: 1.3rem;
    color: var(--text-bright);
    letter-spacing: 1px;
  }
  .brand-acronym {
    font-size: 0.8rem;
    color: var(--text-dim);
  }
  .body :global(p) { margin: 0 0 0.6rem; }
  .body :global(p:last-child) { margin-bottom: 0; }
  .actions {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 1rem;
    margin-top: 1.2rem;
  }
  .check {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    font-size: 0.85rem;
    color: var(--text-dim);
  }
</style>
