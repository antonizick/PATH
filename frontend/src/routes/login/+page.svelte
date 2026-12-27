<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { login, apiPost, apiGet } from '$lib/api';
  import { loadUser } from '$lib/stores';

  const inviteToken = $page.url.searchParams.get('token') ?? '';
  let registrationOpen = $state(true);  // optimistic until /api/health answers

  let mode = $state<'login' | 'register'>(inviteToken ? 'register' : 'login');
  let email = $state('');
  let password = $state('');
  let displayName = $state('');
  let error = $state('');
  let busy = $state(false);

  onMount(async () => {
    try {
      const health = await apiGet('/api/health');
      registrationOpen = !!health.registration_open;
    } catch {
      // Backend unreachable — leave the tab visible; register will fail with a clear error anyway.
    }
  });

  async function submit(e: Event) {
    e.preventDefault();
    error = '';
    busy = true;
    try {
      if (mode === 'register') {
        await apiPost('/api/auth/register', {
          email, password, display_name: displayName,
          invite_token: inviteToken || undefined
        });
      }
      const result = await login(email, password);

      // If MFA is required, redirect to MFA verification page
      if (result.mfa_required) {
        await goto(`/mfa-verify?token=${encodeURIComponent(result.temporary_token)}`);
        return;
      }

      // MFA is mandated but not yet set up on this account — guided QR setup
      if (result.mfa_setup_required) {
        await goto(`/mfa-setup?token=${encodeURIComponent(result.temporary_token)}`);
        return;
      }

      // Otherwise, proceed to dashboard
      const u = await loadUser();
      // Brand-new learners (empty profile) go straight to onboarding.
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
      <p class="muted tagline"><span class="init">P</span>ersonalized <span class="init">A</span>daptive <span class="init">T</span>raining <span class="init">H</span>ub</p>
    </div>

    {#if registrationOpen || inviteToken}
      <div class="tabs">
        <button class="tab" class:on={mode === 'login'} onclick={() => (mode = 'login')}>Sign in</button>
        <button class="tab" class:on={mode === 'register'} onclick={() => (mode = 'register')}>Create account</button>
      </div>
    {/if}

    <form onsubmit={submit}>
      {#if mode === 'register'}
        {#if inviteToken}
          <p class="muted">You're creating an account from an invite link.</p>
        {/if}
        <label for="dn">Display name</label>
        <input id="dn" class="input" bind:value={displayName} placeholder="What should the Professor call you?" />
      {/if}
      <label for="em">Email</label>
      <input id="em" class="input" type="email" bind:value={email} required autocomplete="username" />
      <label for="pw">Password</label>
      <input id="pw" class="input" type="password" bind:value={password} required autocomplete="current-password" />

      {#if error}<p class="error">{error}</p>{/if}

      <button class="btn btn-primary full" type="submit" disabled={busy}>
        {busy ? 'Please wait…' : mode === 'login' ? 'Sign in' : 'Create account'}
      </button>
    </form>
  </div>
</div>

<style>
  .wrap { display: grid; place-items: center; min-height: 70vh; }
  .login { width: 360px; max-width: 90vw; }
  .head { text-align: center; margin-bottom: 1.2rem; }
  .head h1 { margin: 0.5rem 0 0.2rem; }
  .tagline .init { font-weight: 700; font-size: 1.1em; }
  .logo {
    display: inline-block; width: 48px; height: 48px; object-fit: cover;
    border: 1px solid var(--accent-dim); border-radius: 12px;
    box-shadow: 0 0 20px var(--accent-glow);
  }
  .tabs { display: flex; gap: 0.3rem; margin-bottom: 1rem; }
  .tab {
    flex: 1; background: var(--bg); border: 1px solid var(--border); color: var(--text-dim);
    padding: 0.5rem; border-radius: 8px; cursor: pointer; font: inherit;
  }
  .tab.on { color: var(--accent); border-color: var(--accent-dim); }
  .full { width: 100%; margin-top: 1rem; }
  label { margin-top: 0.7rem; }
</style>
