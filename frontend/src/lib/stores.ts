import { writable } from 'svelte/store';
import { apiGet, clearToken, getToken, onSessionEnded, TOKEN_KEY } from './api';
import { goto } from '$app/navigation';
import { browser } from '$app/environment';

export interface User {
  id: number;
  email: string;
  display_name: string;
  role: 'admin' | 'user';
  learning_profile: Record<string, unknown>;
  ui_prefs?: Record<string, unknown>;
  storage_quota_mb: number;
  mfa_enabled: boolean;
}

export const user = writable<User | null>(null);

/** Pages a signed-out visitor may stay on; every other page sends them to /login. */
export const PUBLIC_ROUTES = ['/login', '/mfa-verify', '/mfa-setup', '/reset-password'];

onSessionEnded(() => {
  clearToken();
  user.set(null);
  if (browser && !PUBLIC_ROUTES.includes(location.pathname)) goto('/login');
});

// Track the signed-in user id so a cross-tab token swap (see watchAuthChanges
// below) can tell "still me" from "now someone else" apart.
let lastUserId: number | null = null;
user.subscribe((u) => { lastUserId = u?.id ?? null; });

/** Load the current user if a token exists. Returns null if unauthenticated. */
export async function loadUser(): Promise<User | null> {
  if (!getToken()) {
    user.set(null);
    return null;
  }
  try {
    const u = await apiGet('/api/auth/me');
    user.set(u);
    return u;
  } catch {
    clearToken();
    user.set(null);
    return null;
  }
}

export function logout() {
  clearToken();
  user.set(null);
  goto('/login');
}

/** Cross-tab guard: the auth token lives in localStorage, shared by every open
 * tab. If another tab signs into a different account (or signs out), it
 * silently overwrites that token — a tab still showing the old session would
 * otherwise keep rendering stale UI (e.g. admin tabs) while every API call it
 * makes now goes out under the new account, failing with a confusing 403.
 * `storage` only fires in *other* tabs than the one that made the change, so
 * this only reacts to a swap that happened elsewhere. Call once from the root
 * layout.
 *
 * Deliberately doesn't adopt the new token as this tab's identity (no
 * loadUser()/clearToken() here) — clearing the shared token from this tab
 * would log the *other* tab back out too, ping-ponging an alert back and
 * forth between them. Instead this tab just forgets its own session locally
 * and asks for an explicit re-login. */
export function watchAuthChanges() {
  if (!browser) return;
  window.addEventListener('storage', async (e) => {
    if (e.key !== TOKEN_KEY) return;
    const previousId = lastUserId;
    if (previousId === null) return; // wasn't signed in here — nothing to disrupt

    let newUserId: number | null = null;
    try {
      newUserId = (await apiGet('/api/auth/me')).id;
    } catch {
      newUserId = null;
    }
    if (newUserId === previousId) return; // same account, e.g. a token refresh

    user.set(null);
    alert(
      newUserId
        ? 'You signed into a different account in another tab. Please sign in again to continue here.'
        : 'Your session ended in another tab. Please sign in again.'
    );
    await goto('/login');
  });
}
