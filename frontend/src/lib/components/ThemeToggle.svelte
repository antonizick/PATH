<script lang="ts">
  import { prefs, savePrefs, type ThemeChoice } from '$lib/theme';

  // compact: header (theme only, one button that cycles); full: Settings (radio group + boost)
  let { compact = false }: { compact?: boolean } = $props();

  const choices: { value: ThemeChoice; label: string }[] = [
    { value: 'dark', label: 'Dark' },
    { value: 'light', label: 'Light' },
    { value: 'system', label: 'System' }
  ];

  function cycle() {
    const i = choices.findIndex((c) => c.value === $prefs.theme);
    savePrefs({ ...$prefs, theme: choices[(i + 1) % choices.length].value });
  }
  const current = $derived(choices.find((c) => c.value === $prefs.theme)?.label ?? 'Dark');
</script>

{#if compact}
  <button class="btn" type="button" onclick={cycle} aria-label={`Theme: ${current}. Activate to change.`}>
    <span aria-hidden="true">{$prefs.theme === 'light' ? '☀︎' : $prefs.theme === 'system' ? '◐' : '☾'}</span>
    {current}
  </button>
{:else}
  <fieldset class="theme-set">
    <legend>Theme</legend>
    {#each choices as c}
      <label class="opt">
        <input
          type="radio"
          name="theme"
          value={c.value}
          checked={$prefs.theme === c.value}
          onchange={() => savePrefs({ ...$prefs, theme: c.value })}
        />
        {c.label}
      </label>
    {/each}
    <p class="muted hint">System follows your operating system's light or dark setting.</p>
  </fieldset>
  <label class="opt boost">
    <input
      type="checkbox"
      checked={$prefs.boost}
      onchange={(e) => savePrefs({ ...$prefs, boost: e.currentTarget.checked })}
    />
    Visibility Boost
  </label>
  <p class="muted hint">Larger text, maximum contrast, stronger borders and no animation. Works with any theme.</p>
{/if}

<style>
  .btn { white-space: nowrap; }
  .theme-set { border: 1px solid var(--border); border-radius: 8px; padding: 0.6rem 0.9rem; margin: 0 0 0.9rem; }
  .theme-set legend { color: var(--text-dim); font-size: 0.82rem; padding: 0 0.3rem; }
  .opt { display: inline-flex; align-items: center; gap: 0.4rem; margin: 0 1rem 0.2rem 0; font-size: 0.95rem; color: var(--text); cursor: pointer; }
  .opt input { width: auto; }
  .boost { margin-top: 0.2rem; }
  .hint { font-size: 0.82rem; margin: 0.3rem 0 0.6rem; }
</style>
