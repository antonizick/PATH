<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { mfaSetupInit, mfaSetupConfirm } from '$lib/api';
  import { loadUser } from '$lib/stores';

  const temporaryToken = $page.url.searchParams.get('token') ?? '';

  let secret = $state('');
  let qr = $state('');
  let code = $state('');
  let error = $state(temporaryToken ? '' : 'Missing or expired login session — please sign in again.');
  let loading = $state(!!temporaryToken);
  let busy = $state(false);

  onMount(async () => {
    if (!temporaryToken) return;
    try {
      const result = await mfaSetupInit(temporaryToken);
      secret = result.secret;
      qr = result.qr_code;
    } catch (err) {
      error = err instanceof Error ? err.message : 'Failed to start MFA setup';
    } finally {
      loading = false;
    }
  });

  async function submit(e: Event) {
    e.preventDefault();
    if (!temporaryToken) return;
    error = '';
    busy = true;
    try {
      await mfaSetupConfirm(temporaryToken, code);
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
      <p class="muted">Two-factor authentication is required for this account</p>
    </div>

    {#if loading}
      <p class="muted">Loading…</p>
    {:else if !temporaryToken || (error && !qr)}
      <p class="error">{error}</p>
      <a class="back" href="/login">Back to sign in</a>
    {:else}
      <p class="muted">Scan with Google Authenticator, Authy, or any TOTP-compatible app,
        then enter the 6-digit code to finish signing in.</p>
      <img src={qr} alt="QR Code" class="qr" />
      <p class="muted small">Or enter manually: <code>{secret}</code></p>
      <p class="muted small">There are no backup codes. If you lose this authenticator, your
        PATH administrator resets it for you.</p>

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
        />

        {#if error}<p class="error">{error}</p>{/if}

        <button class="btn btn-primary full" type="submit" disabled={busy}>
          {busy ? 'Verifying…' : 'Verify & continue'}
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
  .qr { width: 200px; height: 200px; border: 1px solid var(--border); border-radius: 4px; margin: 1rem auto; display: block; }
  .small { font-size: 0.85rem; }
  code { background: var(--bg); padding: 0.2rem 0.4rem; border-radius: 4px; font-family: monospace; font-size: 0.9rem; }
  .full { width: 100%; margin-top: 1rem; }
  label { margin-top: 0.7rem; }
  .back { display: block; text-align: center; margin-top: 1rem; font-size: 0.85rem; }
</style>
