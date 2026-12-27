/** Thin typed client for the PATH backend. Token stored in localStorage. */
import { env } from '$env/dynamic/public';
import { browser } from '$app/environment';

export const API_BASE = env.PUBLIC_API_BASE ?? '';

export const TOKEN_KEY = 'path_token';

export function getToken(): string | null {
  return browser ? localStorage.getItem(TOKEN_KEY) : null;
}
export function setToken(t: string) {
  if (browser) localStorage.setItem(TOKEN_KEY, t);
}
export function clearToken() {
  if (browser) localStorage.removeItem(TOKEN_KEY);
}

function authHeaders(extra: Record<string, string> = {}): Record<string, string> {
  const t = getToken();
  return t ? { ...extra, Authorization: `Bearer ${t}` } : extra;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const DEFAULT_TIMEOUT_MS = 30000;

/** fetch() with a hard timeout — a stalled request must fail loudly, not hang the UI forever. */
async function timedFetch(url: string, init: RequestInit = {}, timeoutMs = DEFAULT_TIMEOUT_MS): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch (e: any) {
    if (e?.name === 'AbortError') throw new ApiError(0, 'Request timed out — please try again');
    throw e;
  } finally {
    clearTimeout(timer);
  }
}

// Set by stores.ts: a signed-in request answered 401 means the session ended
// (token expired, account disabled, or an admin changed the account's email;
// ADR-0040), so the app signs out and returns to /login instead of showing errors.
let sessionEnded: (() => void) | null = null;
export function onSessionEnded(fn: () => void) {
  sessionEnded = fn;
}

async function handle(res: Response) {
  if (res.status === 204) return null;
  const body = await res.json().catch(() => ({}));
  // Not the sign-in calls themselves: their 401 is "wrong password", shown on the form.
  if (res.status === 401 && getToken() && !/\/api\/auth\/(login|mfa)/.test(res.url)) sessionEnded?.();
  if (!res.ok) {
    const detail = body?.detail ?? res.statusText;
    throw new ApiError(res.status, typeof detail === 'string' ? detail : JSON.stringify(detail));
  }
  return body;
}

/** POST that answers with audio (an Admin Speech audition); errors come back as text. */
export async function apiPostAudio(path: string, body: unknown): Promise<Blob> {
  const res = await timedFetch(
    `${API_BASE}${path}`,
    { method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }), body: JSON.stringify(body) },
    120000
  );
  if (!res.ok) {
    const j = await res.json().catch(() => ({}));
    throw new ApiError(res.status, typeof j?.detail === 'string' ? j.detail : res.statusText);
  }
  return res.blob();
}

export async function apiGet(path: string) {
  return handle(await timedFetch(`${API_BASE}${path}`, { headers: authHeaders() }));
}

export async function apiGetText(path: string): Promise<string> {
  const res = await fetch(`${API_BASE}${path}`, { headers: authHeaders() });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(res.status, body?.detail ?? res.statusText);
  }
  return res.text();
}

export async function apiPost(path: string, data?: unknown) {
  return handle(
    await timedFetch(`${API_BASE}${path}`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: data === undefined ? undefined : JSON.stringify(data)
    })
  );
}

export async function apiPut(path: string, data: unknown) {
  return handle(
    await timedFetch(`${API_BASE}${path}`, {
      method: 'PUT',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(data)
    })
  );
}

export async function apiDelete(path: string) {
  return handle(await timedFetch(`${API_BASE}${path}`, { method: 'DELETE', headers: authHeaders() }));
}

/** Poll a background job until completed or failed. */
export async function pollJob(
  jobId: string,
  onProgress?: (status: string, progress?: { stage: string; message: string; pct: number; elapsed_s?: number } | null) => void,
  intervalMs = 2000,
  timeoutMs = 7200000,
  jobPath = '/api/curricula/design/from-sources/job'
): Promise<any> {
  const startTime = Date.now();
  let notFoundStreak = 0;
  while (true) {
    try {
      const job = await apiGet(`${jobPath}/${jobId}`);
      notFoundStreak = 0;
      onProgress?.(job.status, job.progress);
      if (job.status === 'completed') return job.result;
      if (job.status === 'failed') throw new Error(job.error ?? 'Job failed');
    } catch (e: any) {
      if (e instanceof ApiError && e.status === 404) {
        notFoundStreak++;
        if (notFoundStreak >= 3) {
          throw new Error('Synthesis job was lost — the server may have restarted. Click Retry to try again.');
        }
      } else {
        throw e;
      }
    }
    if (Date.now() - startTime > timeoutMs) throw new Error('Job polling timeout');
    await new Promise(r => setTimeout(r, intervalMs));
  }
}

