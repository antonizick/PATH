<script lang="ts">
  /* Premium voice chooser with filters (Phase 16b, ADR-0041). The list can run to hundreds
     of voices, so it narrows by gender, accent and language, offers the recommended
     shortlist first, and keeps every voice reachable. Filtering is client-side; nothing
     here is saved. Voices a vendor does not label stay behind a toggle, never deleted. */
  type Voice = { id: string; name?: string; gender: string; accent: string; language: string; recommended?: boolean };

  let {
    voices,
    value = $bindable(''),
    idBase,
    unit = 'voices'
  }: { voices: Voice[]; value: string; idBase: string; unit?: string } = $props();

  const labelled = (v: Voice) => v.gender !== 'unspecified' || !!v.accent;
  const hasLabelled = $derived(voices.some(labelled));
  const isEn = (v: Voice) => v.language === '' || v.language.toLowerCase().startsWith('en');
  const languages = $derived([...new Set(voices.map((v) => v.language).filter(Boolean))].sort());
  const hasEnglish = $derived(voices.some((v) => v.language.toLowerCase().startsWith('en')));

  let gender = $state('any');
  let accent = $state('any');
  let language = $state('');
  let showUnlabelled = $state(false);
  let initFor = '';

  // Reset the filters whenever the voice list itself changes (another model).
  $effect(() => {
    const key = voices.map((v) => v.id).join('|');
    if (key === initFor) return;
    initFor = key;
    gender = 'any';
    accent = 'any';
    showUnlabelled = !hasLabelled;
    language = hasEnglish && languages.length > 1 ? 'en' : 'any';
  });

  const langOk = (v: Voice) =>
    language === 'any' || v.language === '' || (language === 'en' ? isEn(v) : v.language === language);
  const base = $derived(voices.filter((v) => langOk(v) && (showUnlabelled || labelled(v))));
  const byGender = $derived(base.filter((v) => gender === 'any' || v.gender === gender));
  const accents = $derived(
    [...byGender.reduce((m, v) => (v.accent ? m.set(v.accent, (m.get(v.accent) ?? 0) + 1) : m), new Map<string, number>())]
      .sort((a, b) => a[0].localeCompare(b[0]))
  );
  const shown = $derived(byGender.filter((v) => accent === 'any' || v.accent === accent));
  const hiddenUnlabelled = $derived(voices.filter((v) => langOk(v) && !labelled(v)).length);
  const shortlist = $derived(voices.filter((v) => v.recommended));
  const describe = (v: Voice) =>
    [v.gender !== 'unspecified' ? v.gender : '', v.accent, v.language].filter(Boolean).join(', ') || 'Not labelled';
  const nameOf = (v: Voice) => v.name ?? v.id;
</script>

{#if shortlist.length}
  <div class="short">
    <b id={`${idBase}-rec`}>Recommended</b>
    <div role="group" aria-labelledby={`${idBase}-rec`} class="chips">
      {#each shortlist as v (v.id)}
        <button type="button" class="chip" class:sel={v.id === value} aria-pressed={v.id === value}
                onclick={() => (value = v.id)}>{nameOf(v)} <span class="muted small">{describe(v)}</span></button>
      {/each}
    </div>
  </div>
{/if}

<div class="filters">
  <div>
    <label for={`${idBase}-gender`}>Gender</label>
    <select id={`${idBase}-gender`} class="input" bind:value={gender} onchange={() => (accent = 'any')}>
      <option value="any">Any</option>
      <option value="female">Female</option>
      <option value="male">Male</option>
    </select>
  </div>
  <div>
    <label for={`${idBase}-accent`}>Accent</label>
    <select id={`${idBase}-accent`} class="input" bind:value={accent}>
      <option value="any">Any</option>
      {#each accents as [a, n]}<option value={a}>{a} ({n})</option>{/each}
    </select>
  </div>
  {#if languages.length > 1}
    <div>
      <label for={`${idBase}-lang`}>Language</label>
      <select id={`${idBase}-lang`} class="input" bind:value={language} onchange={() => (accent = 'any')}>
        <option value="any">Any</option>
        {#if hasEnglish}<option value="en">English (all variants)</option>{/if}
        {#each languages as l}<option value={l}>{l}</option>{/each}
      </select>
    </div>
  {/if}
</div>
{#if hasLabelled && (hiddenUnlabelled > 0 || showUnlabelled)}
  <label class="small tog">
    <input type="checkbox" bind:checked={showUnlabelled} />
    Show voices without labels ({hiddenUnlabelled})
  </label>
{/if}
<p class="muted small" role="status" aria-live="polite" id={`${idBase}-count`}>
  Showing {shown.length} of {voices.length} {unit}
</p>
<label for={`${idBase}-list`}>Voice</label>
<select id={`${idBase}-list`} class="input" size={Math.min(Math.max(shown.length, 2), 8)} bind:value
        aria-describedby={`${idBase}-count`}>
  {#each shown as v (v.id)}<option value={v.id}>{nameOf(v)}: {describe(v)}</option>{/each}
</select>

<style>
  .filters { display: flex; flex-wrap: wrap; gap: 0.6rem; margin: 0.4rem 0; }
  .short { margin: 0.4rem 0; }
  .chips { display: flex; flex-wrap: wrap; gap: 0.3rem; margin-top: 0.2rem; }
  .chip { border: 1px solid var(--border); border-radius: 999px; padding: 0.15rem 0.6rem; background: var(--bg-raised); color: var(--text); cursor: pointer; }
  .chip.sel { border-color: var(--accent); }
  .tog { display: flex; gap: 0.4rem; align-items: center; }
  .small { font-size: 0.8rem; }
</style>
