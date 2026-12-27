<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { apiPost, apiGet, verifyMFALogin } from '$lib/api';
  import { loadUser, user } from '$lib/stores';
  import ThemeToggle from '$lib/components/ThemeToggle.svelte';

  let tab = $state<'password' | 'mfa' | 'learning' | 'appearance'>('password');
  let loading = $state(false);

  // Learning mode
  let learningError = $state('');

  // Password change
  let currentPassword = $state('');
  let newPassword = $state('');
  let confirmPassword = $state('');
  let passwordError = $state('');
  let passwordSuccess = $state('');

  // MFA
  let mfaSecret = $state('');
  let mfaQr = $state('');
  let mfaCode = $state('');
  let mfaError = $state('');
  let mfaSuccess = $state('');
  let showMFASetup = $state(false);

  onMount(async () => {
    // Ensure user is loaded
    if (!$user) {
      await loadUser();
    }
  });

  async function changePassword() {
    passwordError = '';
    passwordSuccess = '';

    if (!currentPassword || !newPassword) {
      passwordError = 'All fields required';
      return;
    }
    if (newPassword !== confirmPassword) {
      passwordError = 'Passwords do not match';
      return;
    }
    if (newPassword.length < 6) {
      passwordError = 'Password must be at least 6 characters';
      return;
    }

    loading = true;
    try {
      await apiPost('/api/auth/change-password', {
        current_password: currentPassword,
        new_password: newPassword
      });
      passwordSuccess = 'Password changed successfully';
      currentPassword = '';
      newPassword = '';
      confirmPassword = '';
    } catch (err) {
      passwordError = err instanceof Error ? err.message : 'Failed to change password';
    } finally {
      loading = false;
    }
  }

  async function setupMFA() {
    mfaError = '';
    mfaSuccess = '';
    loading = true;
    try {
      const result = await apiPost('/api/users/me/mfa/setup', {});
      mfaSecret = result.secret;
      mfaQr = result.qr_code;
      showMFASetup = true;
    } catch (err) {
      mfaError = err instanceof Error ? err.message : 'Failed to setup MFA';
    } finally {
      loading = false;
    }
  }

  async function verifyMFA() {
    mfaError = '';
    if (!mfaCode || mfaCode.length !== 6) {
      mfaError = 'Enter 6-digit code from authenticator app';
      return;
    }

    loading = true;
    try {
      await apiPost('/api/users/me/mfa/verify', { code: mfaCode });
      mfaSuccess = 'MFA enabled successfully!';
      showMFASetup = false;
      mfaCode = '';
      mfaSecret = '';
      mfaQr = '';
      await loadUser();
    } catch (err) {
      mfaError = err instanceof Error ? err.message : 'Invalid code';
    } finally {
      loading = false;
    }
  }

  async function disableMFA() {
    if (!confirm('Disable MFA? You will need to scan a new QR code to re-enable it.')) return;
    loading = true;
    try {
      await apiPost('/api/users/me/mfa/disable', {});
      mfaSuccess = 'MFA disabled';
      await loadUser();
    } catch (err) {
      mfaError = err instanceof Error ? err.message : 'Failed to disable MFA';
    } finally {
      loading = false;
    }
  }

  async function restartOnboarding() {
    learningError = '';
    if (!confirm('Restart onboarding? This clears your current learning profile.')) return;
    loading = true;
    try {
      await apiPost('/api/users/me/onboarding/reset', {});
      await loadUser();
      await goto('/onboarding');
    } catch (err) {
      learningError = err instanceof Error ? err.message : 'Failed to restart onboarding';
    } finally {
      loading = false;
    }
  }
</script>

<h1>Account Settings</h1>

