<script lang="ts">
  import { dialog } from '$lib/dom';
  import { onMount } from 'svelte';
  import DOMPurify from 'dompurify';
  import { apiGet, apiPut, apiPost, apiDelete, getActivityLogs, getCurriculumLogs, restartBackend, resetUserPassword, changeUserEmail, removeUserMFA, purgeUser, getAdminNewUserPopup, updateAdminNewUserPopup, getAdminBanner, updateAdminBanner, getAdminSecuritySettings, updateAdminSecuritySettings } from '$lib/api';
  import { user, logout } from '$lib/stores';
  import ModelPicker from '$lib/components/ModelPicker.svelte';
  import SpeechSettings from '$lib/components/SpeechSettings.svelte';

  let tab = $state<'users' | 'invites' | 'models' | 'budget-defaults' | 'new-user-popup' | 'banner' | 'settings' | 'backups' | 'activity-logs' | 'curriculum-logs'>('users');

  // Users management
  let users = $state<any[]>([]);
  let usersLoading = $state(false);
  let showCreateUser = $state(false);
  // Non-persistent: resets to "active only" on every page load/reload, never saved.
  let showInactiveUsers = $state(false);
  let visibleUsers = $derived(
    (() => {
      const active = users.filter(u => u.is_active).sort((a, b) => a.email.localeCompare(b.email));
      if (!showInactiveUsers) return active;
      const inactive = users.filter(u => !u.is_active).sort((a, b) => a.email.localeCompare(b.email));
      return [...active, ...inactive];
    })()
  );
  let newUser = $state({ email: '', display_name: '', role: 'user', temporary_password: '' });
  let userError = $state('');
  let quotaSaved = $state<number | null>(null);

  // AI Budget popup — which user it's editing (null = closed).
  let budgetModalUser = $state<any | null>(null);
  let budgetModalDraft = $state<Record<string, number | null>>({});
  let budgetModalError = $state('');
  let budgetModalSaving = $state(false);

  // AI budget categories: [used counter, override field, short label].
  const budgetCategories = [
    { used: 'ai_curriculum_builds_used', limit: 'ai_curriculum_builds_limit', default: 'ai_curriculum_builds_limit_default', label: 'Curriculum builds' },
    { used: 'ai_slideshow_builds_used', limit: 'ai_slideshow_builds_limit', default: 'ai_slideshow_builds_limit_default', label: 'Slideshow builds' },
    { used: 'ai_video_builds_used', limit: 'ai_video_builds_limit', default: 'ai_video_builds_limit_default', label: 'Video builds' },
    { used: 'ai_test_generations_used', limit: 'ai_test_generations_limit', default: 'ai_test_generations_limit_default', label: 'Test generations' },
    { used: 'ai_professor_turns_used', limit: 'ai_professor_turns_limit', default: 'ai_professor_turns_limit_default', label: 'Professor turns' },
  ] as const;

  // Budget Defaults tab (system-wide fallback for any user with no override)
  let budgetDefaults = $state<any | null>(null);
  let budgetDefaultsDraft = $state<Record<string, number>>({});
  let budgetDefaultsSaving = $state(false);
  let budgetDefaultsMsg = $state('');

  // Invites (registration is closed by default; this is how new users get in)
  let invites = $state<any[]>([]);
  let invitesLoading = $state(false);
  let inviteError = $state('');
  let creatingInvite = $state(false);
  let lastInviteLink = $state('');

  // Model router
  let cfg = $state<any | null>(null);
  let saving = $state(false);
  let savedMsg = $state('');
  let availableModels = $state<string[]>([]);
  let bedrockAccessKeyInput = $state('');
  let bedrockSecretKeyInput = $state('');
  let testingBedrock = $state(false);
  let bedrockTestMsg = $state('');
  // OpenAI-compatible provider (OpenRouter, OpenAI, any compatible server).
  let compatKeyInput = $state('');
  // Per-lane "Save & test" results (POST /model-router/test).
  let laneTest = $state<Record<string, any>>({});
  let laneTesting = $state<Record<string, boolean>>({});
  // Local model tiers (install/model-tiers.tsv) and this machine's VRAM.
  let tiers = $state<any | null>(null);

  // The cfg field holding a lane's model, per provider.
  function modelField(lane: string, provider: string): string {
    if (provider === 'bedrock') return `bedrock_model_${lane}`;
    if (provider === 'openai_compat') return `openai_compat_model_${lane}`;
    if (provider === 'fastembed') return 'fastembed_model';
    return `model_${lane}`;
  }

  async function testLane(lane: string) {
    laneTesting[lane] = true;
    laneTest[lane] = null;
    try {
      await saveModels();  // the test runs on the saved configuration
      laneTest[lane] = await apiPost('/api/admin/model-router/test', { lane });
    } catch (e: any) {
      laneTest[lane] = { ok: false, error: e?.message ?? 'Test failed' };
    } finally {
      laneTesting[lane] = false;
    }
  }

  async function loadTiers() {
    try { tiers = await apiGet('/api/admin/model-router/tiers'); } catch { tiers = null; }
  }

  function useTier(t: any) {
    cfg.provider_professor = 'ollama'; cfg.provider_fast = 'ollama'; cfg.provider_embed = 'ollama';
    cfg.model_professor = t.professor; cfg.model_fast = t.fast; cfg.model_embed = t.embed;
    availableModels = ensureInList(availableModels, t.professor, t.fast, t.embed);
    savedMsg = 'Tier models filled in — Save to apply. Missing models must be pulled with `ollama pull`.';
  }

  // Speech lane: voices selectable per engine (docs/history/LESSON_MEDIA_PLAN Phase 7).
  let speechVoices = $state<Record<string, any>>({});
  let elevenlabsKeyInput = $state('');
  async function loadSpeechVoices() {
    try {
      speechVoices = await apiGet('/api/admin/model-router/speech-voices');
    } catch {
      speechVoices = {};
    }
  }

  // Activity logs
  let logs = $state<any[]>([]);
  let logsLoading = $state(false);
  let activityUserFilter = $state<number | undefined>(undefined);
  let restartLoading = $state(false);
  let restartMsg = $state('');

  // Curriculum logs
  let curriculumLogs = $state<any[]>([]);
  let curriculumLogsLoading = $state(false);
  let curriculumUserFilter = $state<number | undefined>(undefined);
  let curriculumSubjectFilter = $state<string | undefined>(undefined);
  let availableUsers = $state<any[]>([]);

  function ensureInList(models: string[], ...values: (string | undefined | null)[]) {
    const set = new Set(models);
    for (const v of values) {
      if (v && !set.has(v)) models.push(v);
    }
    return models;
  }

  onMount(async () => {
    loadEmbedPicks();
    // Deep link from the first-run banner: /admin?tab=models (or ?tab=invites).
    const wanted = new URLSearchParams(location.search).get('tab');
    if (wanted === 'models') tab = 'models';
    if (wanted === 'invites') { tab = 'invites'; loadInvites(); }
    try {
      await loadUsers();
      // Keep a reference for the curriculum logs filter
      const response = await apiGet('/api/admin/users?limit=100');
      availableUsers = response;
    } catch (err) {
      console.error('Failed to load users:', err);
    }
    loadBudgetDefaults();
    loadSpeechVoices();
    try {
      loadModels();
    } catch (err) {
      console.error('Failed to load models:', err);
    }
    // Don't load logs on mount to avoid blocking the page
  });

  async function loadLogs() {
    logsLoading = true;
    try {
      logs = await getActivityLogs(0, 100, 7, undefined, activityUserFilter);
    } catch (err) {
      console.error('Failed to load activity logs:', err);
      logs = [];
    } finally {
      logsLoading = false;
    }
  }

  async function loadCurriculumLogs() {
    curriculumLogsLoading = true;
    try {
      curriculumLogs = await getCurriculumLogs(
        0,
        50,
        30,
        curriculumUserFilter,
        curriculumSubjectFilter
      );
    } catch (err) {
      console.error('Failed to load curriculum logs:', err);
      curriculumLogs = [];
    } finally {
      curriculumLogsLoading = false;
    }
  }

  async function restartServer() {
    restartMsg = '';
    if (!confirm('Restart the backend server? All active connections will be dropped.')) return;
    restartLoading = true;
    try {
      await restartBackend();
      restartMsg = 'Restarting… waiting for backend to come back online.';
      // Poll /api/ping until the backend responds again (up to 30s)
      const deadline = Date.now() + 30_000;
      await new Promise<void>((resolve, reject) => {
        const check = async () => {
          try {
            const res = await fetch('/api/ping');
            if (res.ok) { resolve(); return; }
          } catch {}
          if (Date.now() > deadline) { reject(new Error('Timed out waiting for backend to restart. Reload the page manually.')); return; }
          setTimeout(check, 1000);
        };
        setTimeout(check, 1500); // initial delay — give the process time to die
      });
      restartMsg = 'Back online — reloading…';
      setTimeout(() => window.location.reload(), 500);
    } catch (err) {
      restartMsg = `Error: ${err instanceof Error ? err.message : 'Failed to restart'}`;
      restartLoading = false;
    }
  }

  function getActionColor(action: string): string {
    const colors: Record<string, string> = {
      login: 'success',
      login_failed: 'error',
      logout: 'info',
      create_user: 'success',
      update_user: 'info',
      delete_user: 'error',
      create_curriculum: 'success',
      update_curriculum: 'info',
      delete_curriculum: 'error',
      create_test: 'success',
      update_test: 'info',
      delete_test: 'error',
      restart_backend: 'warning',
    };
    return colors[action] || 'default';
  }

  async function loadUsers() {
    usersLoading = true;
    try {
      users = await apiGet('/api/admin/users?limit=100');
    } finally {
      usersLoading = false;
    }
  }

  async function loadInvites() {
    invitesLoading = true;
    try {
      invites = await apiGet('/api/admin/invites');
    } catch (err) {
      console.error('Failed to load invites:', err);
      invites = [];
    } finally {
      invitesLoading = false;
    }
  }

  async function createInvite() {
    inviteError = '';
    creatingInvite = true;
    try {
      const invite = await apiPost('/api/admin/invites', {});
      lastInviteLink = `${window.location.origin}/login?token=${invite.token}`;
      await loadInvites();
    } catch (err) {
      inviteError = err instanceof Error ? err.message : 'Failed to create invite';
    } finally {
      creatingInvite = false;
    }
  }

  async function copyInviteLink(token: string) {
    const link = `${window.location.origin}/login?token=${token}`;
    try {
      await navigator.clipboard.writeText(link);
    } catch {
      lastInviteLink = link;  // clipboard denied — fall back to showing it for manual copy
    }
  }

  async function loadModels() {
    cfg = await apiGet('/api/admin/model-router');
    if (cfg?.ollama?.installed) {
      availableModels = ensureInList(
        [...cfg.ollama.installed],
        cfg.model_professor, cfg.model_fast, cfg.model_embed, cfg.model_pin
      );
    }
    loadMigration();
    loadTiers();
  }

  async function createUser() {
    userError = '';
    if (!newUser.email) {
      userError = 'Email required';
      return;
    }
    try {
      await apiPost('/api/admin/users', newUser);
      showCreateUser = false;
      newUser = { email: '', display_name: '', role: 'user', temporary_password: '' };
      await loadUsers();
    } catch (err) {
      userError = err instanceof Error ? err.message : 'Failed to create user';
    }
  }

  // Per-user storage cap (deck builds + source uploads both check it).
  // Blank = inherit the system default (Admin -> Budget Defaults); 0 = unlimited.
  async function setQuota(u: any, raw: string) {
    const trimmed = raw.trim();
    const mb = trimmed === '' ? null : Number(trimmed);
    if (mb !== null && (!Number.isInteger(mb) || mb < 0)) {
      alert('Quota must be a whole number of MB (0 = unlimited), or blank to use the system default.');
      await loadUsers();
      return;
    }
    if (mb === (u.storage_quota_mb ?? null)) return;
    try {
      const updated = await apiPut(`/api/admin/users/${u.id}`, { storage_quota_mb: mb });
      u.storage_quota_mb = updated.storage_quota_mb;
      quotaSaved = u.id;
      setTimeout(() => { if (quotaSaved === u.id) quotaSaved = null; }, 1500);
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Failed to update quota');
      await loadUsers();  // snap the input back to the stored value
    }
  }

  // ── AI Budget popup (per-user overrides for the 5 weekly categories) ──────
  function openBudgetModal(u: any) {
    budgetModalUser = u;
    budgetModalError = '';
    budgetModalSaving = false;
    const draft: Record<string, number | null> = {};
    for (const cat of budgetCategories) draft[cat.limit] = u[cat.limit] ?? null;
    budgetModalDraft = draft;
  }

  function closeBudgetModal() {
    budgetModalUser = null;
  }

  async function saveBudgetModal() {
    if (!budgetModalUser) return;
    budgetModalError = '';
    const payload: Record<string, number | null> = {};
    for (const cat of budgetCategories) {
      const v = budgetModalDraft[cat.limit];
      if (v !== null && (!Number.isInteger(v) || v < 0)) {
        budgetModalError = `${cat.label} must be a whole number per week (0 = unlimited), or blank to use the default.`;
        return;
      }
      if (v !== (budgetModalUser[cat.limit] ?? null)) payload[cat.limit] = v;
    }
    if (Object.keys(payload).length === 0) { budgetModalUser = null; return; }
    budgetModalSaving = true;
    try {
      const updated = await apiPut(`/api/admin/users/${budgetModalUser.id}`, payload);
      Object.assign(budgetModalUser, updated);
      budgetModalUser = null;
    } catch (err) {
      budgetModalError = err instanceof Error ? err.message : 'Failed to update budget';
    } finally {
      budgetModalSaving = false;
    }
  }

  // ── Budget Defaults tab (system-wide fallback for users with no override) ─
  async function loadBudgetDefaults() {
    try {
      budgetDefaults = await apiGet('/api/admin/budget-defaults');
      budgetDefaultsDraft = { ...budgetDefaults };
    } catch (err) {
      console.error('Failed to load budget defaults:', err);
    }
  }

  async function saveBudgetDefaults() {
    budgetDefaultsSaving = true;
    budgetDefaultsMsg = '';
    try {
      const updated = await apiPut('/api/admin/budget-defaults', budgetDefaultsDraft);
      budgetDefaults = updated;
      budgetDefaultsDraft = { ...updated };
      budgetDefaultsMsg = 'Saved';
    } catch (err) {
      budgetDefaultsMsg = err instanceof Error ? err.message : 'Failed to save';
    } finally {
      budgetDefaultsSaving = false;
    }
  }

  // ── New user popup tab ──────────────────────────────────────────────────
  let popupHtml = $state('');
  let popupEnabled = $state(false);
  let popupSaving = $state(false);
  let popupMsg = $state('');
  let popupLoading = $state(false);

  async function loadNewUserPopup() {
    popupLoading = true;
    try {
      const data = await getAdminNewUserPopup();
      popupHtml = data.html_content;
      popupEnabled = data.is_enabled;
    } catch (err) {
      console.error('Failed to load new user popup:', err);
    } finally {
      popupLoading = false;
    }
  }

  async function saveNewUserPopup() {
    popupSaving = true;
    popupMsg = '';
    try {
      const updated = await updateAdminNewUserPopup({ html_content: popupHtml, is_enabled: popupEnabled });
      popupHtml = updated.html_content;
      popupEnabled = updated.is_enabled;
      popupMsg = 'Saved';
    } catch (err) {
      popupMsg = err instanceof Error ? err.message : 'Failed to save';
    } finally {
      popupSaving = false;
    }
  }

  // ── Backups tab (Phase 12): read-only; ./manage.sh backup / restore do the work ──
  let backupInfo = $state<{ schedule: string; keep: number; directory: string; backups: { id: number; label: string; location: string; size_bytes: number; created_at: string }[] } | null>(null);
  let backupError = $state('');

  async function loadBackups() {
    backupError = '';
    try {
      backupInfo = await apiGet('/api/admin/backups');
    } catch (err) {
      backupError = err instanceof Error ? err.message : 'Failed to load backups';
    }
  }

  function mb(bytes: number) {
    return bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }

  // ── Site banner tab ──────────────────────────────────────────────────────
  let bannerHtml = $state('');
  let bannerEnabled = $state(false);
  let bannerSaving = $state(false);
  let bannerMsg = $state('');
  let bannerLoading = $state(false);

  async function loadBannerAdmin() {
    bannerLoading = true;
    try {
      const data = await getAdminBanner();
      bannerHtml = data.html_content;
      bannerEnabled = data.is_enabled;
    } catch (err) {
      console.error('Failed to load banner:', err);
    } finally {
      bannerLoading = false;
    }
  }

  async function saveBannerAdmin() {
    bannerSaving = true;
    bannerMsg = '';
    try {
      const updated = await updateAdminBanner({ html_content: bannerHtml, is_enabled: bannerEnabled });
      bannerHtml = updated.html_content;
      bannerEnabled = updated.is_enabled;
      bannerMsg = 'Saved';
    } catch (err) {
      bannerMsg = err instanceof Error ? err.message : 'Failed to save';
    } finally {
      bannerSaving = false;
    }
  }

  // ── Security settings tab (MFA enforcement + admin contact) ────────────────
  let securitySettings = $state<{ mfa_enforce_admin: boolean; mfa_enforce_all: boolean; admin_contact_email: string } | null>(null);
  let securitySaving = $state(false);
  let securityMsg = $state('');
  let securityLoading = $state(false);

  async function loadSecuritySettings() {
    securityLoading = true;
    try {
      securitySettings = await getAdminSecuritySettings();
    } catch (err) {
      console.error('Failed to load security settings:', err);
    } finally {
      securityLoading = false;
    }
  }

  async function saveSecuritySettings() {
    if (!securitySettings) return;
    securitySaving = true;
    securityMsg = '';
    try {
      securitySettings = await updateAdminSecuritySettings(securitySettings);
      securityMsg = 'Saved';
    } catch (err) {
      securityMsg = err instanceof Error ? err.message : 'Failed to save';
    } finally {
      securitySaving = false;
    }
  }

  async function deleteUser(userId: number) {
    if (!confirm('Deactivate this user?')) return;
    try {
      await apiDelete(`/api/admin/users/${userId}`);
      await loadUsers();
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Failed to delete user');
    }
  }

  async function purgeUserPermanently(userId: number, email: string) {
    const confirmed = confirm(
      `Permanently delete ${email}?\n\nThis destroys their account and every curriculum, lesson, slideshow, video, and source file they own. This cannot be undone.`
    );
    if (!confirmed) return;
    try {
      await purgeUser(userId);
      await loadUsers();
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Failed to delete user');
    }
  }

  async function resetPassword(userId: number, email: string) {
    const newPassword = prompt(`Set new password for ${email} (min 6 characters):`);
    if (!newPassword) return;
    if (newPassword.length < 6) {
      alert('Password must be at least 6 characters');
      return;
    }
    try {
      await resetUserPassword(userId, newPassword);
      alert(`Password reset for ${email}`);
      await loadUsers();
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Failed to reset password');
    }
  }

  // ── Change email (Phase 16a, ADR-0040) ─────────────────────────────────────
  let emailModalUser = $state<any>(null);
  let emailDraft = $state('');
  let emailError = $state('');
  let emailSaving = $state(false);
  let emailNote = $state('');

  function openEmailModal(u: any) {
    emailModalUser = u;
    emailDraft = u.email;
    emailError = '';
  }
  function closeEmailModal() {
    emailModalUser = null;
  }
  async function saveEmail() {
    if (!emailModalUser) return;
    emailError = '';
    emailSaving = true;
    try {
      const res = await changeUserEmail(emailModalUser.id, emailDraft);
      if (res.self_changed) {
        alert(`Your email is now ${res.user.email}. Sign in again with the new address.`
          + (res.contact_note ? `\n\n${res.contact_note}` : ''));
        logout();
        return;
      }
      users = users.map((x) => (x.id === res.user.id ? res.user : x));
      emailNote = res.contact_note ?? '';
      closeEmailModal();
    } catch (err) {
      emailError = err instanceof Error ? err.message : 'Failed to change the email';
    } finally {
      emailSaving = false;
    }
  }

  async function removeMFA(userId: number, email: string) {
    if (!confirm(`Remove MFA from ${email}?`)) return;
    try {
      await removeUserMFA(userId);
      alert(`MFA removed from ${email}`);
      await loadUsers();
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Failed to remove MFA');
    }
  }

  function validExtraJson(raw: string): boolean {
    if (!raw.trim()) return true;
    try {
      const v = JSON.parse(raw);
      return typeof v === 'object' && v !== null && !Array.isArray(v);
    } catch {
      return false;
    }
  }

  async function saveModels() {
    for (const [label, field] of [
      ['Professor', 'bedrock_extra_professor'], ['Fast', 'bedrock_extra_fast'], ['Embedding', 'bedrock_extra_embed']
    ] as const) {
      if (!validExtraJson(cfg[field] ?? '')) {
        savedMsg = `${label} advanced fields: invalid JSON object`;
        return;
      }
    }
    saving = true;
    savedMsg = '';
    try {
      const payload: Record<string, unknown> = {
        model_professor: cfg.model_professor,
        model_fast: cfg.model_fast,
        model_embed: cfg.model_embed,
        model_pin: cfg.model_pin ?? '',
        provider_professor: cfg.provider_professor,
        provider_fast: cfg.provider_fast,
        provider_embed: cfg.provider_embed,
        bedrock_model_professor: cfg.bedrock_model_professor,
        bedrock_model_fast: cfg.bedrock_model_fast,
        bedrock_model_embed: cfg.bedrock_model_embed,
        bedrock_region: cfg.bedrock_region,
        bedrock_extra_professor: cfg.bedrock_extra_professor ?? '',
        bedrock_extra_fast: cfg.bedrock_extra_fast ?? '',
        bedrock_extra_embed: cfg.bedrock_extra_embed ?? '',
        bedrock_max_tokens_professor: cfg.bedrock_max_tokens_professor ?? null,
        bedrock_max_tokens_fast: cfg.bedrock_max_tokens_fast ?? null,
        provider_speech: cfg.provider_speech,
        speech_voice_piper: cfg.speech_voice_piper,
        speech_voice_xtts: cfg.speech_voice_xtts ?? '',
        speech_voice_polly: cfg.speech_voice_polly,
        polly_engine: cfg.polly_engine,
        speech_model_openrouter: cfg.speech_model_openrouter ?? '',
        speech_voice_openrouter: cfg.speech_voice_openrouter ?? '',
        speech_model_elevenlabs: cfg.speech_model_elevenlabs ?? '',
        speech_voice_elevenlabs: cfg.speech_voice_elevenlabs ?? '',
        speech_daily_cap_usd: cfg.speech_daily_cap_usd ?? null,
        piper_length_scale: cfg.piper_length_scale ?? null,
        openai_compat_preset: cfg.openai_compat_preset,
        openai_compat_base_url: cfg.openai_compat_base_url ?? '',
        openai_compat_model_professor: cfg.openai_compat_model_professor ?? '',
        openai_compat_model_fast: cfg.openai_compat_model_fast ?? '',
        openai_compat_model_embed: cfg.openai_compat_model_embed ?? '',
        fastembed_model: cfg.fastembed_model ?? ''
      };
      if (compatKeyInput) payload.openai_compat_api_key = compatKeyInput.trim();
      if (elevenlabsKeyInput) payload.elevenlabs_api_key = elevenlabsKeyInput.trim();
      // Write-only: only send a key when the admin typed a new one.
      if (bedrockAccessKeyInput) payload.bedrock_access_key = bedrockAccessKeyInput;
      if (bedrockSecretKeyInput) payload.bedrock_secret_key = bedrockSecretKeyInput;
      const updated = await apiPut('/api/admin/model-router', payload);
      cfg = { ...cfg, ...updated };
      bedrockAccessKeyInput = '';
      bedrockSecretKeyInput = '';
      elevenlabsKeyInput = '';
      compatKeyInput = '';
      savedMsg = 'Saved';
    } catch (e: any) {
      savedMsg = e?.message ?? 'Save failed';
    } finally {
      saving = false;
    }
  }

  async function testBedrockConnection() {
    testingBedrock = true;
    bedrockTestMsg = '';
    try {
      // Autosave typed-but-unsaved keys/region first, so Test probes them (not stale ones).
      if (bedrockAccessKeyInput || bedrockSecretKeyInput) {
        const payload: Record<string, string> = { bedrock_region: cfg.bedrock_region };
        if (bedrockAccessKeyInput) payload.bedrock_access_key = bedrockAccessKeyInput;
        if (bedrockSecretKeyInput) payload.bedrock_secret_key = bedrockSecretKeyInput;
        const updated = await apiPut('/api/admin/model-router', payload);
        cfg = { ...cfg, ...updated };
        bedrockAccessKeyInput = '';
        bedrockSecretKeyInput = '';
      }
      const result = await apiGet('/api/admin/model-router');
      cfg = { ...cfg, ...result };
      bedrockTestMsg = cfg.bedrock?.reachable
        ? 'Reachable'
        : `Unreachable — ${cfg.bedrock?.error ?? 'unknown error'}`;
    } finally {
      testingBedrock = false;
    }
  }

  // ── Embedding migration (lazy per-source; drain is optional) ───────────────
  let migration = $state<any>(null);
  let embedPicks = $state<any[]>([]);
  const embedKindLabel: Record<string, string> = {
    fastembed: 'the built-in CPU embedder (free, no Ollama)',
    ollama: 'Ollama (local)',
    openrouter: 'OpenRouter',
    openai: 'OpenAI',
    bedrock: 'AWS Bedrock'
  };
  async function loadEmbedPicks() {
    try { embedPicks = (await apiGet('/api/admin/model-router/embed-picks')).picks ?? []; } catch { embedPicks = []; }
  }
  let migrationPoll: ReturnType<typeof setInterval> | null = null;

  async function loadMigration() {
    migration = await apiGet('/api/admin/model-router/embed-migration');
    if (migration?.status === 'running' && !migrationPoll) {
      migrationPoll = setInterval(pollMigration, 1500);
    }
  }

  async function pollMigration() {
    migration = await apiGet('/api/admin/model-router/embed-migration');
    if (migration?.status !== 'running' && migrationPoll) {
      clearInterval(migrationPoll);
      migrationPoll = null;
      cfg = { ...cfg, ...(await apiGet('/api/admin/model-router')) };
    }
  }

  async function startDrain(reclaim: boolean) {
    const msg = reclaim
      ? 'Migrate every remaining source, then permanently delete the old embed space?'
      : 'Re-embed every source still in the old space now, including ones no one may ever query again? On Bedrock this is billable per token — lazy migration covers normal use without it.';
    if (!confirm(msg)) return;
    migration = await apiPost('/api/admin/model-router/embed-migration', { reclaim });
    if (migration?.status === 'running' && !migrationPoll) {
      migrationPoll = setInterval(pollMigration, 1500);
    }
  }
