<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { apiPost } from '$lib/api';
  import { loadUser } from '$lib/stores';
  import ChatPanel from '$lib/ChatPanel.svelte';

  let messages = $state<{ role: string; content: string }[]>([]);
  let busy = $state(false);
  let done = $state(false);
  let profile = $state<Record<string, unknown> | null>(null);

  async function turn() {
    busy = true;
    try {
      const res = await apiPost('/api/onboarding/turn', { messages });
      messages = [...messages, { role: 'assistant', content: res.reply }];
      if (res.done) {
        done = true;
        profile = res.profile;
        await loadUser();
      }
    } catch (e) {
      messages = [...messages, { role: 'assistant', content: 'Hmm, I hit an error. Is the Professor model loaded? Try again.' }];
    } finally {
      busy = false;
    }
  }

  function send(text: string) {
    messages = [...messages, { role: 'user', content: text }];
    turn();
  }

  onMount(turn); // fetch the scripted greeting
</script>

<div class="header">
  <h1>Let's tailor PATH to you</h1>
  <p class="muted">A short conversation builds your Learning Profile. The Professor and every test will adapt to it.</p>
</div>

<div class="card">
  <ChatPanel bind:messages {busy} onsend={send} disabled={done} placeholder="Tell me about how you like to learn…" />
</div>

{#if done}
  <div class="card finished">
    <div>
      <strong>Your Learning Profile is saved.</strong>
      <p class="muted">The Professor and every test will now adapt to how you learn. Next step: build your first curriculum.</p>
    </div>
    <button class="btn btn-primary" onclick={() => goto('/designer')}>Design a Curriculum →</button>
  </div>
  {#if profile}
    <details class="card">
      <summary class="muted">View captured profile</summary>
      <pre>{JSON.stringify(profile, null, 2)}</pre>
    </details>
  {/if}
{/if}

<style>
  .header { margin-bottom: 1.2rem; }
  .finished { display: flex; justify-content: space-between; align-items: center; margin-top: 1rem; }
  pre { white-space: pre-wrap; font-family: var(--mono); font-size: 0.82rem; color: var(--text-dim); }
</style>