/** Upload a file via multipart/form-data. Extra fields merged into FormData. */
export async function apiUpload(path: string, file: File, extra: Record<string, string> = {}) {
  const form = new FormData();
  form.append('file', file);
  for (const [k, v] of Object.entries(extra)) {
    if (v != null && v !== '') form.append(k, v);
  }
  return handle(
    await fetch(`${API_BASE}${path}`, {
      method: 'POST',
      headers: authHeaders(),  // no Content-Type — browser sets multipart boundary
      body: form
    })
  );
}

/**
 * OAuth2 password login — backend expects form-encoded username/password.
 * Returns { mfa_required, mfa_setup_required, access_token?, temporary_token? }
 */
export async function login(email: string, password: string) {
  const form = new URLSearchParams({ username: email, password });
  const res = await fetch(`${API_BASE}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: form
  });
  const body = await handle(res);

  // If MFA is enabled, return temporary token; UI will redirect to MFA verification
  if (body.mfa_required) {
    return { mfa_required: true, mfa_setup_required: false, temporary_token: body.temporary_token };
  }

  // MFA is mandated (Admin -> Settings) but not yet set up on this account —
  // UI redirects to the guided QR-setup page before any access token exists.
  if (body.mfa_setup_required) {
    return { mfa_required: false, mfa_setup_required: true, temporary_token: body.temporary_token };
  }

  // Otherwise, store access token and return it
  setToken(body.access_token);
  return { mfa_required: false, mfa_setup_required: false, access_token: body.access_token };
}

/** Verify MFA code during login with temporary token. */
export async function verifyMFALogin(temporaryToken: string, code: string): Promise<string> {
  const res = await fetch(`${API_BASE}/api/auth/mfa-verify`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ temporary_token: temporaryToken, code })
  });
  const body = await handle(res);
  setToken(body.access_token);
  return body.access_token;
}

/** Begin guided forced MFA setup (mfa_setup_required from login). Returns QR + secret. */
export async function mfaSetupInit(temporaryToken: string) {
  return apiPost('/api/auth/mfa-setup-init', { temporary_token: temporaryToken });
}

/** Complete guided forced MFA setup: verify the code, enable MFA, get a real access token. */
export async function mfaSetupConfirm(temporaryToken: string, code: string): Promise<string> {
  const res = await fetch(`${API_BASE}/api/auth/mfa-setup-confirm`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ temporary_token: temporaryToken, code })
  });
  const body = await handle(res);
  setToken(body.access_token);
  return body.access_token;
}

/**
 * Stream a Server-Sent-Events POST endpoint, invoking onDelta for each token.
 * Returns metadata from the stream (e.g. session_id).
 */
export async function streamChat(
  path: string,
  data: unknown,
  onDelta: (delta: string) => void
): Promise<{ session_id?: number }> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(data)
  });
  if (!res.ok || !res.body) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(res.status, body?.detail ?? res.statusText);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let sessionId: number | undefined;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split('\n\n');
    buffer = parts.pop() ?? '';
    for (const part of parts) {
      const line = part.trim();
      if (!line.startsWith('data:')) continue;
      const payload = JSON.parse(line.slice(5).trim());
      if (payload.error) throw new Error(payload.error);
      if (payload.session_id != null) sessionId = payload.session_id;
      if (payload.delta) onDelta(payload.delta);
    }
  }
  return { session_id: sessionId };
}

/** Trigger a file download from an authenticated API endpoint. */
export async function apiDownload(path: string, fallbackFilename = 'export') {
  const res = await fetch(`${API_BASE}${path}`, { headers: authHeaders() });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(res.status, body?.detail ?? res.statusText);
  }
  const blob = await res.blob();
  const disposition = res.headers.get('Content-Disposition') ?? '';
  const match = disposition.match(/filename="?([^"]+)"?/);
  const ext = path.endsWith('.pdf') ? '.pdf' : path.endsWith('.md') ? '.md' : '';
  const filename = match?.[1] ?? `${fallbackFilename}${ext}`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.style.display = 'none';
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

// Web research: async search -> credibility score -> ingest vetted sources.
export async function researchTopic(
  query: string,
  curriculumId?: number,
  n = 6,
  onProgress?: (progress: { stage: string; message: string; pct: number }) => void
) {
  const { job_id } = await apiPost('/api/sources/research/async', {
    query,
    curriculum_id: curriculumId ?? null,
    n
  });
  return pollJob(
    job_id,
    (_status, progress) => { if (progress && onProgress) onProgress(progress); },
    2000, 600000, '/api/sources/research/job'
  );
}

// MFA
export async function setupMFA() {
  return apiPost('/api/users/me/mfa/setup', {});
}

export async function verifyMFASetup(code: string) {
  return apiPost('/api/users/me/mfa/verify', { code });
}

export async function disableMFA() {
  return apiPost('/api/users/me/mfa/disable', {});
}

// Password
export async function changePassword(currentPassword: string, newPassword: string) {
  return apiPost('/api/auth/change-password', { current_password: currentPassword, new_password: newPassword });
}

export async function requestPasswordReset(email: string) {
  return apiPost('/api/auth/password-reset-request', { email });
}

export async function confirmPasswordReset(token: string, newPassword: string) {
  return apiPost('/api/auth/password-reset-confirm', { token, new_password: newPassword });
}

// Activity logs
export async function getActivityLogs(skip = 0, limit = 100, days = 7, action?: string, userId?: number) {
  let url = `/api/admin/activity-logs?skip=${skip}&limit=${limit}&days=${days}`;
  if (action) url += `&action=${action}`;
  if (userId) url += `&user_id=${userId}`;
  return apiGet(url);
}

export async function getCurriculumLogs(
  skip = 0,
  limit = 50,
  days = 30,
  userId?: number,
  subject?: string,
  operation?: string,
  status?: string
) {
  let url = `/api/admin/curriculum-logs?skip=${skip}&limit=${limit}&days=${days}`;
  if (userId) url += `&user_id=${userId}`;
  if (subject) url += `&subject=${encodeURIComponent(subject)}`;
  if (operation) url += `&operation=${operation}`;
  if (status) url += `&status=${status}`;
  return apiGet(url);
}

// Admin operations
export async function restartBackend() {
  return apiPost('/api/admin/restart', {});
}

export async function resetUserPassword(userId: number, newPassword: string) {
  return apiPost(`/api/admin/users/${userId}/reset-password`, { new_password: newPassword });
}

/** Change any account's email (its sign-in identity). Ends that person's sessions (ADR-0040). */
export async function changeUserEmail(userId: number, email: string) {
  return apiPut(`/api/admin/users/${userId}/email`, { email });
}

export async function removeUserMFA(userId: number) {
  return apiPost(`/api/admin/users/${userId}/remove-mfa`, {});
}

export async function purgeUser(userId: number) {
  return apiDelete(`/api/admin/users/${userId}/purge`);
}

// New user popup + site banner
export async function getNewUserPopup(): Promise<{ html_content: string } | null> {
  return apiGet('/api/new-user-popup');
}
export async function suppressNewUserPopup() {
  return apiPost('/api/new-user-popup/suppress', {});
}
export async function getBanner(): Promise<{ html_content: string; version: number } | null> {
  return apiGet('/api/banner');
}
export async function dismissBanner() {
  return apiPost('/api/banner/dismiss', {});
}

export async function getAdminNewUserPopup() {
  return apiGet('/api/admin/new-user-popup');
}
export async function updateAdminNewUserPopup(body: { html_content: string; is_enabled: boolean }) {
  return apiPut('/api/admin/new-user-popup', body);
}
export async function getAdminBanner() {
  return apiGet('/api/admin/banner');
}
export async function updateAdminBanner(body: { html_content: string; is_enabled: boolean }) {
  return apiPut('/api/admin/banner', body);
}

// Security settings (MFA enforcement, admin contact)
export async function getAdminSecuritySettings() {
  return apiGet('/api/admin/security-settings');
}
export async function updateAdminSecuritySettings(body: {
  mfa_enforce_admin?: boolean;
  mfa_enforce_all?: boolean;
  admin_contact_email?: string;
}) {
  return apiPut('/api/admin/security-settings', body);
}
