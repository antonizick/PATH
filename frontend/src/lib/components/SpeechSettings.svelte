<script lang="ts">
  /* Admin -> Model Router -> Narration (ADR-0029). Piper is the default; a premium voice
     (OpenRouter or ElevenLabs) is off until chosen here, and says what leaves the machine. */
  import { onMount } from 'svelte';
  import { apiGet, apiPost, apiPostAudio } from '$lib/api';
  import VoiceFilter from './VoiceFilter.svelte';

  let {
    cfg = $bindable(),
    elevenlabsKey = $bindable(''),
    speechVoices,
    reloadVoices
  }: {
    cfg: Record<string, any>;
    elevenlabsKey: string;
    speechVoices: Record<string, any>;
    reloadVoices: () => void | Promise<void>;
  } = $props();

  let info = $state<Record<string, any>>({});
  let models = $state<any[]>([]);
  let modelsError = $state('');
  let elVoices = $state<any[]>([]);
  let elPicks = $state<any[]>([]);
  let elError = $state('');
  let busy = $state('');
  let note = $state('');
  let audio: HTMLAudioElement | null = null;

  const premium = $derived(cfg.provider_speech === 'openrouter' || cfg.provider_speech === 'elevenlabs');
  const selectedModel = $derived(models.find((m) => m.id === cfg.speech_model_openrouter));

  async function loadInfo() {
    try {
      info = await apiGet('/api/admin/speech/info');
    } catch (e: any) {
      note = e?.message ?? 'Could not load the voice list.';
    }
  }
  async function loadModels(refresh = false) {
    modelsError = '';
    try {
      models = (await apiGet(`/api/admin/speech/openrouter-models${refresh ? '?refresh=true' : ''}`)).models;
    } catch (e: any) {
      models = [];
      modelsError = e?.message ?? 'Could not read the voice list from OpenRouter.';
    }
  }
  async function loadElevenLabs() {
    elError = '';
    try {
      const r = await apiGet('/api/admin/speech/elevenlabs-voices');
      elVoices = r.voices;
      elPicks = r.picks ?? [];
    } catch (e: any) {
      elVoices = [];
      elError = e?.message ?? 'Could not read your ElevenLabs voices.';
    }
  }
  async function onEngine() {
    await reloadVoices();
    if (cfg.provider_speech === 'openrouter') await loadModels();
    if (cfg.provider_speech === 'elevenlabs' && cfg.elevenlabs_api_key_set) await loadElevenLabs();
  }
  async function install(name: string) {
    busy = name;
    note = '';
    try {
      await apiPost(`/api/admin/speech/piper-voices/${encodeURIComponent(name)}/install`, {});
      await loadInfo();
      await reloadVoices();
    } catch (e: any) {
      note = e?.message ?? 'Download failed.';
    } finally {
      busy = '';
    }
  }
  // The sample plays at the pace on screen, saved or not. Piper: native `length_scale`
  // (lower is faster); premium voices: `speed`, a tempo multiplier for this sample only.
  const SAMPLE_PACES = [0.75, 0.9, 1.0, 1.1, 1.25, 1.5];
  let samplePace = $state(1.0);
  async function audition(engine: string, model: string, voice: string) {
    busy = 'audition';
    note = '';
    try {
      const pace =
        engine === 'piper'
          ? { length_scale: Number(cfg.piper_length_scale ?? 0.8) }
          : { speed: Number(samplePace) };
      const blob = await apiPostAudio('/api/admin/speech/audition', { engine, model, voice, ...pace });
      audio?.pause();
      audio = new Audio(URL.createObjectURL(blob));
      await audio.play();
      await loadInfo();
    } catch (e: any) {
      note = e?.message ?? 'The sample could not be made.';
    } finally {
      busy = '';
    }
  }
  const usd = (n: number) => (n < 0.01 ? `$${n.toFixed(4)}` : `$${n.toFixed(2)}`);
  onMount(async () => {
    await loadInfo();
    if (cfg.provider_speech === 'openrouter') await loadModels();
    if (cfg.provider_speech === 'elevenlabs' && cfg.elevenlabs_api_key_set) await loadElevenLabs();
  });
</script>

<h3 class="h">Narration</h3>
<label for="speech-provider">Voice for slide decks and lessons</label>
<select id="speech-provider" class="input" bind:value={cfg.provider_speech} onchange={onEngine}>
  <option value="piper">Piper: free, private, works offline (default)</option>
  <option value="openrouter">Premium voice through OpenRouter (pay per use)</option>
  <option value="elevenlabs">ElevenLabs with your own key (pay per use)</option>
  <option value="xtts">XTTS: voice cloning, needs the XTTS service + GPU (advanced)</option>
  <option value="polly">AWS Polly: billed per character (advanced)</option>