{#if !$user}
  <p class="muted">Loading…</p>
{:else}
  <div class="tabs">
    <button class="tab" class:on={tab === 'password'} aria-pressed={tab === 'password'} onclick={() => tab = 'password'}>Password</button>
    <button class="tab" class:on={tab === 'mfa'} aria-pressed={tab === 'mfa'} onclick={() => tab = 'mfa'}>Two-Factor Auth</button>
    <button class="tab" class:on={tab === 'learning'} aria-pressed={tab === 'learning'} onclick={() => tab = 'learning'}>Learning Mode</button>
    <button class="tab" class:on={tab === 'appearance'} aria-pressed={tab === 'appearance'} onclick={() => tab = 'appearance'}>Appearance</button>
  </div>

  <!-- PASSWORD TAB -->
  {#if tab === 'password'}
    <div class="card form">
      <h2>Change Password</h2>
      <label for="current">Current password</label>
      <input id="current" class="input" type="password" bind:value={currentPassword} autocomplete="current-password" />
      <label for="new">New password</label>
      <input id="new" class="input" type="password" bind:value={newPassword} autocomplete="new-password" />
      <label for="confirm">Confirm new password</label>
      <input id="confirm" class="input" type="password" bind:value={confirmPassword} autocomplete="new-password" />
      {#if passwordError}<p class="error">{passwordError}</p>{/if}
      {#if passwordSuccess}<p class="ok">{passwordSuccess}</p>{/if}
      <button class="btn btn-primary" onclick={changePassword} disabled={loading}>
        {loading ? 'Updating…' : 'Change Password'}
      </button>
    </div>

  <!-- MFA TAB -->
  {:else if tab === 'mfa'}
    <div class="card">
      <h2>Two-Factor Authentication</h2>
      <p class="muted">Google Authenticator, Authy, Microsoft Authenticator, or any TOTP-compatible app</p>

      {#if $user.mfa_enabled}
        <div class="status">
          <p class="ok">✓ MFA is enabled on your account</p>
          {#if mfaSuccess}<p class="ok">{mfaSuccess}</p>{/if}
          <button class="btn btn-danger" onclick={disableMFA} disabled={loading}>
            {loading ? 'Disabling…' : 'Disable MFA'}
          </button>
        </div>
      {:else}
        {#if showMFASetup && mfaQr}
          <div class="setup">
            <h3>Scan with authenticator app</h3>
            <img src={mfaQr} alt="QR Code" class="qr" />
            <p class="muted">Or enter manually: <code>{mfaSecret}</code></p>
            <p class="muted">There are no backup codes. If you lose this authenticator, your
              PATH administrator resets it for you.</p>
            <label for="code">6-digit code from app</label>
            <input id="code" class="input" type="text" bind:value={mfaCode} placeholder="000000" maxlength="6" />
            {#if mfaError}<p class="error">{mfaError}</p>{/if}
            <button class="btn btn-primary" onclick={verifyMFA} disabled={loading}>
              {loading ? 'Verifying…' : 'Verify & Enable'}
            </button>
            <button class="btn btn-secondary" onclick={() => showMFASetup = false}>Cancel</button>
          </div>
        {:else}
          <p class="muted">Add an extra layer of security to your account</p>
          {#if mfaSuccess}<p class="ok">{mfaSuccess}</p>{/if}
          <button class="btn btn-primary" onclick={setupMFA} disabled={loading}>
            {loading ? 'Loading…' : 'Setup MFA'}
          </button>
        {/if}
      {/if}
    </div>

  <!-- LEARNING MODE TAB -->
  {:else if tab === 'appearance'}
    <div class="card form">
      <h2>Appearance</h2>
      <ThemeToggle />
    </div>

  {:else if tab === 'learning'}
    <div class="card">
      <h2>Learning Profile</h2>
      <p class="muted">The profile your onboarding conversation built, used to tailor curriculum and tutoring.</p>
      <pre class="profile-json">{JSON.stringify($user.learning_profile, null, 2)}</pre>

      <h3>Restart Onboarding</h3>
      <p class="muted">Re-run the onboarding conversation to replace your current learning profile.</p>
      {#if learningError}<p class="error">{learningError}</p>{/if}
      <button class="btn btn-danger" onclick={restartOnboarding} disabled={loading}>
        {loading ? 'Restarting…' : 'Restart Onboarding'}
      </button>
    </div>
  {/if}
{/if}

<style>
  .tabs { display: flex; gap: 0.3rem; margin-bottom: 1rem; }
  .tab {
    flex: 0; background: var(--bg); border: 1px solid var(--border); color: var(--text-dim);
    padding: 0.5rem 0.8rem; border-radius: 8px; cursor: pointer; font: inherit;
  }
  .tab.on { color: var(--accent); border-color: var(--accent-dim); }

  .form { max-width: 500px; display: flex; flex-direction: column; gap: 0.4rem; }
  .form label { margin-top: 0.7rem; }
  .form .btn { align-self: flex-start; margin-top: 0.7rem; }

  .status { padding: 1rem; background: var(--bg-alt); border-radius: 8px; }
  .status p { margin: 0.5rem 0; }

  .setup { padding: 1rem; background: var(--bg-alt); border-radius: 8px; }
  .setup h3 { margin: 0 0 0.5rem; }
  .qr { width: 200px; height: 200px; border: 1px solid var(--border); border-radius: 4px; margin: 1rem 0; }
  .setup code { background: var(--bg); padding: 0.2rem 0.4rem; border-radius: 4px; font-family: monospace; font-size: 0.9rem; }
  .setup label { margin-top: 0.7rem; }
  .setup .btn { margin-top: 0.7rem; margin-right: 0.5rem; }

  .profile-json {
    background: var(--bg-alt); border: 1px solid var(--border); border-radius: 8px;
    padding: 1rem; overflow-x: auto; font-size: 0.85rem; max-width: 700px;
  }

  .ok { color: var(--success); }
  .error { color: var(--error); }

  @media (max-width: 600px) {
    .form { max-width: 100%; }
    .qr { width: 150px; height: 150px; }
  }
</style>
