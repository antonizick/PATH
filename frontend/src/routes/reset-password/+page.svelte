<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { confirmPasswordReset } from '$lib/api';

  const token = $page.url.searchParams.get('token') ?? '';

  let newPassword = $state('');
  let confirm = $state('');
  let error = $state(token ? '' : 'Missing or invalid reset link.');
  let done = $state(false);
  let busy = $state(false);

  async function submit(e: Event) {
    e.preventDefault();
    if (!token) return;
    error = '';
    if (newPassword !== confirm) {
      error = 'Passwords do not match';
      return;
    }
    busy = true;
    try {
      await confirmPasswordReset(token, newPassword);
      done = true;
    } catch (err) {
      error = err instanceof Error ? err.message : 'Reset link is invalid or expired';
    } finally {
      busy = false;
    }
  }
</script>

<div class="wrap">
  <div class="card login">
    <div class="head">
      <img class="logo" src="/path-logo.jpg" alt="PATH logo" />
      <h1>PATH</h1>
      <p class="muted">Reset your password</p>
    </div>

    {#if done}
      <p class="muted">Password updated. You can sign in now.</p>
      <a class="back" href="/login">Back to sign in</a>
    {:else if !token}
      <p class="error">{error}</p>
      <a class="back" href="/login">Back to sign in</a>
    {:else}
      <form onsubmit={submit}>
        <label for="new">New password</label>
        <input id="new" class="input" type="password" bind:value={newPassword} required minlength="6" autocomplete="new-password" />

        <label for="confirm">Confirm password</label>
        <input id="confirm" class="input" type="password" bind:value={confirm} required minlength="6" autocomplete="new-password" />

        {#if error}<p class="error">{error}</p>{/if}

        <button class="btn btn-primary full" type="submit" disabled={busy}>
          {busy ? 'Resetting…' : 'Reset password'}
        </button>
        <a class="back" href="/login">Back to sign in</a>
      </form>
    {/if}
  </div>
</div>

<style>
  .wrap { display: grid; place-items: center; min-height: 70vh; }
  .login { width: 380px; max-width: 90vw; }
  .head { text-align: center; margin-bottom: 1.2rem; }
  .head h1 { margin: 0.5rem 0 0.2rem; }
  .logo {
    display: inline-block; width: 48px; height: 48px; object-fit: cover;
    border: 1px solid var(--accent-dim); border-radius: 12px;
    box-shadow: 0 0 20px var(--accent-glow);
  }
  .full { width: 100%; margin-top: 1rem; }
  label { margin-top: 0.7rem; }
  .back { display: block; text-align: center; margin-top: 1rem; font-size: 0.85rem; }
</style>
