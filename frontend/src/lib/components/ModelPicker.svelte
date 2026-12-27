<script lang="ts">
  // Priced, searchable model picker for one provider and lane (ADR-0015, the
  // MeetingMaster3 pattern). The list is fetched only when the admin opens the
  // picker or presses Refresh; the server caches it for a day.
  import { apiGet } from '$lib/api';

  let {
    provider,
    lane,
    value = $bindable(''),
    idBase
  }: { provider: string; lane: 'professor' | 'fast' | 'embed'; value: string; idBase: string } = $props();

  let open = $state(false);
  let loading = $state(false);
  let inv = $state<any | null>(null);
  let query = $state('');
  let showAll = $state(false);
  let loadedFor = $state('');

  async function load(refresh = false) {
    loading = true;
    try {
      inv = await apiGet(
        `/api/admin/model-router/inventory?provider=${encodeURIComponent(provider)}&lane=${lane}` +
          (refresh ? '&refresh=true' : '')
      );
      loadedFor = provider;
      // Best value is pre-selected when nothing is chosen yet.
      if (!value && inv?.suggested) value = inv.suggested;
    } catch (e: any) {
      inv = { error: e?.message ?? 'Could not load the model list', models: [], picks: [] };
    } finally {
      loading = false;
    }
  }

  function toggle() {
    open = !open;
    if (open && (loadedFor !== provider || !inv)) load();
  }

  const money = (v: number | null | undefined) => {
    if (v === null || v === undefined) return '—';
    if (v === 0) return 'free';
    if (v < 0.001) return '< $0.001';
    return v < 0.1 ? `$${v.toFixed(3)}` : `$${v.toFixed(2)}`;
  };
  const perM = (v: number | null | undefined) =>
    v === null || v === undefined ? '—' : v === 0 ? 'free' : `$${Number(v.toFixed(4))}`;
  const ctx = (n: number | null | undefined) =>
    !n ? '' : n >= 1000 ? `${Math.round(n / 1000)}k ctx` : `${n} ctx`;

  let rows = $derived(
    (inv?.models ?? []).filter((m: any) => {
      if (!showAll && !m.capable) return false;
      const q = query.trim().toLowerCase();
      return !q || m.id.toLowerCase().includes(q) || (m.name ?? '').toLowerCase().includes(q);
    })
  );
  let hiddenCount = $derived((inv?.models ?? []).filter((m: any) => !m.capable).length);
  let current = $derived((inv?.models ?? []).find((m: any) => m.id === value));
</script>

