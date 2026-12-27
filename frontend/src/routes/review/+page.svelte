<script lang="ts">
  import { onMount } from 'svelte';
  import { apiGet, apiPost } from '$lib/api';

  interface Card {
    id: number;
    curriculum_id: number;
    curriculum_title: string;
    objective: string;
    difficulty: number;
    stability: number;
    reps: number;
    lapses: number;
    interval_days: number;
    due: string;
    last_review: string | null;
    retrievability: number;
    total_reviews: number;
    total_correct: number;
    item: { question: string; choices: string[]; answer_index: number; explanation: string } | null;
  }

  interface SRSStats {
    total_cards: number;
    due_now: number;
    due_today: number;
    due_week: number;
    avg_stability: number;
    avg_difficulty: number;
    total_reviews: number;
    total_lapses: number;
    retention_rate: number;
    cards_by_curriculum: { curriculum_id: number; title: string; total: number; due: number; avg_stability: number }[];
  }

  interface ReviewResult {
    card_id: number;
    new_difficulty: number;
    new_stability: number;
    interval_days: number;
    due: string;
    correct: boolean | null;
    rating: number;
  }

  let loading = $state(true);
  let stats = $state<SRSStats | null>(null);
  let dueCards = $state<Card[]>([]);
  let allCards = $state<Card[]>([]);
  let showAll = $state(false);

  // Study session state
  let studying = $state(false);
  let currentIdx = $state(0);
  let chosen = $state<number | null>(null);
  let result = $state<ReviewResult | null>(null);
  let showExplanation = $state(false);
  let sessionResults = $state<{ correct: boolean; objective: string; interval: number }[]>([]);
  let filterCurriculum = $state<number | null>(null);
  let interleave = $state(true);

  const currentCard = $derived(studying && currentIdx < dueCards.length ? dueCards[currentIdx] : null);
  const sessionDone = $derived(studying && currentIdx >= dueCards.length);
  const sessionCorrect = $derived(sessionResults.filter(r => r.correct).length);

  async function load() {
    loading = true;
    try {
      [stats, dueCards] = await Promise.all([
        apiGet('/api/srs/stats'),
        apiGet(`/api/srs/due?limit=50&interleave=${interleave}`),
      ]);
    } finally {
      loading = false;
    }
  }

  async function loadAll() {
    allCards = await apiGet('/api/srs/cards');
    showAll = true;
  }

  function startStudy(curriculumId?: number) {
    filterCurriculum = curriculumId ?? null;
    const filtered = curriculumId
      ? dueCards.filter(c => c.curriculum_id === curriculumId)
      : dueCards;
    if (filtered.length === 0) return;
    dueCards = filtered;
    studying = true;
    currentIdx = 0;
    chosen = null;
    result = null;
    showExplanation = false;
    sessionResults = [];
  }

  async function submitAnswer() {
    if (!currentCard || chosen === null) return;
    try {
      result = await apiPost(`/api/srs/${currentCard.id}/answer`, { chosen });
      sessionResults = [...sessionResults, {
        correct: result!.correct ?? false,
        objective: currentCard.objective,
        interval: result!.interval_days,
      }];
    } catch (e: any) {
      console.error('Failed to submit answer:', e);
    }
  }

  async function submitRating(rating: number) {
    if (!currentCard) return;
    try {
      result = await apiPost(`/api/srs/${currentCard.id}/review`, { rating });
      sessionResults = [...sessionResults, {
        correct: rating >= 3,
        objective: currentCard.objective,
        interval: result!.interval_days,
      }];
    } catch (e: any) {
      console.error('Failed to submit rating:', e);
    }
  }

  function nextCard() {
    currentIdx++;
    chosen = null;
    result = null;
    showExplanation = false;
  }

  function endStudy() {
    studying = false;
    currentIdx = 0;
    sessionResults = [];
    load();
  }

  function fmtDate(iso: string): string {
    return new Date(iso).toLocaleDateString();
  }

  function fmtInterval(days: number): string {
    if (days < 1) return '<1d';
    if (days < 30) return `${days}d`;
    if (days < 365) return `${Math.round(days / 30)}mo`;
    return `${(days / 365).toFixed(1)}y`;
  }

  function retentionColor(r: number): string {
    if (r >= 0.9) return 'var(--success)';
    if (r >= 0.7) return 'var(--warning)';
    return 'var(--danger)';
  }

  onMount(load);
</script>

<h1>Spaced Review</h1>

