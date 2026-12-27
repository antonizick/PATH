// Theme and Visibility Boost (Phase 13, ADR-0035).
//
// The choice lives on the user (PUT /api/users/me/prefs) and is mirrored in localStorage so
// the inline script in app.html can paint the right theme before the first frame (no flash,
// and the login page honours the last choice made on this browser).
import { browser } from '$app/environment';
import { writable, get } from 'svelte/store';
import { apiPut } from '$lib/api';

export type ThemeChoice = 'dark' | 'light' | 'system';
export interface UiPrefs { theme: ThemeChoice; boost: boolean }

const KEY = 'path-ui-prefs';
export const DEFAULT_PREFS: UiPrefs = { theme: 'dark', boost: false };

function stored(): UiPrefs {
  if (!browser) return { ...DEFAULT_PREFS };
  try {
    return normalise(JSON.parse(localStorage.getItem(KEY) ?? '{}'));
  } catch {
    return { ...DEFAULT_PREFS };
  }
}

export const prefs = writable<UiPrefs>(stored());
/** Bumps every time the effective look changes; charts read it to redraw in new colours. */
export const themeVersion = writable(0);

export function normalise(raw: unknown): UiPrefs {
  const r = (raw ?? {}) as Partial<UiPrefs>;
  return {
    theme: r.theme === 'light' || r.theme === 'system' ? r.theme : 'dark',
    boost: r.boost === true
  };
}

export function effectiveTheme(choice: ThemeChoice): 'dark' | 'light' {
  if (choice !== 'system') return choice;
  return browser && window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
}

function apply(p: UiPrefs) {
  if (!browser) return;
  const root = document.documentElement;
  root.dataset.theme = effectiveTheme(p.theme);
  root.dataset.boost = p.boost ? 'on' : 'off';
  themeVersion.update((n) => n + 1);
}

/** Apply prefs (from the server or a toggle) without saving them. */
export function setPrefs(raw: unknown) {
  const p = normalise(raw);
  prefs.set(p);
  if (browser) localStorage.setItem(KEY, JSON.stringify(p));
  apply(p);
}

/** Apply and save for the signed-in user. A failed save keeps the local choice. */
export async function savePrefs(next: UiPrefs) {
  setPrefs(next);
  try {
    await apiPut('/api/users/me/prefs', next);
  } catch {
    /* kept locally; saved on the next change */
  }
}

/** Follow the operating system while the choice is "system". */
export function watchSystemTheme() {
  if (!browser) return;
  window.matchMedia('(prefers-color-scheme: light)').addEventListener('change', () => {
    if (get(prefs).theme === 'system') apply(get(prefs));
  });
}

/** Resolved design tokens for canvas code (Chart.js cannot read `var(--x)`). */
export function chartColors() {
  const css = getComputedStyle(document.documentElement);
  const v = (name: string) => css.getPropertyValue(name).trim();
  return {
    grid: v('--chart-grid'),
    tick: v('--chart-tick'),
    accent: v('--accent'),
    accentGlow: v('--accent-glow'),
    danger: v('--danger'),
    warning: v('--warning'),
    success: v('--success'),
    docs: v('--chart-docs'),
    free: v('--chart-free')
  };
}