<div class="picker">
  <div class="current">
    <span class="pill mono">{value || 'none chosen'}</span>
    {#if current?.badges?.length}
      {#each current.badges as b}<span class="badge">{b}</span>{/each}
    {/if}
    {#if lane === 'embed' && value && inv?.switch_note}
      <span class="muted small">Changing it re-embeds your sources lazily{current?.estimates?.[0]?.usd ? `; about ${money(current.estimates[0].usd)} ${current.estimates[0].label} on this provider` : ''}.</span>
    {/if}
    <button type="button" class="btn btn-sm" aria-expanded={open} aria-controls={`${idBase}-panel`} onclick={toggle}>
      {open ? 'Close list' : 'Choose model…'}
    </button>
  </div>

  {#if open}
    <div class="panel" id={`${idBase}-panel`}>
      <div class="tools">
        <label class="visually-hidden" for={`${idBase}-q`}>Search models</label>
        <input id={`${idBase}-q`} class="input" placeholder="Search models…" bind:value={query} />
        <button type="button" class="btn btn-sm" onclick={() => load(true)} disabled={loading}>
          {loading ? 'Loading…' : 'Refresh'}
        </button>
      </div>

      {#if inv?.error}
        <p class="error small">Couldn't list models: {inv.error}. You can still type a model id below.</p>
      {/if}
      {#if inv?.prices_as_of}
        <p class="muted small">Bedrock prices from a table dated {inv.prices_as_of}{inv.prices_stale ? ' (may be out of date)' : ''}.</p>
      {/if}
      {#if inv?.switch_note}<p class="muted small">{inv.switch_note}</p>{/if}
      {#if inv?.usage?.length}
        <p class="muted small">Estimates assume {inv.usage.map((u: any) => `${u.label}: ${u.tokens_in.toLocaleString()} tokens in, ${u.tokens_out.toLocaleString()} out`).join('; ')}.</p>
      {/if}

      {#if loading && !inv}
        <p class="muted">Loading models…</p>
      {:else}
        <fieldset class="list">
          <legend class="visually-hidden">Models for the {lane} lane</legend>
          {#each rows as m (m.id)}
            <label class="row" class:hidden-model={!m.capable} class:chosen={m.id === value}>
              <input type="radio" name={`${idBase}-model`} value={m.id} checked={m.id === value}
                     disabled={!m.capable || m.installed === false} onchange={() => (value = m.id)} />
              <span class="main">
                <span class="name">{m.name}</span>
                {#each m.badges as b}<span class="badge">{b}</span>{/each}
                <span class="meta mono">{m.id}{m.context ? ` · ${ctx(m.context)}` : ''}{m.size_gb ? ` · ${m.size_gb} GB` : ''}</span>
                {#if !m.capable}<span class="reason">{m.reason}</span>{/if}
                {#if m.note}<span class="note">{m.note}</span>{/if}
              </span>
              <span class="price">
                {#if m.price_in !== null && m.price_in !== undefined}
                  <span>{perM(m.price_in)} in · {perM(m.price_out)} out <span class="muted">/ 1M</span></span>
                  {#each m.estimates as e}
                    <span class="muted">{money(e.usd)} {e.label}</span>
                  {/each}
                {:else}
                  <span class="muted">no price listed</span>
                {/if}
              </span>
            </label>
          {:else}
            <p class="muted small">No models match.</p>
          {/each}
        </fieldset>
        {#if hiddenCount}
          <label class="show-all">
            <input type="checkbox" bind:checked={showAll} />
            Show all ({hiddenCount} hidden as unsuitable for this lane, with the reason)
          </label>
        {/if}
        {#if inv?.picks?.length}
          <ul class="why small">
            {#each inv.picks as p}
              <li><b>{p.label}</b> — {p.model}: {p.why} <span class="muted">({p.provisional ? `provisional, from published benchmarks read ${p.measured}` : `measured ${p.measured}`}{p.source ? `; source: ${p.source}` : ''})</span></li>
            {/each}
          </ul>
        {/if}
      {/if}

      <label class="small" for={`${idBase}-custom`}>Or type any model id</label>
      <input id={`${idBase}-custom`} class="input mono" bind:value placeholder="e.g. vendor/model-name" />
    </div>
  {/if}
</div>

<style>
  .picker { display: flex; flex-direction: column; gap: 0.4rem; }
  .current { display: flex; flex-wrap: wrap; align-items: center; gap: 0.4rem; }
  .panel { border: 1px solid var(--border); border-radius: var(--radius); padding: 0.6rem; background: var(--bg-raised); display: flex; flex-direction: column; gap: 0.4rem; }
  .tools { display: flex; gap: 0.4rem; }
  .tools .input { flex: 1; }
  .list { border: 0; margin: 0; padding: 0; max-height: 22rem; overflow-y: auto; display: flex; flex-direction: column; gap: 2px; }
  .row { display: grid; grid-template-columns: auto 1fr auto; gap: 0.5rem; align-items: start; padding: 0.35rem 0.4rem; border-radius: 6px; cursor: pointer; }
  .row:hover, .row:focus-within { background: var(--bg-alt); }
  .row.chosen { outline: 1px solid var(--accent-dim); }
  .row.hidden-model { opacity: 0.6; cursor: default; }
  .main { display: flex; flex-wrap: wrap; gap: 0.3rem; align-items: baseline; }
  .name { color: var(--text-bright); }
  .meta { width: 100%; font-size: 0.75rem; color: var(--text-dim); }
  .note { width: 100%; font-size: 0.75rem; color: var(--text-dim); }
  .reason { width: 100%; font-size: 0.75rem; color: var(--warning); }
  .price { display: flex; flex-direction: column; align-items: flex-end; font-size: 0.75rem; text-align: right; }
  .badge { font-size: 0.7rem; padding: 0 0.4rem; border-radius: 999px; background: var(--accent-glow); color: var(--accent); border: 1px solid var(--accent-dim); }
  .mono { font-family: var(--mono); }
  .small { font-size: 0.8rem; }
  .why { margin: 0; padding-left: 1rem; }
  .show-all { font-size: 0.8rem; display: flex; gap: 0.4rem; align-items: center; }
  .visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
</style>
