<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { verifyMFALogin } from '$lib/api';
  import { loadUser } from '$lib/stores';

  const temporaryToken = $page.url.searchParams.get('token') ?? '';

  let code = $state('');
  let error = $state(temporaryToken ? '' : 'Missing or expired login session — please sign in again.');
  let busy = $state(false);

  async function submit(e: Event) {
    e.preventDefault();
    if (!temporaryToken) return;
    error = '';
    busy = true;
    try {
      await verifyMFALogin(temporaryToken, code);
      const u = await loadUser();
      const hasProfile = u && Object.keys(u.learning_profile ?? {}).length > 0;
      await goto(hasProfile ? '/' : '/onboarding');
    } catch (err) {
      error = err instanceof Error ? err.message : 'Something went wrong';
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
      <p class="muted">Enter your authenticator code</p>
    </div>

    <form onsubmit={submit}>
      <label for="code">6-digit code</label>
      <input
        id="code"
        class="input"
        inputmode="numeric"
        pattern="[0-9]*"
        maxlength="6"
        autocomplete="one-time-code"
        bind:value={code}
        required
        disabled={!temporaryToken}
      />

      {#if error}<p class="error">{error}</p>{/if}

      <button class="btn btn-primary full" type="submit" disabled={busy || !temporaryToken}>
        {busy ? 'Verifying…' : 'Verify'}
      </button>
      <a class="back" href="/login">Back to sign in</a>
    </form>
  </div>
</div>

<style>
  .wrap { display: grid; place-items: center; min-height: 70vh; }
  .login { width: 360px; max-width: 90vw; }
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