</script>

<h1>Admin Panel</h1>

{#if $user?.role !== 'admin'}
  <div class="card"><p class="error">Admin access required.</p></div>
{:else}
  <div class="tabs-bar">
    <div class="tabs">
      <button class="tab" class:on={tab === 'users'} onclick={() => tab = 'users'}>Users</button>
      <button class="tab" class:on={tab === 'invites'} onclick={() => { tab = 'invites'; loadInvites(); }}>Invites</button>
      <button class="tab" class:on={tab === 'models'} onclick={() => tab = 'models'}>Model Router</button>
      <button class="tab" class:on={tab === 'budget-defaults'} onclick={() => { tab = 'budget-defaults'; loadBudgetDefaults(); }}>Budget Defaults</button>
      <button class="tab" class:on={tab === 'new-user-popup'} onclick={() => { tab = 'new-user-popup'; loadNewUserPopup(); }}>New User Popup</button>
      <button class="tab" class:on={tab === 'banner'} onclick={() => { tab = 'banner'; loadBannerAdmin(); }}>Banner</button>
      <button class="tab" class:on={tab === 'settings'} onclick={() => { tab = 'settings'; loadSecuritySettings(); }}>Settings</button>
      <button class="tab" class:on={tab === 'backups'} onclick={() => { tab = 'backups'; loadBackups(); }}>Backups</button>
      <button class="tab" class:on={tab === 'activity-logs'} onclick={() => { tab = 'activity-logs'; loadLogs(); }}>Activity Log</button>
      <button class="tab" class:on={tab === 'curriculum-logs'} onclick={() => { tab = 'curriculum-logs'; loadCurriculumLogs(); }}>Curriculum Logs</button>
    </div>
    <div class="restart-area">
      {#if restartMsg}<span class="restart-msg" class:error={restartMsg.includes('Error')} class:ok={!restartMsg.includes('Error')}>{restartMsg}</span>{/if}
      <button class="btn btn-danger btn-sm" onclick={restartServer} disabled={restartLoading}>
        {restartLoading ? 'Restarting…' : '⟳ Restart Backend'}
      </button>
    </div>
  </div>

  <!-- USERS TAB -->
  {#if tab === 'users'}
    <div class="card">
      <div class="header">
        <h2>User Accounts</h2>
        <div class="header-actions">
          <label class="inline-toggle" title="Temporary — resets to active-only on reload">
            <input type="checkbox" bind:checked={showInactiveUsers} />
            Show inactive
          </label>
          <button class="btn btn-primary btn-sm" onclick={() => showCreateUser = !showCreateUser}>
            {showCreateUser ? 'Cancel' : 'Create User'}
          </button>
        </div>
      </div>
      {#if emailNote}
        <p class="muted small" role="status">{emailNote}
          <button class="btn btn-sm" onclick={() => { tab = 'settings'; loadSecuritySettings(); emailNote = ''; }}>Open Settings</button></p>
      {/if}
      {#if !showInactiveUsers && users.length > visibleUsers.length}
        <p class="muted small">{users.length - visibleUsers.length} inactive account{users.length - visibleUsers.length === 1 ? '' : 's'} hidden.</p>
      {/if}

      {#if showCreateUser}
        <div class="form">
          <label for="email">Email</label>
          <input id="email" class="input" type="email" bind:value={newUser.email} placeholder="user@example.com" />
          <label for="dn">Display name (optional)</label>
          <input id="dn" class="input" type="text" bind:value={newUser.display_name} placeholder="John Doe" />
          <label for="role">Role</label>
          <select id="role" class="input" bind:value={newUser.role}>
            <option value="user">User</option>
            <option value="admin">Admin</option>
          </select>
          <label for="pw">Temporary password (optional — leave blank to require password reset)</label>
          <input id="pw" class="input" type="password" bind:value={newUser.temporary_password} placeholder="Leave blank for secure flow" />
          {#if userError}<p class="error">{userError}</p>{/if}
          <button class="btn btn-primary" onclick={createUser}>Create</button>
        </div>
      {/if}

      {#if usersLoading}
        <p class="muted">Loading…</p>
      {:else if users.length === 0}
        <p class="muted">No users found.</p>
      {:else if visibleUsers.length === 0}
        <p class="muted">No active users — {users.length - visibleUsers.length} inactive hidden. Toggle "Show inactive" above.</p>
      {:else}
        <table class="users-table compact">
          <thead>
            <tr>
              <th>Email</th>
              <th>Name</th>
              <th>Role</th>
              <th title="Storage cap for presentations + uploaded sources. Blank = use the system default. 0 = unlimited.">Quota (MB)</th>
              <th title="Per-account weekly caps on curriculum/slideshow/video builds, test generation, and professor chat + design turns. Falls back to Admin -> Budget Defaults when not customized.">AI Budget</th>
              <th>MFA</th>
              <th>Status</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {#each visibleUsers as u}
              {@const overrideCount = budgetCategories.filter((cat) => u[cat.limit] !== null && u[cat.limit] !== undefined).length}
              <tr>
                <td>{u.email}</td>
                <td>{u.display_name}</td>
                <td><span class="pill">{u.role}</span></td>
                <td class="quota">
                  <input
                    class="input quota-input"
                    type="number"
                    min="0"
                    step="128"
                    placeholder={budgetDefaults ? String(budgetDefaults.storage_quota_mb_default) : ''}
                    aria-label="Storage quota override in MB for {u.email}"
                    value={u.storage_quota_mb ?? ''}
                    onchange={(e) => setQuota(u, e.currentTarget.value)} />
                  {#if quotaSaved === u.id}<span class="quota-ok" aria-live="polite">saved</span>{/if}
                </td>
                <td class="quota">
                  {#if u.role === 'admin'}
                    <span class="muted">unlimited</span>
                  {:else}
                    <button class="btn btn-sm" onclick={() => openBudgetModal(u)}>
                      AI Budget{#if overrideCount > 0}<span class="override-badge" title="{overrideCount} custom">{overrideCount}</span>{/if}
                    </button>
                  {/if}
                </td>
                <td>{u.mfa_enabled ? '✓' : '—'}</td>
                <td>{u.is_active ? 'active' : 'inactive'}</td>
                <td class="actions">
                  <button class="btn-action" onclick={() => openEmailModal(u)} title="Change email of {u.email}" aria-label="Change email of {u.email}">✎</button>
                  <button class="btn-action" onclick={() => resetPassword(u.id, u.email)} title="Reset password">🔑</button>
                  {#if u.mfa_enabled}
                    <button class="btn-action" onclick={() => removeMFA(u.id, u.email)} title="Remove MFA">🔓</button>
                  {/if}
                  {#if u.is_active}
                    <button class="btn-action danger" onclick={() => deleteUser(u.id)} title="Deactivate user">✕</button>
                  {:else}
                    <button class="btn-action danger" onclick={() => purgeUserPermanently(u.id, u.email)} title="Permanently delete user and all their data">🗑</button>
                  {/if}
                </td>
              </tr>
            {/each}
          </tbody>
        </table>
      {/if}
    </div>

  <!-- INVITES TAB -->
  {:else if tab === 'invites'}
    <div class="card">
      <div class="header">
        <h2>Registration Invites</h2>
        <button class="btn btn-primary btn-sm" onclick={createInvite} disabled={creatingInvite}>
          {creatingInvite ? 'Creating…' : 'Create Invite'}
        </button>
      </div>
      <p class="muted">Registration is closed by default — new accounts need one of these single-use links.</p>
      {#if inviteError}<p class="error">{inviteError}</p>{/if}
      {#if lastInviteLink}
        <div class="form">
          <label for="last-invite">New invite link (copy it now — the token isn't shown again after you leave this page)</label>
          <input id="last-invite" class="input" readonly value={lastInviteLink} onclick={(e) => e.currentTarget.select()} />
        </div>
      {/if}

      {#if invitesLoading}
        <p class="muted">Loading…</p>
      {:else if invites.length === 0}
        <p class="muted">No invites yet.</p>
      {:else}
        <table class="users-table">
          <thead>
            <tr>
              <th>Status</th>
              <th>Created by</th>
              <th>Used by</th>
              <th>Expires</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {#each invites as inv}
              <tr>
                <td><span class="pill">{inv.status}</span></td>
                <td>{inv.created_by_email}</td>
                <td>{inv.used_by_email ?? '—'}</td>
                <td>{new Date(inv.expires_at).toLocaleString()}</td>
                <td class="actions">
                  {#if inv.status === 'pending'}
                    <button class="btn-action" onclick={() => copyInviteLink(inv.token)} title="Copy invite link">⧉</button>
                  {/if}
                </td>
              </tr>
            {/each}
          </tbody>
        </table>
      {/if}
    </div>

  <!-- MODELS TAB -->
  {:else if tab === 'models'}
    {#if !cfg}
      <p class="muted">Loading…</p>
    {:else}
      {#snippet bedrockAdvanced(extraKey: string, maxTokensKey: string | null)}
        <details class="advanced">
          <summary>Advanced (reasoning-model overrides)</summary>
          <label for={`${extraKey}-json`}>Extra request fields (JSON, merged into Bedrock's additionalModelRequestFields)</label>
          <textarea
            id={`${extraKey}-json`} class="input json-field" rows="2"
            placeholder={'e.g. {"thinking":{"type":"disabled"}}'}
            value={cfg[extraKey] ?? ''}
            oninput={(e) => (cfg[extraKey] = e.currentTarget.value)}
          ></textarea>
          {#if cfg[extraKey] && !validExtraJson(cfg[extraKey])}
            <p class="error">Invalid JSON object</p>
          {/if}
          {#if maxTokensKey}
            <label for={`${maxTokensKey}-input`}>Max output tokens (blank = default 8192)</label>
            <input
              id={`${maxTokensKey}-input`} class="input" type="number" min="1" placeholder="8192"
              value={cfg[maxTokensKey] ?? ''}
              oninput={(e) => (cfg[maxTokensKey] = e.currentTarget.value ? Number(e.currentTarget.value) : null)}
            />
          {/if}
          <p class="muted">If this lane's model spends its whole budget on hidden reasoning and returns no text, raise the token budget above or disable thinking here.</p>
        </details>
      {/snippet}
      {#snippet laneBlock(lane: 'professor' | 'fast' | 'embed', title: string)}
        {@const pkey = `provider_${lane}`}
        <div class="lane">
          <label for={`${lane}-provider`}>{title}</label>
          <div class="lane-row">
            <select id={`${lane}-provider`} class="input" bind:value={cfg[pkey]}>
              <option value="ollama">Ollama (local)</option>
              <option value="openai_compat">OpenRouter / OpenAI-compatible</option>
              <option value="bedrock">AWS Bedrock</option>
              {#if lane === 'embed'}<option value="fastembed">Built-in CPU embedder (no Ollama, free)</option>{/if}
            </select>
            <button class="btn btn-sm" type="button" onclick={() => testLane(lane)} disabled={laneTesting[lane] || saving}>
              {laneTesting[lane] ? 'Testing…' : 'Save & test'}
            </button>
          </div>
          {#if lane === 'embed' && embedPicks.length}
            <p class="muted small" id="embed-overall">{embedPicks.map((p: any) => `${p.label}: ${p.model} on ${embedKindLabel[p.kind] ?? p.kind}${p.provisional ? ' (provisional)' : ''}`).join('. ')}.</p>
          {/if}
          {#key cfg[pkey]}
            <ModelPicker provider={cfg[pkey]} {lane} bind:value={cfg[modelField(lane, cfg[pkey])]} idBase={`${lane}-model`} />
          {/key}
          {#if cfg[pkey] === 'openai_compat' && !cfg[`openai_compat_model_${lane}`] && cfg.resolved?.[lane]?.model}
            <p class="muted small">No model chosen: using the Best value pick, {cfg.resolved[lane].model}.</p>
          {/if}
          {#if cfg[pkey] === 'bedrock'}
            {@render bedrockAdvanced(`bedrock_extra_${lane}`, lane === 'embed' ? null : `bedrock_max_tokens_${lane}`)}
          {/if}
          {#if laneTest[lane]}
            {@const t = laneTest[lane]}
            <p class={t.ok ? 'ok small' : 'error small'} role="status">
              {t.ok ? `● works — ${t.provider} ${t.model}${t.dim ? `, ${t.dim}-dimension vectors` : `, replied "${t.reply}"`} in ${t.latency_ms} ms`
                    : `● failed — ${t.error}`}
            </p>
          {/if}
        </div>
      {/snippet}
      <div class="grid">
        <div class="card form">
          {@render laneBlock('professor', 'Professor (tutor chat, lessons, essay grading)')}
          {@render laneBlock('fast', 'Fast (curriculum chat, test generation, short answers)')}
          {@render laneBlock('embed', 'Embeddings (search over your sources)')}
          {#if migration?.migrating}
            <p class="warn">⚠ Now embedding with <b>{migration.active}</b>. {migration.pending_sources} source(s) still in <b>{migration.legacy}</b> — each migrates automatically the first time it's queried.</p>
          {/if}

          <SpeechSettings bind:cfg bind:elevenlabsKey={elevenlabsKeyInput} {speechVoices}
                          reloadVoices={loadSpeechVoices} />

          <label for="pin">Pin to one Ollama model (avoids swap latency — blank = route per role)</label>
          <select id="pin" class="input" bind:value={cfg.model_pin}>
            <option value="">(none)</option>
            {#each availableModels as m}
              <option value={m}>{m}</option>
            {/each}
          </select>
          <button class="btn btn-primary" onclick={saveModels} disabled={saving}>{saving ? 'Saving…' : 'Save'}</button>
          {#if savedMsg}<p class="muted">{savedMsg}</p>{/if}
        </div>

        <div class="status-col">
          <aside class="card">
            <h2>OpenRouter / OpenAI-compatible</h2>
            <label for="compat-preset">Service</label>
            <select id="compat-preset" class="input" bind:value={cfg.openai_compat_preset}>
              <option value="openrouter">OpenRouter (hundreds of models, one key)</option>
              <option value="openai">OpenAI</option>
              <option value="custom">Other OpenAI-compatible server (LM Studio, vLLM, llama.cpp, Ollama /v1)</option>
            </select>
            <label for="compat-url">Base URL {cfg.openai_compat_preset !== 'custom' ? '(blank = the service default)' : ''}</label>
            <input id="compat-url" class="input mono" bind:value={cfg.openai_compat_base_url}
                   placeholder={cfg.presets?.[cfg.openai_compat_preset] || 'http://localhost:1234/v1'} />
            <label for="compat-key">
              API key {cfg.openai_compat_api_key_set ? `(set${cfg.openai_compat_api_key_source === 'env' ? ' in .env' : ''} — leave blank to keep)` : '(not set)'}
            </label>
            <input id="compat-key" class="input" type="password" autocomplete="off" bind:value={compatKeyInput}
                   placeholder={cfg.openai_compat_api_key_set ? '••••••••' : cfg.openai_compat_preset === 'custom' ? 'often not needed' : 'required'} />
            <p class="muted small">The key is stored on this server and never shown again. Pointing the service at a different server forgets a stored key. Per-user AI budgets apply to this provider as to the others.</p>
            {#if cfg.openai_compat}
              {#if cfg.openai_compat.reachable}
                <p class="ok">● reachable — {cfg.openai_compat.models} models at {cfg.openai_compat.base_url}</p>
              {:else}
                <p class="error">● unreachable — {cfg.openai_compat.error}</p>
              {/if}
            {/if}
          </aside>

          {#if tiers?.tiers?.length}
            <aside class="card">
              <h2>Local models for this hardware</h2>
              <p class="muted small">{tiers.vram_mb ? `GPU with ${(tiers.vram_mb / 1024).toFixed(0)} GB detected.` : 'No NVIDIA GPU detected: models would run on the CPU.'}</p>
              {#each tiers.tiers as t}
                <div class="tier" class:suggested={t.id === tiers.suggested}>
                  <div class="row"><b>{t.label}</b>{#if t.id === tiers.suggested}<span class="pill">suggested for your hardware</span>{/if}</div>
                  <div class="muted small mono">{t.professor} · {t.fast} · {t.embed}</div>
                  <div class="muted small">{t.download_gb ? `about ${t.download_gb} GB to download` : ''}{t.professor_tok_s ? ` · ${t.professor_tok_s} / ${t.fast_tok_s} tok/s measured` : ''}</div>
                  {#if t.note}<div class="muted small">{t.note}</div>{/if}
                  {#if t.id === tiers.suggested}
                    <button class="btn btn-sm" type="button" onclick={() => useTier(t)}>Use these models</button>
                  {/if}
                </div>
              {/each}
            </aside>
          {/if}

          <aside class="card">
            <h2>Ollama status</h2>
            {#if cfg.ollama?.reachable}
              <p class="ok">● reachable</p>
              {#each Object.entries(cfg.ollama.models) as [role, m]}
                {@const info = m as { name: string; present: boolean }}
                <div class="row">
                  <span>{role}</span>
                  <span class="pill">{info.name}</span>
                  <span class={info.present ? 'ok' : 'error'}>{info.present ? 'installed' : 'missing'}</span>
                </div>
              {/each}
              {#if cfg.ollama.pin}<p class="muted">Pinned: {cfg.ollama.pin}</p>{/if}
            {:else}
              <p class="error">● unreachable — {cfg.ollama?.error}</p>
            {/if}
          </aside>

          <aside class="card">
            <h2>AWS Bedrock</h2>
            <label for="bedrock-region">Region</label>
            <input id="bedrock-region" class="input" bind:value={cfg.bedrock_region} placeholder="us-east-1" />

            <label for="bedrock-access-key">
              Access key ID {cfg.bedrock_access_key_set ? '(set — leave blank to keep)' : '(not set — falls back to env/IAM)'}
            </label>
            <input
              id="bedrock-access-key" class="input" type="password"
              bind:value={bedrockAccessKeyInput}
              placeholder={cfg.bedrock_access_key_set ? '••••••••' : 'optional'}
            />

            <label for="bedrock-secret-key">
              Secret access key {cfg.bedrock_secret_set ? '(set — leave blank to keep)' : '(not set — falls back to env/IAM)'}
            </label>
            <input
              id="bedrock-secret-key" class="input" type="password"
              bind:value={bedrockSecretKeyInput}
              placeholder={cfg.bedrock_secret_set ? '••••••••' : 'optional'}
            />

            <button class="btn" onclick={testBedrockConnection} disabled={testingBedrock}>
              {testingBedrock ? 'Testing…' : 'Test connection'}
            </button>
            <p class="muted">Autosaves any typed keys, then probes Bedrock with them.</p>
            {#if cfg.bedrock?.reachable}
              <p class="ok">● reachable{cfg.bedrock.region ? ` (${cfg.bedrock.region})` : ''}</p>
            {:else if cfg.bedrock}
              <p class="error">● unreachable — {cfg.bedrock.error}</p>
            {/if}
            {#if bedrockTestMsg}<p class="muted">{bedrockTestMsg}</p>{/if}
          </aside>

          <aside class="card">
            <h2>Embedding index</h2>
            {#if migration}
              <div class="row"><span>Active</span><span class="pill">{migration.active}</span></div>
              {#if migration.migrating}
                <div class="row"><span>Old space</span><span class="pill">{migration.legacy}</span></div>
                <div class="row"><span>Pending sources</span><span class="pill">{migration.pending_sources}</span></div>
              {/if}
              {#if migration.status === 'running'}
                <p class="muted">Draining {migration.done}/{migration.total} sources…</p>
              {:else if migration.status === 'error'}
                <p class="error">● failed — {migration.error}</p>
              {:else if migration.migrating}
                <p class="warn">Migrating on demand — sources re-embed as they're queried. No action needed.</p>
              {:else}
                <p class="ok">● single embed space</p>
              {/if}
              <button class="btn" onclick={() => startDrain(false)} disabled={!migration.migrating || migration.status === 'running'}>
                {migration.status === 'running' ? 'Draining…' : 'Migrate everything now'}
              </button>
              <button class="btn" onclick={() => startDrain(true)} disabled={!migration.migrating || migration.status === 'running'}>
                Migrate + delete old space
              </button>
              <p class="muted">Optional. Lazy migration already covers anything queried; these pay to re-embed sources that may never be used again. Billable on Bedrock.</p>
            {/if}
          </aside>
        </div>
      </div>
    {/if}

  <!-- BUDGET DEFAULTS TAB -->
  {:else if tab === 'budget-defaults'}
    <div class="card">
      <div class="header">
        <h2>Budget Defaults</h2>
      </div>
      <p class="muted">System-wide fallback storage cap and weekly AI budgets. Applies to any
        account that has no per-user override set on the Users tab (AI Budget popup / Quota field).
        Changing a value here immediately affects every account still inheriting it.</p>
      {#if !budgetDefaults}
        <p class="muted">Loading…</p>
      {:else}
        <div class="form budget-defaults-form">
          <label for="bd-quota">Storage quota (MB, 0 = unlimited)</label>
          <input id="bd-quota" class="input" type="number" min="0" step="128"
                 bind:value={budgetDefaultsDraft.storage_quota_mb_default} />

          <label for="bd-curriculum">Curriculum builds / week (0 = unlimited)</label>
          <input id="bd-curriculum" class="input" type="number" min="0" step="1"
                 bind:value={budgetDefaultsDraft.ai_curriculum_builds_limit_default} />

          <label for="bd-slideshow">Slideshow builds / week (0 = unlimited)</label>
          <input id="bd-slideshow" class="input" type="number" min="0" step="1"
                 bind:value={budgetDefaultsDraft.ai_slideshow_builds_limit_default} />

          <label for="bd-video">Video builds / week (0 = unlimited)</label>
          <input id="bd-video" class="input" type="number" min="0" step="1"
                 bind:value={budgetDefaultsDraft.ai_video_builds_limit_default} />

          <label for="bd-test">Test generations / week (0 = unlimited)</label>
          <input id="bd-test" class="input" type="number" min="0" step="1"
                 bind:value={budgetDefaultsDraft.ai_test_generations_limit_default} />

          <label for="bd-professor">Professor turns / week (0 = unlimited)</label>
          <input id="bd-professor" class="input" type="number" min="0" step="1"
                 bind:value={budgetDefaultsDraft.ai_professor_turns_limit_default} />

          <button class="btn btn-primary" onclick={saveBudgetDefaults} disabled={budgetDefaultsSaving}>
            {budgetDefaultsSaving ? 'Saving…' : 'Save'}
          </button>
          {#if budgetDefaultsMsg}<p class="muted">{budgetDefaultsMsg}</p>{/if}
        </div>
      {/if}
    </div>

  <!-- NEW USER POPUP TAB -->
  {:else if tab === 'new-user-popup'}
    <div class="card">
      <div class="header">
        <h2>New User Popup</h2>
      </div>
      <p class="muted">Shown on login to any account with the popup still enabled on their side.
        A user can uncheck "show next time" from the popup to suppress it for good; that
        suppression is per-account and this tab can't clear it. Content is raw HTML, sanitized
        client-side before rendering.</p>
      {#if popupLoading}
        <p class="muted">Loading…</p>
      {:else}
        <div class="form">
          <label class="inline-toggle">
            <input type="checkbox" bind:checked={popupEnabled} />
            Enabled
          </label>

          <label for="popup-html">HTML content</label>
          <textarea id="popup-html" class="input mono" rows="8"
                    bind:value={popupHtml}
                    placeholder="<h2>Welcome!</h2><p>Thanks for joining.</p>"></textarea>

          <span class="label-text">Preview</span>
          <div class="preview">{@html DOMPurify.sanitize(popupHtml)}</div>

          {#if popupMsg}<p class:error={popupMsg !== 'Saved'} class:muted={popupMsg === 'Saved'}>{popupMsg}</p>{/if}
          <button class="btn btn-primary" onclick={saveNewUserPopup} disabled={popupSaving}>
            {popupSaving ? 'Saving…' : 'Save'}
          </button>
        </div>
      {/if}
    </div>

  <!-- BANNER TAB -->
  {:else if tab === 'banner'}
    <div class="card">
      <div class="header">
        <h2>Site Banner</h2>
      </div>
      <p class="muted">Shown at the top of every page for every user. Changing the content bumps
        the banner's version, which resets every user's dismissal — everyone sees the new message
        again until they dismiss it. Content is raw HTML, sanitized client-side before rendering.</p>
      {#if bannerLoading}
        <p class="muted">Loading…</p>
      {:else}
        <div class="form">
          <label class="inline-toggle">
            <input type="checkbox" bind:checked={bannerEnabled} />
            Enabled
          </label>

          <label for="banner-html">HTML content</label>
          <textarea id="banner-html" class="input mono" rows="6"
                    bind:value={bannerHtml}
                    placeholder="<p>Scheduled maintenance tonight at 10pm.</p>"></textarea>

          <span class="label-text">Preview</span>
          <div class="preview">{@html DOMPurify.sanitize(bannerHtml)}</div>

          {#if bannerMsg}<p class:error={bannerMsg !== 'Saved'} class:muted={bannerMsg === 'Saved'}>{bannerMsg}</p>{/if}
          <button class="btn btn-primary" onclick={saveBannerAdmin} disabled={bannerSaving}>
            {bannerSaving ? 'Saving…' : 'Save'}
          </button>
        </div>
      {/if}
    </div>

  <!-- BACKUPS TAB -->
  {:else if tab === 'backups'}
    <div class="card">
      <div class="header"><h2>Backups</h2></div>
      <p class="muted">A backup holds the database and the media, uploads and vector-store folders, so it contains every user's data.
        PATH makes one on a schedule, and before every update. They are made and restored on the server, not from this page:
        <code>./manage.sh backup</code>, <code>./manage.sh restore &lt;bundle&gt;</code>. See docs/guides/BACKUP.md.</p>
      {#if backupError}
        <p class="error">{backupError}</p>
      {:else if !backupInfo}
        <p class="muted">Loading…</p>
      {:else}
        <p>
          <strong>Schedule:</strong> {backupInfo.schedule === 'off' ? 'off (only when you run it)' : backupInfo.schedule}
          · <strong>Kept:</strong> the newest {backupInfo.keep}
          · <strong>Folder:</strong> <code>{backupInfo.directory}</code>
        </p>
        <p class="muted">Change these in <code>.env</code> (BACKUP_SCHEDULE, BACKUP_KEEP, BACKUP_DIR), then run <code>./manage.sh backup schedule apply</code>.</p>
        {#if backupInfo.backups.length === 0}
          <p class="muted">No backup has been made yet. Run <code>./manage.sh backup</code> now.</p>
        {:else}
          <table class="users-table">
            <thead><tr><th>When</th><th>Kind</th><th>Size</th><th>File</th></tr></thead>
            <tbody>
              {#each backupInfo.backups as b (b.id)}
                <tr>
                  <td>{new Date(b.created_at).toLocaleString()}</td>
                  <td>{b.label}</td>
                  <td>{mb(b.size_bytes)}</td>
                  <td><code>{b.location}</code></td>
                </tr>
              {/each}
            </tbody>
          </table>
        {/if}
      {/if}
    </div>

  <!-- SETTINGS TAB -->
  {:else if tab === 'settings'}
    <div class="card">
      <div class="header">
        <h2>Settings</h2>
      </div>
      <p class="muted">Login-security policy. Enforcement is checked at sign-in: a user without
        MFA who is covered by one of these switches is guided through QR setup before they can
        do anything else. Users who already have MFA are unaffected either way.</p>
      {#if securityLoading || !securitySettings}
        <p class="muted">Loading…</p>
      {:else}
        <div class="form">
          <label class="inline-toggle">
            <input type="checkbox" bind:checked={securitySettings.mfa_enforce_admin} />
            Enforce MFA for Admin accounts
          </label>
          <label class="inline-toggle">
            <input type="checkbox" bind:checked={securitySettings.mfa_enforce_all} />
            Enforce MFA for all accounts
          </label>

          <label for="admin-contact">Administrator contact email address</label>
          <input id="admin-contact" class="input" type="email"
                 bind:value={securitySettings.admin_contact_email}
                 placeholder="admin@yourdomain.com" />
          <p class="muted small">Shown to anyone denied login (inactive or unregistered account)
            so they know who to contact. Blank falls back to the server's configured admin email.</p>

          {#if securityMsg}<p class:error={securityMsg !== 'Saved'} class:muted={securityMsg === 'Saved'}>{securityMsg}</p>{/if}
          <button class="btn btn-primary" onclick={saveSecuritySettings} disabled={securitySaving}>
            {securitySaving ? 'Saving…' : 'Save'}
          </button>
        </div>
      {/if}
    </div>

  <!-- ACTIVITY LOGS TAB -->
  {:else if tab === 'activity-logs'}
    <div class="card">
      <div class="header">
        <h2>Activity Log</h2>
      </div>

      <div class="filters">
        <div class="filter-group">
          <label for="activity-user-filter">Filter by user:</label>
          <select id="activity-user-filter" class="input" bind:value={activityUserFilter}>
            <option value={undefined}>All users</option>
            {#each availableUsers as u}
              <option value={u.id}>{u.display_name ? `${u.display_name} (${u.email})` : u.email}</option>
            {/each}
          </select>
        </div>
        <button class="btn btn-primary btn-sm" onclick={loadLogs} disabled={logsLoading}>
          {logsLoading ? 'Loading…' : 'Apply Filter'}
        </button>
      </div>

      {#if logsLoading}
        <p class="muted">Loading logs…</p>
      {:else if logs.length === 0}
        <p class="muted">No activity in the past 7 days.</p>
      {:else}
        <div class="activity-feed">
          {#each logs as log}
            {@const color = getActionColor(log.action)}
            <div class="activity-item">
              <span class="badge" class:badge-success={color === 'success'} class:badge-error={color === 'error'} class:badge-info={color === 'info'} class:badge-warning={color === 'warning'} class:badge-default={color === 'default'}>{log.action}</span>
              <span class="description">{log.description}</span>
              <span class="meta">
                {#if log.user_email}<span>{log.user_name ? `${log.user_name} (${log.user_email})` : log.user_email}</span>{/if}
                {#if log.ip_address}<span>IP: {log.ip_address}</span>{/if}
                <span>{new Date(log.created_at).toLocaleString()}</span>
              </span>
            </div>
          {/each}
        </div>
      {/if}
    </div>

  <!-- CURRICULUM LOGS TAB -->
  {:else if tab === 'curriculum-logs'}
    <div class="card">
      <div class="header">
        <h2>Curriculum Operation Logs</h2>
      </div>

      <div class="filters">
        <div class="filter-group">
          <label for="curriculum-user-filter">Filter by user:</label>
          <select id="curriculum-user-filter" class="input" bind:value={curriculumUserFilter}>
            <option value={undefined}>All users</option>
            {#each availableUsers as u}
              <option value={u.id}>{u.display_name ? `${u.display_name} (${u.email})` : u.email}</option>
            {/each}
          </select>
        </div>
        <div class="filter-group">
          <label for="curriculum-subject-filter">Filter by curriculum:</label>
          <select id="curriculum-subject-filter" class="input" bind:value={curriculumSubjectFilter}>
            <option value={undefined}>All curricula</option>
            {#each [...new Set(curriculumLogs.map((l: any) => l.context?.subject).filter(Boolean))] as subject}
              <option value={subject}>{subject}</option>
            {/each}
          </select>
        </div>
        <button class="btn btn-primary btn-sm" onclick={loadCurriculumLogs} disabled={curriculumLogsLoading}>
          {curriculumLogsLoading ? 'Loading…' : 'Apply Filters'}
        </button>
      </div>

      {#if curriculumLogsLoading}
        <p class="muted">Loading curriculum logs…</p>
      {:else if curriculumLogs.length === 0}
        <p class="muted">No curriculum operations found.</p>
      {:else}
        <div class="curriculum-logs-feed">
          {#each curriculumLogs as log}
            <div class="curriculum-log-item">
              <span class="operation-badge" class:success={log.status === 'completed'} class:error={log.status === 'failed'}>{log.operation}</span>
              <span class="status" class:success={log.status === 'completed'} class:error={log.status === 'failed'}>{log.status}</span>
              <span class="cl-sep">·</span>
              <span class="cl-user">{log.user_name ? `${log.user_name} (${log.user_email})` : log.user_email}</span>
              <span class="cl-time muted">{new Date(log.started_at).toLocaleString()}</span>
              <span class="cl-sep">·</span>
              <span class="muted">{log.duration_ms.toFixed(0)}ms</span>
              {#if log.context?.subject}<span class="cl-sep">·</span><span>{log.context.subject}</span>{/if}
              {#if log.curriculum_id}<span class="cl-sep">·</span><span class="muted">#{log.curriculum_id}</span>{/if}
              {#if log.structure_generated}<span class="cl-sep">·</span><span class="success">✓ struct</span>{/if}
              {#if log.llm_calls?.length > 0}
                <span class="cl-sep">·</span>
                <span class="muted" title={log.llm_calls.map((c: any) => `${c.step}: ${c.prompt_tokens}→${c.generated_tokens}tok ${c.duration_ms.toFixed(0)}ms`).join('\n')}>{log.llm_calls.length} LLM call{log.llm_calls.length > 1 ? 's' : ''}</span>
              {/if}
              {#if log.error}<span class="cl-sep">·</span><span class="error-text" title={log.error}>⚠ {log.error.length > 60 ? log.error.slice(0, 60) + '…' : log.error}</span>{/if}
            </div>
          {/each}
        </div>
      {/if}
    </div>
  {/if}

  <!-- CHANGE EMAIL POPUP -->
  {#if emailModalUser}
    <div class="modal-overlay" role="presentation" onclick={(e) => { if (e.target === e.currentTarget) closeEmailModal(); }}>
      <div class="modal" role="dialog" aria-modal="true" tabindex="-1" aria-labelledby="email-modal-title" use:dialog={closeEmailModal}>
        <div class="header">
          <h2 id="email-modal-title">Change email</h2>
          <button class="btn-action" onclick={closeEmailModal} title="Close" aria-label="Close">✕</button>
        </div>
        <form class="form" onsubmit={(e) => { e.preventDefault(); saveEmail(); }}>
          <p>Current address: <strong>{emailModalUser.email}</strong></p>
          <label for="new-email">New email address</label>
          <input id="new-email" class="input" type="email" autocomplete="off" required
                 bind:value={emailDraft} aria-describedby="new-email-help" />
          <p id="new-email-help" class="muted small">They will be signed out everywhere and must sign in with the new address.
            Their courses, progress and password stay the same.</p>
          {#if emailError}<p class="error" role="alert">{emailError}</p>{/if}
          <div class="modal-actions">
            <button type="button" class="btn" onclick={closeEmailModal}>Cancel</button>
            <button type="submit" class="btn btn-primary" disabled={emailSaving}>
              {emailSaving ? 'Saving…' : 'Save'}
            </button>
          </div>
        </form>
      </div>
    </div>
  {/if}

  <!-- AI BUDGET POPUP -->
  {#if budgetModalUser}
    <div class="modal-overlay" role="presentation" onclick={(e) => { if (e.target === e.currentTarget) closeBudgetModal(); }}>
      <div class="modal" role="dialog" aria-modal="true" tabindex="-1" aria-label="AI Budget for {budgetModalUser.email}" use:dialog={closeBudgetModal}>
        <div class="header">
          <h2>AI Budget — {budgetModalUser.email}</h2>
          <button class="btn-action" onclick={closeBudgetModal} title="Close">✕</button>
        </div>
        <p class="muted">Blank uses the system default (Admin → Budget Defaults). 0 = unlimited.</p>
        <div class="form">
          {#each budgetCategories as cat}
            <label for="bm-{cat.limit}">
              {cat.label} / week
              <span class="muted small">
                — {budgetModalUser[cat.used]} used this week,
                default {budgetDefaults ? budgetDefaults[cat.default] : '…'}
              </span>
            </label>
            <input
              id="bm-{cat.limit}"
              class="input"
              type="number"
              min="0"
              step="1"
              placeholder={budgetDefaults ? String(budgetDefaults[cat.default]) : ''}
              value={budgetModalDraft[cat.limit] ?? ''}
              oninput={(e) => budgetModalDraft[cat.limit] = e.currentTarget.value.trim() === '' ? null : Number(e.currentTarget.value)} />
          {/each}
          {#if budgetModalError}<p class="error">{budgetModalError}</p>{/if}
          <div class="modal-actions">
            <button class="btn" onclick={closeBudgetModal}>Cancel</button>
            <button class="btn btn-primary" onclick={saveBudgetModal} disabled={budgetModalSaving}>
              {budgetModalSaving ? 'Saving…' : 'Save'}
            </button>
          </div>
        </div>
      </div>
    </div>
  {/if}
{/if}

<style>
  .tabs-bar { display: flex; align-items: center; justify-content: space-between; gap: 1rem; margin-bottom: 1rem; flex-wrap: wrap; }
  .tabs { display: flex; gap: 0.3rem; flex-wrap: wrap; }
  .tab {
    flex: 0; background: var(--bg); border: 1px solid var(--border); color: var(--text-dim);
    padding: 0.5rem 0.8rem; border-radius: 8px; cursor: pointer; font: inherit;
  }
  .tab.on { color: var(--accent); border-color: var(--accent-dim); }
  .restart-area { display: flex; align-items: center; gap: 0.6rem; flex-shrink: 0; }
  .restart-msg { font-size: 0.82rem; }

  .header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 1rem; }
  .header h2 { margin: 0; }
  .header-actions { display: flex; align-items: center; gap: 0.9rem; }
  .inline-toggle { display: flex; align-items: center; gap: 0.4rem; color: var(--text-dim); font-size: 0.85rem; cursor: pointer; user-select: none; }
  .inline-toggle input { cursor: pointer; }
  .btn-sm { padding: 0.4rem 0.8rem; font-size: 0.9rem; }

  .form { display: flex; flex-direction: column; gap: 0.4rem; }
  .form label { margin-top: 0.7rem; }
  .form .btn { align-self: flex-start; margin-top: 0.7rem; }
  .form select.input, .form input.input { cursor: pointer; }
  .form textarea.mono { font-family: var(--mono, monospace); font-size: 0.82rem; resize: vertical; }
  .preview {
    padding: 0.75rem 0.9rem;
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 8px;
    min-height: 3rem;
  }
  .preview :global(p) { margin: 0 0 0.5rem; }
  .preview :global(p:last-child) { margin-bottom: 0; }

  .users-table { width: 100%; border-collapse: collapse; margin-top: 1rem; }
  .users-table th { text-align: left; padding: 0.6rem; border-bottom: 1px solid var(--border); color: var(--text-dim); font-weight: 600; }
  .users-table td { padding: 0.6rem; border-bottom: 1px solid var(--border); }
  .users-table .pill { display: inline-block; }
  .users-table .actions { display: flex; gap: 0.3rem; }
  .users-table .quota { white-space: nowrap; }
  .quota-input { width: 6.5rem; padding: 0.3rem 0.4rem; }
  .quota-ok { margin-left: 0.4rem; font-size: 0.75rem; color: var(--text-dim); }
  .override-badge { display: inline-flex; align-items: center; justify-content: center; min-width: 1.1rem; height: 1.1rem; margin-left: 0.35rem; padding: 0 0.25rem; border-radius: 999px; background: var(--accent); color: var(--bg); font-size: 0.68rem; font-weight: 600; }
  .budget-defaults-form { max-width: 28rem; }

  .modal-overlay { position: fixed; inset: 0; background: var(--overlay); display: flex; align-items: center; justify-content: center; z-index: 100; padding: 1rem; }
  .modal { background: var(--bg-card, var(--bg)); border: 1px solid var(--border); border-radius: 8px; padding: 1.2rem; width: 100%; max-width: 28rem; max-height: 90vh; overflow-y: auto; }
  .modal .header { margin-bottom: 0.5rem; }
  .modal .form label { margin-top: 0.6rem; }
  .modal-actions { display: flex; justify-content: flex-end; gap: 0.5rem; margin-top: 1rem; }
  .btn-action { background: none; border: none; color: var(--text-dim); cursor: pointer; font-size: 1rem; padding: 0.2rem 0.4rem; }
  .btn-action:hover { color: var(--accent); }
  .btn-action.danger:hover { color: var(--error); }

  .advanced { margin-top: 0.7rem; border: 1px solid var(--border); border-radius: 8px; padding: 0.5rem 0.7rem; }
  .advanced summary { cursor: pointer; color: var(--text-dim); font-size: 0.88rem; }
  .advanced label { font-size: 0.85rem; }
  .json-field { font-family: var(--mono); font-size: 0.82rem; }

  .grid { display: grid; grid-template-columns: 1.3fr 1fr; gap: 1.2rem; }
  .status-col { display: flex; flex-direction: column; gap: 1.2rem; }
  .lane { display: flex; flex-direction: column; gap: 0.4rem; padding-bottom: 0.6rem; border-bottom: 1px solid var(--border); }
  .lane-row { display: flex; gap: 0.4rem; }
  .lane-row .input { flex: 1; }
  .tier { padding: 0.4rem 0; border-top: 1px solid var(--border); display: flex; flex-direction: column; gap: 0.2rem; }
  .tier.suggested { border-left: 2px solid var(--accent); padding-left: 0.5rem; }
  .mono { font-family: var(--mono); }
  .row { display: flex; align-items: center; gap: 0.6rem; margin-bottom: 0.4rem; }
  .ok { color: var(--success); }
  .error { color: var(--error); }
  .warn { color: var(--warning); font-size: 0.85rem; }

  .activity-feed { display: flex; flex-direction: column; gap: 2px; margin-top: 0.6rem; }
  .activity-item {
    display: flex; align-items: baseline; gap: 0.5rem; padding: 0.25rem 0.5rem;
    border-radius: 4px; flex-wrap: wrap;
  }
  .activity-item:hover { background: var(--bg-alt); }

  .badge {
    display: inline-block; padding: 0.15rem 0.45rem; border-radius: 3px; font-size: 0.75rem;
    font-weight: 600; min-width: 72px; text-align: center; flex-shrink: 0;
  }
  .badge-success { background: var(--success-bg); color: var(--success); }
  .badge-error { background: var(--error-bg); color: var(--error); }
  .badge-info { background: var(--info-bg); color: var(--info); }
  .badge-warning { background: var(--warning-bg); color: var(--warning); }
  .badge-default { background: var(--border); color: var(--text-dim); }

  .description { font-size: 0.9rem; flex: 1; }
  .meta { font-size: 0.78rem; color: var(--text-dim); display: flex; gap: 0.6rem; flex-wrap: wrap; margin-left: auto; }

  .filters {
    display: flex; gap: 0.8rem; margin-bottom: 1.5rem; flex-wrap: wrap; align-items: flex-end;
  }
  .filter-group { display: flex; flex-direction: column; gap: 0.3rem; }
  .filter-group label { font-size: 0.9rem; color: var(--text-dim); }
  .filter-group select { min-width: 180px; }

  .curriculum-logs-feed { display: flex; flex-direction: column; gap: 2px; margin-top: 0.6rem; }

  .curriculum-log-item {
    display: flex; align-items: baseline; gap: 0.5rem; flex-wrap: wrap;
    padding: 0.25rem 0.5rem; border-radius: 4px; font-size: 0.85rem;
  }
  .curriculum-log-item:hover { background: var(--bg-alt); }

  .operation-badge {
    display: inline-block; padding: 0.15rem 0.45rem; border-radius: 3px; font-size: 0.78rem; font-weight: 600;
    background: var(--info-bg); color: var(--info); flex-shrink: 0;
  }
  .operation-badge.success { background: var(--success-bg); color: var(--success); }
  .operation-badge.error { background: var(--error-bg); color: var(--error); }

  .status { font-size: 0.82rem; color: var(--text-dim); font-weight: 500; }
  .status.success { color: var(--success); }
  .status.error { color: var(--error); }

  .cl-sep { color: var(--border); user-select: none; }
  .cl-user { font-weight: 500; }
  .cl-time { font-size: 0.78rem; }

  .error-text { color: var(--error); font-size: 0.82rem; }

  @media (max-width: 760px) {
    .grid { grid-template-columns: 1fr; }
    .header { flex-direction: column; align-items: flex-start; gap: 0.5rem; }
    .badge { min-width: auto; }
    .filters { flex-direction: column; }
    .filter-group select { min-width: auto; width: 100%; }
  }
</style>