{#if loading}
  <p class="muted">Loading…</p>

{:else if studying}
  <!-- Study session -->
  <div class="study-header">
    <span class="muted">Card {currentIdx + 1} of {dueCards.length}</span>
    <div class="study-score">
      {sessionCorrect}/{sessionResults.length} correct
    </div>
    <button class="btn" onclick={endStudy}>End session</button>
  </div>
  <div class="progress-bar">
    <div class="progress-fill" style="width: {(currentIdx / dueCards.length) * 100}%"></div>
  </div>

  {#if sessionDone}
    <div class="card session-summary">
      <h2>Session complete</h2>
      <div class="summary-stats">
        <div class="stat">
          <span class="stat-value">{sessionResults.length}</span>
          <span class="stat-label">Cards reviewed</span>
        </div>
        <div class="stat">
          <span class="stat-value">{sessionCorrect}</span>
          <span class="stat-label">Correct</span>
        </div>
        <div class="stat">
          <span class="stat-value">{sessionResults.length > 0 ? Math.round(sessionCorrect / sessionResults.length * 100) : 0}%</span>
          <span class="stat-label">Accuracy</span>
        </div>
      </div>
      {#if sessionResults.length > 0}
        <div class="result-list">
          {#each sessionResults as r}
            <div class="result-row" class:correct={r.correct} class:wrong={!r.correct}>
              <span>{r.correct ? '✓' : '✗'}</span>
              <span class="result-obj">{r.objective}</span>
              <span class="muted">next: {fmtInterval(r.interval)}</span>
            </div>
          {/each}
        </div>
      {/if}
      <button class="btn btn-primary" onclick={endStudy}>Back to overview</button>
    </div>

  {:else if currentCard}
    <div class="card study-card">
      <div class="card-meta">
        <span class="pill">{currentCard.curriculum_title}</span>
        <span class="objective">{currentCard.objective}</span>
        {#if currentCard.reps > 0}
          <span class="muted small">Stability: {currentCard.stability.toFixed(1)}d · Retrievability: {(currentCard.retrievability * 100).toFixed(0)}%</span>
        {:else}
          <span class="pill new-pill">New</span>
        {/if}
      </div>

      {#if currentCard.item}
        <div class="question">
          <p class="q-text">{currentCard.item.question}</p>
          <div class="choices">
            {#each currentCard.item.choices as choice, i}
              <button
                class="choice"
                class:selected={chosen === i && !result}
                class:correct={result && i === currentCard.item?.answer_index}
                class:wrong={result && chosen === i && i !== currentCard.item?.answer_index}
                onclick={() => { if (!result) chosen = i; }}
                disabled={result !== null}
              >
                <span class="choice-letter">{String.fromCharCode(65 + i)}</span>
                <span>{choice}</span>
              </button>
            {/each}
          </div>
          {#if !result}
            <button class="btn btn-primary" onclick={submitAnswer} disabled={chosen === null}>
              Submit answer
            </button>
          {:else}
            <div class="result-feedback" class:correct={result.correct} class:wrong={!result.correct}>
              <strong>{result.correct ? 'Correct!' : 'Incorrect'}</strong>
              <span class="muted">Next review in {fmtInterval(result.interval_days)}</span>
            </div>
            {#if currentCard.item.explanation}
              <button class="btn-link" onclick={() => showExplanation = !showExplanation}>
                {showExplanation ? 'Hide' : 'Show'} explanation
              </button>
              {#if showExplanation}
                <p class="explanation">{currentCard.item.explanation}</p>
              {/if}
            {/if}
            <button class="btn btn-primary" onclick={nextCard}>
              {currentIdx + 1 < dueCards.length ? 'Next card' : 'Finish'}
            </button>
          {/if}
        </div>
      {:else}
        <!-- No MCQ item — show self-rated review -->
        <div class="self-rate">
          <p class="q-text">Review: <strong>{currentCard.objective}</strong></p>
          <p class="muted">Rate how well you know this concept.</p>
          {#if !result}
            <div class="rating-btns">
              <button class="btn rating-btn again" onclick={() => submitRating(1)}>Again</button>
              <button class="btn rating-btn hard" onclick={() => submitRating(2)}>Hard</button>
              <button class="btn rating-btn good" onclick={() => submitRating(3)}>Good</button>
              <button class="btn rating-btn easy" onclick={() => submitRating(4)}>Easy</button>
            </div>
          {:else}
            <div class="result-feedback" class:correct={result.correct} class:wrong={!result.correct}>
              <strong>Rated: {['', 'Again', 'Hard', 'Good', 'Easy'][result.rating]}</strong>
              <span class="muted">Next review in {fmtInterval(result.interval_days)}</span>
            </div>
            <button class="btn btn-primary" onclick={nextCard}>
              {currentIdx + 1 < dueCards.length ? 'Next card' : 'Finish'}
            </button>
          {/if}
        </div>
      {/if}
    </div>
  {/if}

{:else}
  <!-- Overview -->
  {#if stats && stats.total_cards > 0}
    <div class="stat-cards">
      <div class="card stat-card">
        <span class="stat-value" style="color: {stats.due_now > 0 ? 'var(--accent)' : 'var(--text-bright)'}">{stats.due_now}</span>
        <span class="stat-label">Due now</span>
      </div>
      <div class="card stat-card">
        <span class="stat-value">{stats.due_today}</span>
        <span class="stat-label">Due today</span>
      </div>
      <div class="card stat-card">
        <span class="stat-value">{stats.due_week}</span>
        <span class="stat-label">Due this week</span>
      </div>
      <div class="card stat-card">
        <span class="stat-value">{stats.total_cards}</span>
        <span class="stat-label">Total cards</span>
      </div>
      <div class="card stat-card">
        <span class="stat-value">{stats.retention_rate}%</span>
        <span class="stat-label">Retention</span>
      </div>
      <div class="card stat-card">
        <span class="stat-value">{stats.avg_stability > 0 ? fmtInterval(Math.round(stats.avg_stability)) : '—'}</span>
        <span class="stat-label">Avg stability</span>
      </div>
    </div>

    {#if dueCards.length > 0}
      <div class="start-section">
        <button class="btn btn-primary start-btn" onclick={() => startStudy()}>
          Study {dueCards.length} due card{dueCards.length === 1 ? '' : 's'}
        </button>
        <label class="interleave-toggle">
          <input type="checkbox" bind:checked={interleave} onchange={load} />
          <span class="muted small">Interleave topics</span>
        </label>
      </div>
    {:else}
      <div class="card empty-state">
        <p>All caught up: nothing is due right now. PATH brings each topic back just before you would
          forget it, so check in tomorrow, or <a href="/tests">take a test</a> to add more topics.</p>
      </div>
    {/if}

    {#if stats.cards_by_curriculum.length > 0}
      <h2>By curriculum</h2>
      <div class="curriculum-list">
        {#each stats.cards_by_curriculum as c}
          <div class="card curriculum-row">
            <div class="curriculum-info">
              <strong>{c.title}</strong>
              <span class="muted">{c.total} cards · avg stability {fmtInterval(Math.round(c.avg_stability))}</span>
            </div>
            <div class="curriculum-actions">
              {#if c.due > 0}
                <button class="btn btn-primary" onclick={() => startStudy(c.curriculum_id)}>
                  Study {c.due} due
                </button>
              {:else}
                <span class="pill" style="background: var(--success-bg); color: var(--success)">All caught up</span>
              {/if}
            </div>
          </div>
        {/each}
      </div>
    {/if}

    <div class="all-section">
      {#if !showAll}
        <button class="btn" onclick={loadAll}>Show all cards</button>
      {:else}
        <h2>All cards ({allCards.length})</h2>
        <div class="all-cards">
          {#each allCards as card}
            <div class="card card-row">
              <div class="card-row-info">
                <strong class="card-obj">{card.objective}</strong>
                <span class="muted small">{card.curriculum_title}</span>
              </div>
              <div class="card-row-stats">
                <span class="muted small">{card.reps} reviews</span>
                <span class="muted small">stability: {card.stability.toFixed(1)}d</span>
                <span class="muted small" style="color: {retentionColor(card.retrievability)}">
                  R: {(card.retrievability * 100).toFixed(0)}%
                </span>
                <span class="muted small">
                  {new Date(card.due) <= new Date() ? 'DUE' : `due ${fmtDate(card.due)}`}
                </span>
              </div>
            </div>
          {/each}
        </div>
      {/if}
    </div>

  {:else}
    <div class="card empty-state">
      <h2>No review cards yet</h2>
      <p class="muted">Take a test to start building your spaced repetition deck. Each objective you're tested on becomes a review card that's scheduled using the FSRS algorithm.</p>
      <a href="/tests" class="btn btn-primary">Take a test</a>
    </div>
  {/if}
{/if}

<style>
  .stat-cards { display: grid; grid-template-columns: repeat(6, 1fr); gap: 0.8rem; margin: 1.5rem 0; }
  .stat-card { text-align: center; padding: 1rem 0.8rem; display: flex; flex-direction: column; gap: 0.3rem; }
  .stat-value { font-family: var(--serif); font-size: 1.8rem; color: var(--text-bright); }
  .stat-label { font-size: 0.78rem; color: var(--text-dim); text-transform: uppercase; letter-spacing: 0.5px; }

  .start-section { margin: 1rem 0 2rem; }
  .start-btn { font-size: 1.1rem; padding: 0.8rem 2rem; }
  .interleave-toggle { display: flex; align-items: center; gap: 0.4rem; cursor: pointer; }
  .interleave-toggle input { accent-color: var(--accent); }

  .empty-state { text-align: center; padding: 3rem 2rem; }
  .empty-state h2 { margin-top: 0; }

  .curriculum-list { display: flex; flex-direction: column; gap: 0.5rem; margin-bottom: 2rem; }
  .curriculum-row { display: flex; justify-content: space-between; align-items: center; gap: 1rem; }
  .curriculum-info { display: flex; flex-direction: column; gap: 0.2rem; }
  .curriculum-actions { flex-shrink: 0; }

  .all-section { margin-top: 2rem; }
  .all-cards { display: flex; flex-direction: column; gap: 0.4rem; }
  .card-row { display: flex; justify-content: space-between; align-items: center; gap: 1rem; padding: 0.6rem 1rem; }
  .card-row-info { display: flex; flex-direction: column; gap: 0.1rem; min-width: 0; }
  .card-obj { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .card-row-stats { display: flex; gap: 0.8rem; flex-shrink: 0; align-items: center; }

  /* Study session */
  .study-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem; }
  .study-score { font-family: var(--mono); font-size: 0.9rem; }
  .progress-bar { height: 4px; background: var(--border); border-radius: 2px; overflow: hidden; margin-bottom: 1.5rem; }
  .progress-fill { height: 100%; background: var(--accent); border-radius: 2px; transition: width 0.3s ease; }

  .study-card { max-width: 640px; margin: 0 auto; padding: 1.5rem; }
  .card-meta { display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center; margin-bottom: 1rem; }
  .objective { font-weight: 600; }
  .new-pill { background: var(--accent-glow); color: var(--accent); }

  .question { display: flex; flex-direction: column; gap: 0.8rem; }
  .q-text { font-size: 1.05rem; line-height: 1.5; margin: 0; }

  .choices { display: flex; flex-direction: column; gap: 0.4rem; }
  .choice {
    display: flex; align-items: flex-start; gap: 0.7rem;
    padding: 0.7rem 1rem; border: 1px solid var(--border); border-radius: 8px;
    background: var(--bg-card); color: var(--text); font: inherit; font-size: 0.95rem;
    cursor: pointer; text-align: left; transition: border-color 0.15s, background 0.15s;
  }
  .choice:hover:not(:disabled) { border-color: var(--accent-dim); }
  .choice.selected { border-color: var(--accent); background: var(--tint); }
  .choice.correct { border-color: var(--success); background: var(--success-bg); }
  .choice.wrong { border-color: var(--danger); background: var(--danger-tint); }
  .choice:disabled { cursor: default; }
  .choice-letter { font-weight: 700; color: var(--text-dim); min-width: 1.2rem; }

  .result-feedback {
    display: flex; justify-content: space-between; align-items: center;
    padding: 0.7rem 1rem; border-radius: 8px; font-size: 0.95rem;
  }
  .result-feedback.correct { background: var(--success-bg); color: var(--success); }
  .result-feedback.wrong { background: var(--danger-tint); color: var(--danger); }

  .btn-link { background: none; border: none; color: var(--accent); cursor: pointer; font: inherit; font-size: 0.9rem; padding: 0; }
  .btn-link:hover { text-decoration: underline; }
  .explanation { color: var(--text-dim); font-size: 0.9rem; line-height: 1.5; margin: 0; padding: 0.5rem 0; }

  .self-rate { display: flex; flex-direction: column; gap: 0.8rem; }
  .rating-btns { display: grid; grid-template-columns: repeat(4, 1fr); gap: 0.5rem; }
  .rating-btn { font-size: 0.95rem; padding: 0.7rem; }
  .rating-btn.again { border-color: var(--danger); color: var(--danger); }
  .rating-btn.again:hover { background: var(--danger-tint); }
  .rating-btn.hard { border-color: var(--warning); color: var(--warning); }
  .rating-btn.hard:hover { background: var(--warning-tint); }
  .rating-btn.good { border-color: var(--success); color: var(--success); }
  .rating-btn.good:hover { background: var(--success-bg); }
  .rating-btn.easy { border-color: var(--accent); color: var(--accent); }
  .rating-btn.easy:hover { background: var(--tint); }

  /* Session summary */
  .session-summary { max-width: 640px; margin: 0 auto; padding: 1.5rem; }
  .summary-stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 1rem; margin: 1rem 0; }
  .stat { text-align: center; display: flex; flex-direction: column; gap: 0.2rem; }
  .result-list { display: flex; flex-direction: column; gap: 0.3rem; margin-bottom: 1rem; }
  .result-row { display: flex; gap: 0.6rem; align-items: center; font-size: 0.9rem; padding: 0.3rem 0; }
  .result-row.correct { color: var(--success); }
  .result-row.wrong { color: var(--danger); }
  .result-obj { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text); }

  @media (max-width: 900px) { .stat-cards { grid-template-columns: repeat(3, 1fr); } }
  @media (max-width: 720px) {
    .stat-cards { grid-template-columns: repeat(2, 1fr); }
    .card-row { flex-direction: column; align-items: flex-start; }
    .card-row-stats { flex-wrap: wrap; }
    .rating-btns { grid-template-columns: repeat(2, 1fr); }
  }
</style>