</select>
{#if info.engine_text && info.engine_text[cfg.provider_speech]}
  <p class="muted small">{info.engine_text[cfg.provider_speech]}</p>
{/if}

<!-- Piper: always the voice of last resort, so its voice and speed are always shown. -->
<h4 class="h">Piper voice {premium ? '(used whenever the premium voice cannot speak)' : ''}</h4>
<div class="voices" role="radiogroup" aria-label="Piper voice">
  {#each info.piper?.voices ?? [] as v (v.name)}
    <div class="voice" class:sel={cfg.speech_voice_piper === v.name}>
      <label>
        <input type="radio" name="piper-voice" value={v.name} bind:group={cfg.speech_voice_piper}
               disabled={!v.installed} />
        <b>{v.language}</b> · {v.accent} <span class="muted small">({v.name}, {v.mb} MB)</span>
      </label>
      <div class="small {v.commercial ? 'muted' : 'warn-text'}">
        {v.commercial ? 'Licence' : '⚠ Licence'}: {v.licence}
      </div>
      {#if !v.installed}
        <button class="btn" disabled={busy === v.name} onclick={() => install(v.name)}>
          {busy === v.name ? 'Downloading and checking…' : 'Download'}
        </button>
      {/if}
    </div>
  {/each}
</div>
<button class="btn" disabled={busy === 'audition'}
        onclick={() => audition('piper', '', cfg.speech_voice_piper)}>Hear this voice</button>
<label for="piper-speed">Pace: {Number(cfg.piper_length_scale ?? 0.8).toFixed(2)} (lower is faster)</label>
<div class="pace">
  <span class="muted small" aria-hidden="true">Faster</span>
  <input id="piper-speed" type="range" min="0.5" max="1.5" step="0.05" bind:value={cfg.piper_length_scale}
         aria-valuetext={`${Number(cfg.piper_length_scale ?? 0.8).toFixed(2)}, ${Number(cfg.piper_length_scale ?? 0.8) < 0.8 ? 'faster' : Number(cfg.piper_length_scale ?? 0.8) > 0.8 ? 'slower' : 'default pace'}`} />
  <span class="muted small" aria-hidden="true">Slower</span>
</div>
<p class="muted small">"Hear this voice" uses the pace shown here, even before you save.</p>

{#if cfg.provider_speech === 'openrouter'}
  <h4 class="h">Premium voice through OpenRouter</h4>
  <p class="notice">{info.privacy?.openrouter}</p>
  {#if info.premium && !info.premium.openrouter_preset_ok}
    <p class="warn">The AI provider is not set to OpenRouter, so there is no OpenRouter key to use. Choose OpenRouter under "OpenRouter / OpenAI-compatible", or this voice stays off and Piper speaks.</p>
  {:else if info.premium && !info.premium.openrouter_key_set}
    <p class="warn">No OpenRouter key is saved yet. Add it under "OpenRouter / OpenAI-compatible"; until then Piper speaks.</p>
  {/if}
  {#if modelsError}<p class="warn">{modelsError} Piper speaks until this works.</p>{/if}
  <label for="or-model">Voice model (picks first, then cheapest first; only models with a zero-retention route)</label>
  <select id="or-model" class="input" bind:value={cfg.speech_model_openrouter}
          onchange={() => (cfg.speech_voice_openrouter = selectedModel?.voices?.[0] ?? '')}>
    <option value="">(none chosen)</option>
    {#each models as m (m.id)}
      <option value={m.id}>{m.name}{m.picks?.length ? ` [${m.picks.map((p: any) => p.label).join(', ')}]` : ''}: {usd(m.usd_per_1k_chars)} per 1,000 characters (about {usd(m.usd_per_deck)} a {m.deck_chars?.toLocaleString()}-character deck)</option>
    {/each}
  </select>
  <button class="btn" onclick={() => loadModels(true)}>Refresh prices</button>
  {#if selectedModel}
    {#each selectedModel.picks ?? [] as p}
      <p class="muted small"><b>{p.label}</b>: {p.why}
        {p.provisional ? ' Provisional: chosen from published listening tests, not measured by PATH.' : ''}
        {#if p.source}<span class="mono">({p.source})</span>{/if}</p>
    {/each}
    <VoiceFilter voices={selectedModel.voice_info ?? []} bind:value={cfg.speech_voice_openrouter} idBase="or-voice" />
    <label for="or-pace">Sample pace</label>
    <select id="or-pace" class="input" bind:value={samplePace}>
      {#each SAMPLE_PACES as p}<option value={p}>{p.toFixed(2).replace(/0$/, '')}x{p === 1 ? ' (natural)' : p < 1 ? ' (slower)' : ' (faster)'}</option>{/each}
    </select>
    <p class="muted small">This changes only the sample. A deck's speed is chosen when you build it (Learn mode).</p>
    <button class="btn" disabled={busy === 'audition' || !cfg.speech_voice_openrouter}
            onclick={() => audition('openrouter', cfg.speech_model_openrouter, cfg.speech_voice_openrouter)}>
      {busy === 'audition' ? 'Making a sample…' : 'Hear a sample (costs a fraction of a cent)'}
    </button>
  {/if}
{:else if cfg.provider_speech === 'elevenlabs'}
  <h4 class="h">ElevenLabs, your own key</h4>
  <p class="notice">{info.privacy?.elevenlabs}</p>
  <label for="el-key">ElevenLabs API key {cfg.elevenlabs_api_key_set ? '(saved; leave blank to keep it)' : ''}</label>
  <input id="el-key" type="password" class="input mono" autocomplete="off" bind:value={elevenlabsKey}
         placeholder={cfg.elevenlabs_api_key_set ? '••••••••' : 'paste your key'} />
  <p class="muted small">Save first, then load your voices.</p>
  <button class="btn" onclick={loadElevenLabs} disabled={!cfg.elevenlabs_api_key_set}>Load my voices</button>
  {#if elError}<p class="warn">{elError} Piper speaks until this works.</p>{/if}
  <label for="el-model">Model</label>
  <select id="el-model" class="input" bind:value={cfg.speech_model_elevenlabs}>
    {#each info.premium?.elevenlabs_models ?? [] as m}<option value={m.id}>{m.name}</option>{/each}
  </select>
  {#if elVoices.length}
    {#each elPicks as p}<p class="muted small"><b>{p.label}</b>: {p.why}</p>{/each}
    <VoiceFilter voices={elVoices} bind:value={cfg.speech_voice_elevenlabs} idBase="el-voice" />
    <label for="el-pace">Sample pace</label>
    <select id="el-pace" class="input" bind:value={samplePace}>
      {#each SAMPLE_PACES as p}<option value={p}>{p.toFixed(2).replace(/0$/, '')}x{p === 1 ? ' (natural)' : p < 1 ? ' (slower)' : ' (faster)'}</option>{/each}
    </select>
    <p class="muted small">This changes only the sample. A deck's speed is chosen when you build it (Learn mode).</p>
    <button class="btn" disabled={busy === 'audition' || !cfg.speech_voice_elevenlabs}
            onclick={() => audition('elevenlabs', cfg.speech_model_elevenlabs, cfg.speech_voice_elevenlabs)}>
      {busy === 'audition' ? 'Making a sample…' : 'Hear a sample'}
    </button>
  {/if}
{/if}

{#if premium}
  <label for="cap">Daily spending cap for the premium voice (US$; Piper speaks once it is reached)</label>
  <input id="cap" type="number" min="0" max="1000" step="0.5" class="input"
         bind:value={cfg.speech_daily_cap_usd} />
  {#if info.premium}
    <p class="muted small">
      Spent today: {info.premium.spent_today_usd === null ? 'unknown' : usd(info.premium.spent_today_usd)}.
      This cap is separate from the AI budgets. A deck's audio is made once and kept, so playing it never costs again.
    </p>
  {/if}
{/if}
{#if note}<p class="warn">{note}</p>{/if}

{#if cfg.provider_speech === 'xtts'}
  {#if (speechVoices.xtts ?? []).length}
    <select class="input" aria-label="XTTS voice" bind:value={cfg.speech_voice_xtts}>
      {#each speechVoices.xtts as v}<option value={v}>{v}</option>{/each}
    </select>
  {:else}
    <p class="warn">XTTS is not reachable at {cfg.speech?.xtts?.url ?? 'its configured URL (XTTS_BASE_URL)'}.
      Start it with <code>docker compose --profile gpu up -d</code>. Builds fall back to Piper until it is up.
      XTTS's model weights are licensed for non-commercial use only.</p>
  {/if}
{:else if cfg.provider_speech === 'polly'}
  {#if (speechVoices.polly ?? []).length}
    <select class="input" aria-label="Polly voice" bind:value={cfg.speech_voice_polly}>
      {#each speechVoices.polly as v}<option value={v}>{v}</option>{/each}
    </select>
  {:else}
    <p class="warn">Polly is unreachable or the IAM user lacks <code>polly:DescribeVoices</code> /
      <code>polly:SynthesizeSpeech</code>. Builds fall back to Piper.</p>
  {/if}
  <select class="input" aria-label="Polly engine" bind:value={cfg.polly_engine}>
    <option value="neural">neural (~$16 / 1M chars)</option>
    <option value="standard">standard (cheapest)</option>
    <option value="generative">generative (best, most expensive)</option>
    <option value="long-form">long-form</option>
  </select>
  <p class="warn small">Billed per character: roughly $0.11 per lesson, about $4.50 for a 40-lesson curriculum.</p>
{/if}

<style>
  .h { margin: 1rem 0 0.4rem; }
  .pace { display: flex; align-items: center; gap: 0.6rem; max-width: 26rem; }
  .pace input { flex: 1; }
  .voices { display: grid; gap: 0.4rem; max-height: 22rem; overflow: auto; margin-bottom: 0.5rem; }
  .voice { border: 1px solid var(--border); border-radius: 8px; padding: 0.4rem 0.6rem; }
  .voice.sel { border-color: var(--accent); }
  .notice { border-left: 3px solid var(--accent); padding: 0.4rem 0.7rem; margin: 0.4rem 0; }
  .warn-text { color: var(--warning); }
</style>
