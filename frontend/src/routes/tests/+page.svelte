<script lang="ts">
  import { dialog } from '$lib/dom';
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { apiGet, apiPost, apiUpload, apiDownload, pollJob } from '$lib/api';
  import { renderMarkdown } from '$lib/markdown';
  import { curriculumGroups } from '$lib/curricula';

  let curricula = $state<any[]>([]);
  let waiting = $state<any[]>([]); // tests made but not taken yet (the demo course seeds one)
  const curriculumOpts = $derived(curriculumGroups(curricula));
  let sources = $state<any[]>([]);
  let view = $state<'config' | 'taking' | 'result'>('config');
  let mode = $state<'standard' | 'doc_rag' | 'csv'>('standard');

  // standard mode
  let curriculumId = $state<number | null>(null);
  let topic = $state('');
  let topicMode = $state<'text' | 'select'>('text');
  let curriculumStructure = $state<any>(null);
  let bloom = $state('understand');
  let count = $state(25);
  let kind = $state<'mcq' | 'short_answer' | 'essay'>('mcq');

  // doc_rag mode
  let sourceId = $state<number | null>(null);
  let docRagTopic = $state('');
  let docRagBloom = $state('understand');
  let docRagCount = $state(10);
  let docRagChoices = $state(4);

  // csv mode
  let csvMode = $state<'distractors' | 'full_suite'>('distractors');
  let csvFile = $state<File | null>(null);
  let csvPreview = $state<any[] | null>(null);
  let csvTopic = $state('');
  let numDistractors = $state(3);
  let numChoices = $state(4);
  let numExtra = $state(0);
  let csvUseAll = $state(true);
  let csvNumQuestions = $state(10);
  let csvDragging = $state(false);

  let generating = $state(false);
  let error = $state('');
  let genProgress = $state<{ stage: string; message: string; pct: number } | null>(null);

  // active test
  let test = $state<any | null>(null);
  let answers = $state<Record<number, number>>({});
  let textAnswers = $state<Record<number, string>>({});
  let result = $state<any | null>(null);
  let submitting = $state(false);

  // export options
  let exportVariant = $state<'blank' | 'answered'>('blank');
  let exportAnswerKey = $state(true);

  // test actions (retake / scramble / regenerate)
  let actionModal = $state<'retake' | 'scramble' | 'regenerate' | null>(null);
  let actionLoading = $state(false);
  let regenProgress = $state<{ stage: string; message: string; pct: number } | null>(null);

  const bloomLevels = ['remember', 'understand', 'apply', 'analyze', 'evaluate', 'create'];
  const bloomDescriptions: Record<string, string> = {
    remember: 'Recall facts and basic concepts (definitions, facts, names)',
    understand: 'Explain ideas or concepts (summarize, classify, explain)',
    apply: 'Use information in new situations (solve, demonstrate, construct)',
    analyze: 'Draw connections among ideas (distinguish, compare, organize)',
    evaluate: 'Justify a stand or decision (critique, judge, recommend)',
    create: 'Produce new or original work (design, hypothesize, invent)'
  };

  interface TopicOption {
    label: string;
    value: string;
    indent: boolean;
  }

  const topicOptions = $derived.by(() => {
    if (!curriculumStructure?.modules) return [];
    const opts: TopicOption[] = [];
    for (const mod of curriculumStructure.modules) {
      opts.push({ label: mod.title, value: mod.title, indent: false });
      for (const lesson of mod.lessons ?? []) {
        opts.push({ label: lesson.title, value: `${mod.title}: ${lesson.title}`, indent: true });
      }
    }
    return opts;
  });

  async function loadCurriculumStructure(id: number | null) {
    if (!id) { curriculumStructure = null; return; }
    try {
      const c = await apiGet(`/api/curricula/${id}`);
      curriculumStructure = c.structure;
      if (!c.structure?.modules?.length) topicMode = 'text';
    } catch { curriculumStructure = null; }
  }

  onMount(async () => {
    curricula = await apiGet('/api/curricula');
    sources = await apiGet('/api/sources');
    try {
      waiting = (await apiGet('/api/tests')).filter((t: any) => !t.completed && !t.suppressed);
    } catch { waiting = []; }
    const id = $page.url.searchParams.get('id');
    if (id) loadTest(Number(id));
  });

  async function loadTest(id: number) {
    test = await apiGet(`/api/tests/${id}`);
    answers = {};
    textAnswers = {};
    if (test.completed) {
      if (test.kind === 'mcq') {
        const detail = test.items.map((item: any, idx: number) => {
          const chosen = test.responses?.[String(idx)] ?? null;
          const is_correct = chosen === item.answer_index;
          return {
            index: idx, question: item.question, chosen,
            answer_index: item.answer_index, correct: is_correct,
            explanation: item.explanation ?? '',
          };
        });
        const correct = detail.filter((d: any) => d.correct).length;
        result = {
          id: test.id, score: test.score, correct,
          total: test.items.length, detail,
          performance_vector: test.performance_vector ?? {},
        };
      } else {
        // Grading feedback isn't persisted; reconstruct question/response/model answer
        const detail = test.items.map((item: any, idx: number) => ({
          index: idx, question: item.question,
          response: test.responses?.[String(idx)] ?? '',
          model_answer: item.model_answer ?? '',
        }));
        result = {
          id: test.id, score: test.score, correct: null,
          total: test.items.length, detail,
          performance_vector: test.performance_vector ?? {},
        };
      }
      view = 'result';
    } else {
      result = null;
      view = 'taking';
    }
  }

  async function generateStandard() {
    error = '';
    generating = true;
    genProgress = null;
    try {
      const jobRes = await apiPost('/api/tests/generate/async', {
        curriculum_id: curriculumId,
        topic,
        bloom_level: bloom,
        num_questions: count,
        kind
      });
      const res = await pollJob(
        jobRes.job_id,
        (_status, progress) => { if (progress) genProgress = progress; },
        1500, 3600000, '/api/tests/job'
      );
      test = res;
      answers = {};
      textAnswers = {};
      result = null;
      view = 'taking';
    } catch (e) {
      error = e instanceof Error ? e.message : 'Generation failed';
    } finally {
      generating = false;
      genProgress = null;
    }
  }

  async function generateFromSource() {
    error = '';
    generating = true;
    genProgress = null;
    try {
      const jobRes = await apiPost('/api/tests/generate-from-source/async', {
        source_id: sourceId,
        topic: docRagTopic,
        bloom_level: docRagBloom,
        num_questions: docRagCount,
        num_choices: docRagChoices
      });
      const res = await pollJob(
        jobRes.job_id,
        (_status, progress) => { if (progress) genProgress = progress; },
        1500, 3600000, '/api/tests/job'
      );
      test = res;
      answers = {};
      textAnswers = {};
      result = null;
      view = 'taking';
    } catch (e) {
      error = e instanceof Error ? e.message : 'Generation failed';
    } finally {
      generating = false;
      genProgress = null;
    }
  }

  async function previewCSV() {
    if (!csvFile) return;
    error = '';
    try {
      const preview = await apiUpload('/api/tests/csv-preview', csvFile);
      csvPreview = preview.pairs;
    } catch (e) {
      error = e instanceof Error ? e.message : 'Preview failed';
    }
  }

  function handleCsvFilesSelected(files: FileList | null) {
    if (!files || files.length === 0) return;
    csvFile = files[0];
    csvPreview = null;
    previewCSV();
  }

  async function generateFromCSV() {
    if (!csvFile) {
      error = 'Please select a CSV file';
      return;
    }
    error = '';
    generating = true;
    genProgress = null;
    try {
      const jobRes = await apiUpload('/api/tests/generate-from-csv/async', csvFile, {
        mode: csvMode,
        num_distractors: String(numDistractors),
        num_choices: String(numChoices),
        num_extra_questions: String(numExtra),
        num_questions: csvUseAll ? '0' : String(csvNumQuestions),
        topic: csvTopic
      });
      const res = await pollJob(
        jobRes.job_id,
        (_status, progress) => { if (progress) genProgress = progress; },
        1500, 3600000, '/api/tests/job'
      );
      test = res;
      answers = {};
      textAnswers = {};
      result = null;
      view = 'taking';
    } catch (e) {
      error = e instanceof Error ? e.message : 'Generation failed';
    } finally {
      generating = false;
      genProgress = null;
    }
  }

  async function submit() {
    submitting = true;
    try {
      let responses: Record<string, number | string>;
      if (test.kind === 'mcq') {
        responses = {};
        for (const [k, v] of Object.entries(answers)) responses[k] = v;
      } else {
        responses = {};
        for (const [k, v] of Object.entries(textAnswers)) responses[k] = v;
      }
      result = await apiPost(`/api/tests/${test.id}/submit`, { responses });
      view = 'result';
    } finally {
      submitting = false;
    }
  }

  const masteryEntries = (pv: any): [string, any][] => Object.entries(pv);

  const allAnswered = $derived(
    test && (
      test.kind === 'mcq'
        ? Object.keys(answers).length === test.items.length
        : Object.values(textAnswers).filter(v => v.trim()).length === test.items.length
    )
  );
  const embeddedSources = $derived(sources.filter(s => s.status === 'embedded'));
  const canRegenerate = $derived(
    test?.generation_params && test.generation_params.mode !== 'csv'
  );

  async function performRetake() {
    actionModal = null;
    actionLoading = true;
    error = '';
    try {
      const newTest = await apiPost(`/api/tests/${test.id}/retake`, {});
      test = newTest;
      answers = {};
      textAnswers = {};
      result = null;
      view = 'taking';
    } catch (e) {
      error = e instanceof Error ? e.message : 'Retake failed';
    } finally {
      actionLoading = false;
    }
  }

  async function performScramble() {
    actionModal = null;
    actionLoading = true;
    error = '';
    try {
      const newTest = await apiPost(`/api/tests/${test.id}/scramble`, {});
      test = newTest;
      answers = {};
      textAnswers = {};
      result = null;
      view = 'taking';
    } catch (e) {
      error = e instanceof Error ? e.message : 'Scramble failed';
    } finally {
      actionLoading = false;
    }
  }

  async function performRegenerate() {
    actionModal = null;
    actionLoading = true;
    regenProgress = null;
    error = '';
    try {
      const jobRes = await apiPost(`/api/tests/${test.id}/regenerate/async`, {});
      const res = await pollJob(
        jobRes.job_id,
        (_status, progress) => { if (progress) regenProgress = progress; },
        1500, 3600000, '/api/tests/job'
      );
      test = res;
      answers = {};
      result = null;
      view = 'taking';
    } catch (e) {
      error = e instanceof Error ? e.message : 'Regeneration failed';
    } finally {
      actionLoading = false;
      regenProgress = null;
    }
  }
</script>

<h1>Adaptive Testing</h1>

{#if view === 'config'}
  {#if waiting.length}
    <div class="card waiting">
      <h2>Ready to take</h2>
      {#each waiting as t}
        <button class="btn waiting-row" onclick={() => loadTest(t.id)}>
          <span>{t.title || t.topic}</span>
          <span class="muted small">{t.items?.length ?? 0} questions</span>
        </button>
      {/each}
    </div>
  {:else if curricula.length === 0 && sources.length === 0}
    <div class="card waiting">
      <p><b>Tests turn what you read into what you remember:</b> answering a question strengthens a memory
        more than reading it again, and every topic you are tested on joins your Review schedule.</p>
      <p class="muted small">Type any topic below, or first <a href="/designer">design a curriculum</a> or
        <a href="/sources">add a source</a> so the questions come from your own material.</p>
    </div>
  {/if}
  <div class="tabs">
    <button class="tab" class:on={mode === 'standard'} onclick={() => mode = 'standard'}>Standard</button>
    <button class="tab" class:on={mode === 'doc_rag'} onclick={() => mode = 'doc_rag'}>Document RAG</button>
    <button class="tab" class:on={mode === 'csv'} onclick={() => mode = 'csv'}>CSV Import</button>
  </div>

  {#if mode === 'standard'}
    <div class="card cfg">
      <div class="kind-tabs">
        <button class="kind-tab" class:on={kind === 'mcq'} onclick={() => kind = 'mcq'}>Multiple Choice</button>
        <button class="kind-tab" class:on={kind === 'short_answer'} onclick={() => kind = 'short_answer'}>Short Answer</button>
        <button class="kind-tab" class:on={kind === 'essay'} onclick={() => kind = 'essay'}>Essay</button>
      </div>
      <p class="muted">{kind === 'mcq' ? 'Auto-generate a multiple-choice test. Grading is instant and explained.'
        : kind === 'short_answer' ? 'Generate short-answer questions. LLM-graded against model answers.'
        : 'Generate essay prompts with rubric-based grading.'} Results feed your mastery profile.</p>
      <label for="c">Curriculum (optional)</label>
      <select id="c" class="input" bind:value={curriculumId} onchange={() => { loadCurriculumStructure(curriculumId); topic = ''; }}>
        <option value={null}>None — freeform topic</option>
        <optgroup label="Recent">
          {#each curriculumOpts.recent as c}<option value={c.id}>{c.title}</option>{/each}
        </optgroup>
        <optgroup label="All curriculums (A–Z)">
          {#each curriculumOpts.all as c}<option value={c.id}>{c.title}</option>{/each}
        </optgroup>
      </select>
      <label for="t">Topic</label>
      {#if curriculumId && topicOptions.length > 0}
        <div class="topic-toggle">
          <button class="topic-btn" class:on={topicMode === 'select'} onclick={() => topicMode = 'select'}>From curriculum</button>
          <button class="topic-btn" class:on={topicMode === 'text'} onclick={() => topicMode = 'text'}>Free text</button>
        </div>
      {/if}
      {#if topicMode === 'select' && curriculumId && topicOptions.length > 0}
        <select id="t" class="input" bind:value={topic}>
          <option value="">— select a module or lesson —</option>
          <option value="__ALL__">All curriculum material</option>
          {#each topicOptions as opt}
            <option value={opt.value} class:indent={opt.indent}>{opt.indent ? '  └ ' : ''}{opt.label}</option>
          {/each}
        </select>
      {:else}
        <input id="t" class="input" bind:value={topic} placeholder="e.g. TCP/IP fundamentals, eigenvalues" />
      {/if}
      <div class="grid2">
        <div>
          <label for="b">Bloom's level</label>
          <select id="b" class="input" bind:value={bloom}>
            {#each bloomLevels as l}<option value={l}>{l}</option>{/each}
          </select>
          <div class="tooltip">{bloomDescriptions[bloom]}</div>
        </div>
        <div>
          <label for="n">Questions</label>
          <input id="n" class="input" type="number" min="1" max="1000" bind:value={count} />
        </div>
      </div>
      {#if error}<p class="error">{error}</p>{/if}
      {#if generating && genProgress}
        <div class="gen-progress">
          <div class="progress-bar"><div class="progress-fill" style="width: {genProgress.pct}%"></div></div>
          <span class="muted small">{genProgress.message}</span>
        </div>
      {/if}
      <button class="btn btn-primary" onclick={generateStandard} disabled={generating || !topic.trim()}>
        {generating ? 'Generating…' : 'Generate test'}
      </button>
    </div>
  {/if}

  {#if mode === 'doc_rag'}
    <div class="card cfg">
      <p class="muted">Select an embedded document to generate grounded questions from its content.</p>
      <label for="src">Document source</label>
      <select id="src" class="input" bind:value={sourceId}>
        <option value={null}>— select a source —</option>
        {#each embeddedSources as s}<option value={s.id}>{s.title}</option>{/each}
      </select>
      <label for="dt">Topic focus (optional)</label>
      <input id="dt" class="input" bind:value={docRagTopic} placeholder="Leave empty to cover whole document" />
      <div class="grid2">
        <div>
          <label for="db">Bloom's level</label>
          <select id="db" class="input" bind:value={docRagBloom}>
            {#each bloomLevels as l}<option value={l}>{l}</option>{/each}
          </select>
          <div class="tooltip">{bloomDescriptions[docRagBloom]}</div>
        </div>
        <div>
          <label for="dn">Questions</label>
          <input id="dn" class="input" type="number" min="1" max="50" bind:value={docRagCount} />
        </div>
      </div>
      <label for="dch">Answer choices</label>
      <input id="dch" class="input" type="number" min="2" max="8" bind:value={docRagChoices} />
      {#if error}<p class="error">{error}</p>{/if}
      {#if generating && genProgress}
        <div class="gen-progress">
          <div class="progress-bar"><div class="progress-fill" style="width: {genProgress.pct}%"></div></div>
          <span class="muted small">{genProgress.message}</span>
        </div>
      {/if}
      <button class="btn btn-primary" onclick={generateFromSource} disabled={generating || !sourceId}>
        {generating ? 'Generating…' : 'Generate from document'}
      </button>
    </div>
  {/if}

  {#if mode === 'csv'}
    <div class="card cfg">
      <p class="muted">Upload a CSV with questions and answers to generate a test.</p>
      <div class="csv-tabs">
        <button class="csv-tab" class:on={csvMode === 'distractors'} onclick={() => csvMode = 'distractors'}>Generate Distractors</button>
        <button class="csv-tab" class:on={csvMode === 'full_suite'} onclick={() => csvMode = 'full_suite'}>Full Suite</button>
      </div>
      <label for="csvfile">CSV File (comma or tab delimited)</label>
      <div class="drop-zone" role="button" tabindex="0"
        ondragover={(e) => { e.preventDefault(); csvDragging = true; }}
        ondragleave={() => csvDragging = false}
        ondrop={(e) => { e.preventDefault(); csvDragging = false; handleCsvFilesSelected(e.dataTransfer?.files ?? null); }}
        class:dragging={csvDragging}>
        <input id="csvfile" type="file" accept=".csv,.tsv,.txt" style="display: none" onchange={(e) => handleCsvFilesSelected((e.target as HTMLInputElement).files)} />
        {#if csvFile}
          <p><strong>{csvFile.name}</strong></p>
          <p class="muted small">({csvFile.size} bytes)</p>
        {:else}
          <p>Drag & drop CSV file here or click to browse</p>
        {/if}
      </div>
      {#if csvPreview}
        <div class="preview-table">
          <p class="muted small">Preview ({csvPreview.length} rows)</p>
          {#each csvPreview.slice(0, 5) as row, i}
            <div class="preview-row">
              <p><strong>{i + 1}. {row.question}</strong></p>
              <p class="answer">Answer: {row.answer}</p>
            </div>
          {/each}
          {#if csvPreview.length > 5}<p class="muted small">… and {csvPreview.length - 5} more</p>{/if}
        </div>
      {/if}
      <span class="field-label">Questions to use{#if csvPreview}&nbsp;<span class="muted small">({csvPreview.length} in file)</span>{/if}</span>
      <div class="export-options csv-count">
        <label class="export-opt">
          <input type="radio" name="csv-count" checked={csvUseAll} onchange={() => (csvUseAll = true)} />
          All questions
        </label>
        <label class="export-opt">
          <input type="radio" name="csv-count" checked={!csvUseAll} onchange={() => (csvUseAll = false)} />
          Random sample of
        </label>
        {#if !csvUseAll}
          <input class="input count-input" type="number" min="1" max={csvPreview?.length ?? 999}
            bind:value={csvNumQuestions} />
        {/if}
      </div>
      <p class="muted small">Question order is always randomized.</p>
      <label for="ct">Topic (optional)</label>
      <input id="ct" class="input" bind:value={csvTopic} placeholder="Used for test title" />
      {#if csvMode === 'distractors'}
        <label for="dis">Wrong answers per question</label>
        <input id="dis" class="input" type="number" min="1" max="7" bind:value={numDistractors} />
      {/if}
      {#if csvMode === 'full_suite'}
        <label for="cho">Total answer choices</label>
        <input id="cho" class="input" type="number" min="2" max="8" bind:value={numChoices} />
        <label for="ext">Extra questions to generate</label>
        <input id="ext" class="input" type="number" min="0" max="20" bind:value={numExtra} />
      {/if}
      {#if error}<p class="error">{error}</p>{/if}
      {#if generating && genProgress}
        <div class="gen-progress">
          <div class="progress-bar"><div class="progress-fill" style="width: {genProgress.pct}%"></div></div>
          <span class="muted small">{genProgress.message}</span>
        </div>
      {/if}
      <button class="btn btn-primary" onclick={generateFromCSV} disabled={generating || !csvFile}>
        {generating ? 'Generating…' : 'Generate test'}
      </button>
    </div>
  {/if}
{/if}

{#if view === 'taking' && test}
  <div class="card">
    <h2>{test.title}</h2>
    {#if test.kind === 'mcq'}
      <p class="muted">{test.items.length} questions · select one answer each</p>
      {#each test.items as item, i}
        <div class="q">
          <p class="qtext"><strong>{i + 1}.</strong> {item.question}</p>
          {#each item.choices as choice, ci}
            <label class="choice" class:sel={answers[i] === ci}>
              <input type="radio" name={`q${i}`} value={ci} checked={answers[i] === ci}
                onchange={() => (answers = { ...answers, [i]: ci })} />
              <span>{choice}</span>
            </label>
          {/each}
        </div>
      {/each}
    {:else if test.kind === 'short_answer'}
      <p class="muted">{test.items.length} questions · write a brief answer (1-3 sentences)</p>
      {#each test.items as item, i}
        <div class="q">
          <p class="qtext"><strong>{i + 1}.</strong> {item.question}</p>
          <textarea class="text-answer" rows="3" placeholder="Type your answer…"
            value={textAnswers[i] ?? ''}
            oninput={(e) => (textAnswers = { ...textAnswers, [i]: (e.target as HTMLTextAreaElement).value })}></textarea>
        </div>
      {/each}
    {:else if test.kind === 'essay'}
      <p class="muted">{test.items.length} {test.items.length === 1 ? 'essay' : 'essays'} · write an extended response</p>
      {#each test.items as item, i}
        <div class="q">
          <p class="qtext"><strong>{i + 1}.</strong> {item.question}</p>
          {#if item.rubric?.length}
            <details class="rubric-preview">
              <summary class="muted small">Grading rubric</summary>
              <ul>
                {#each item.rubric as r}
                  <li><strong>{r.criterion}</strong> ({r.weight}%) — {r.description}</li>
                {/each}
              </ul>
            </details>
          {/if}
          <textarea class="text-answer essay-answer" rows="8" placeholder="Write your response…"
            value={textAnswers[i] ?? ''}
            oninput={(e) => (textAnswers = { ...textAnswers, [i]: (e.target as HTMLTextAreaElement).value })}></textarea>
        </div>
      {/each}
    {/if}
    <button class="btn btn-primary" onclick={submit} disabled={submitting || !allAnswered}>
      {submitting ? (test.kind === 'mcq' ? 'Grading…' : 'Grading (LLM)…') : allAnswered ? 'Submit test' : `Answer all ${test.items.length} to submit`}
    </button>
    <div class="export-actions">
      <div class="export-options">
        <label class="export-opt">
          <input type="checkbox" bind:checked={exportAnswerKey} />
          Answer key
        </label>
      </div>
      <div class="export-buttons">
        <span class="muted small">Export blank exam:</span>
        <button class="btn btn-export" onclick={() => apiDownload(`/api/export/test/${test.id}/md?variant=blank&answer_key=${exportAnswerKey}`)}>Markdown</button>
        <button class="btn btn-export" onclick={() => apiDownload(`/api/export/test/${test.id}/pdf?variant=blank&answer_key=${exportAnswerKey}`)}>PDF</button>
      </div>
    </div>
  </div>
{/if}

{#if view === 'result' && result}
  <div class="card score-card">
    <div class="score">{result.score}%</div>
    {#if result.correct != null}
      <p>{result.correct} of {result.total} correct</p>
    {:else}
      <p>{result.total} questions</p>
    {/if}
    {#if result.grading_note}<p class="muted small grading-note" role="note">{result.grading_note}</p>{/if}

    {#if error}<p class="error">{error}</p>{/if}
    {#if actionLoading && regenProgress}
      <div class="gen-progress">
        <div class="progress-bar"><div class="progress-fill" style="width: {regenProgress.pct}%"></div></div>
        <span class="muted small">{regenProgress.message}</span>
      </div>
    {/if}

    <div class="test-actions">
      <button class="btn btn-action" onclick={() => actionModal = 'retake'} disabled={actionLoading}>Retake</button>
      <button class="btn btn-action" onclick={() => actionModal = 'scramble'} disabled={actionLoading}>Scramble</button>
      {#if canRegenerate}
        <button class="btn btn-action" onclick={() => actionModal = 'regenerate'} disabled={actionLoading}>Regenerate</button>
      {/if}
      <button class="btn" onclick={() => (view = 'config')} disabled={actionLoading}>New test</button>
    </div>
    <div class="export-actions">
      <div class="export-options">
        <label class="export-opt">
          <input type="radio" name="export-variant" value="blank" bind:group={exportVariant} />
          Blank exam
        </label>
        <label class="export-opt">
          <input type="radio" name="export-variant" value="answered" bind:group={exportVariant} />
          With my answers & score
        </label>
        {#if exportVariant === 'blank'}
          <label class="export-opt">
            <input type="checkbox" bind:checked={exportAnswerKey} />
            Answer key
          </label>
        {/if}
      </div>
      <div class="export-buttons">
        <span class="muted small">Export:</span>
        <button class="btn btn-export" onclick={() => apiDownload(`/api/export/test/${test.id}/md?variant=${exportVariant}&answer_key=${exportAnswerKey}`)}>Markdown</button>
        <button class="btn btn-export" onclick={() => apiDownload(`/api/export/test/${test.id}/pdf?variant=${exportVariant}&answer_key=${exportAnswerKey}`)}>PDF</button>
      </div>
    </div>
  </div>

  {#if actionModal}
    <div class="modal-overlay" role="presentation" onclick={(e) => { if (e.target === e.currentTarget) { actionModal = null; } }}>
      <div class="modal-box" role="dialog" aria-modal="true" tabindex="-1" use:dialog={() => { actionModal = null; }}>
        {#if actionModal === 'retake'}
          <h3>Retake this test?</h3>
          <p class="muted">Take the exact same questions again. Both attempts are saved separately.</p>
          <div class="modal-btns">
            <button class="btn btn-primary" onclick={performRetake}>Retake</button>
            <button class="btn" onclick={() => actionModal = null}>Cancel</button>
          </div>
        {:else if actionModal === 'scramble'}
          <h3>Scramble this test?</h3>
          <p class="muted">Same questions with randomized order and shuffled answer choices. Both versions saved.</p>
          <div class="modal-btns">
            <button class="btn btn-primary" onclick={performScramble}>Scramble</button>
            <button class="btn" onclick={() => actionModal = null}>Cancel</button>
          </div>
        {:else if actionModal === 'regenerate'}
          <h3>Regenerate this test?</h3>
          <p class="muted">Generate brand new questions using the same topic, difficulty, and parameters. This may take a moment.</p>
          <div class="modal-btns">
            <button class="btn btn-primary" onclick={performRegenerate}>Regenerate</button>
            <button class="btn" onclick={() => actionModal = null}>Cancel</button>
          </div>
        {/if}
      </div>
    </div>
  {/if}
  {#each result.detail as d}
    <div class="card review" class:wrong={d.correct === false}>
      <p class="qtext"><strong>{d.index + 1}.</strong> <span class="md-inline">{@html renderMarkdown(d.question)}</span></p>
      {#if d.answer_index !== undefined}
        <!-- MCQ -->
        <p class="verdict">{d.correct ? '✓ Correct' : '✗ Incorrect'}</p>
        {#each test?.items?.[d.index]?.choices ?? [] as choice, ci}
          <div class="review-choice"
            class:right={ci === d.answer_index}
            class:wrong-pick={ci === d.chosen && ci !== d.answer_index}>
            <span>{choice}</span>
            {#if ci === d.answer_index && ci === d.chosen}<span class="tag tag-right">✓ Your answer</span>
            {:else if ci === d.answer_index}<span class="tag tag-right">Correct answer</span>
            {:else if ci === d.chosen}<span class="tag tag-wrong">Your answer</span>{/if}
          </div>
        {/each}
        {#if d.chosen == null}<p class="muted small">No answer recorded.</p>{/if}
        {#if d.explanation}<p class="muted small md-inline">{@html renderMarkdown(d.explanation)}</p>{/if}
      {:else if d.criterion_scores}
        <!-- Essay -->
        <p class="verdict">{d.score}% — {d.correct ? '✓ Pass' : '✗ Below threshold'}</p>
        {#if d.response}<p class="small response-text">{d.response}</p>{/if}
        <div class="muted small md-inline">{@html renderMarkdown(d.feedback)}</div>
        {#if d.criterion_scores.length}
          <div class="criteria-breakdown">
            {#each d.criterion_scores as cs}
              <div class="criterion">
                <span class="criterion-name">{cs.criterion}</span>
                <span class="criterion-score">{cs.score}%</span>
                <span class="muted small md-inline">{@html renderMarkdown(cs.feedback)}</span>
              </div>
            {/each}
          </div>
        {/if}
        {#if d.model_answer}<div class="muted small"><strong>Model answer:</strong> <span class="md-inline">{@html renderMarkdown(d.model_answer)}</span></div>{/if}
      {:else}
        <!-- Short answer / essay revisit (per-question grading not persisted) -->
        {#if d.score !== undefined}
          <p class="verdict">{d.correct ? '✓ Correct' : '✗ Incorrect'} ({d.score}%)</p>
        {/if}
        {#if d.response}
          <p class="muted small"><strong>Your answer:</strong></p>
          <p class="small response-text">{d.response}</p>
        {:else}
          <p class="muted small">No answer recorded.</p>
        {/if}
        {#if d.feedback}<div class="muted small md-inline">{@html renderMarkdown(d.feedback)}</div>{/if}
        {#if d.model_answer}<div class="muted small"><strong>Model answer:</strong> <span class="md-inline">{@html renderMarkdown(d.model_answer)}</span></div>{/if}
      {/if}
    </div>
  {/each}
  {#if Object.keys(result.performance_vector).length}
    <div class="card">
      <h3 class="mastery-title">Mastery by objective</h3>
      <p class="muted small">Feeds spaced-repetition scheduling.</p>
      {#each masteryEntries(result.performance_vector) as [obj, v]}
        <div class="mastery-row">
          <span class="mastery-obj">{obj}</span>
          <div class="mastery-bar"><div class="mastery-fill" style="width: {Math.round((v.mastery ?? 0) * 100)}%"></div></div>
          <span class="mastery-num">{v.correct}/{v.total} · {Math.round((v.mastery ?? 0) * 100)}%</span>
        </div>
      {/each}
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

  .csv-tabs { display: flex; gap: 0.3rem; margin-bottom: 0.8rem; }
  .csv-tab {
    flex: 0; background: var(--bg); border: 1px solid var(--border); color: var(--text-dim);
    padding: 0.4rem 0.6rem; border-radius: 6px; cursor: pointer; font: inherit; font-size: 0.9rem;
  }
  .csv-tab.on { color: var(--accent); border-color: var(--accent-dim); }

  .cfg { max-width: 560px; display: flex; flex-direction: column; gap: 0.5rem; }
  .cfg .btn { align-self: flex-start; margin-top: 0.6rem; }

  .topic-toggle { display: flex; gap: 0.3rem; }
  .topic-btn {
    flex: 0; background: var(--bg); border: 1px solid var(--border); color: var(--text-dim);
    padding: 0.3rem 0.6rem; border-radius: 6px; cursor: pointer; font: inherit; font-size: 0.85rem;
  }
  .topic-btn.on { color: var(--accent); border-color: var(--accent-dim); }

  .drop-zone {
    border: 2px dashed var(--border); border-radius: 8px; padding: 1.5rem; text-align: center;
    cursor: pointer; background: var(--bg-alt); margin: 0.5rem 0;
  }
  .drop-zone:hover { border-color: var(--accent-dim); }
  .drop-zone.dragging { border-color: var(--accent); background: var(--accent-glow); opacity: 0.8; }
  .drop-zone p { margin: 0.3rem 0; }

  .preview-table { border: 1px solid var(--border); border-radius: 8px; padding: 0.8rem; margin: 0.5rem 0; background: var(--bg-alt); }
  .preview-row { margin-bottom: 0.8rem; padding-bottom: 0.8rem; border-bottom: 1px solid var(--border); }
  .preview-row:last-child { border-bottom: none; }
  .preview-row p { margin: 0.2rem 0; }
  .answer { color: var(--accent); font-size: 0.9rem; }

  .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 0.8rem; }
  .tooltip { font-size: 0.82rem; color: var(--text-dim); margin-top: 0.3rem; padding: 0.4rem; background: var(--bg-alt); border-radius: 4px; border-left: 2px solid var(--accent-dim); }
  .q { margin: 1rem 0 1.3rem; }
  .qtext { margin-bottom: 0.5rem; }
  .choice {
    display: flex; align-items: center; gap: 0.6rem; padding: 0.5rem 0.7rem;
    border: 1px solid var(--border); border-radius: 8px; margin-bottom: 0.4rem; cursor: pointer;
  }
  .choice:hover { border-color: var(--accent-dim); }
  .choice.sel { border-color: var(--accent-dim); background: var(--accent-glow); }
  .choice input { accent-color: var(--accent); }
  .score-card { text-align: center; }
  .score { font-family: var(--serif); font-size: 3rem; color: var(--accent); text-shadow: 0 0 24px var(--accent-glow); }
  .review.wrong { border-color: var(--danger); }
  .verdict { font-weight: 600; }
  .review-choice {
    display: flex; align-items: center; justify-content: space-between; gap: 0.6rem;
    padding: 0.4rem 0.7rem; border: 1px solid var(--border); border-radius: 8px;
    margin-bottom: 0.4rem; font-size: 0.92rem;
  }
  .review-choice.right { border-color: var(--success); background: var(--success-bg); }
  .review-choice.wrong-pick { border-color: var(--danger); background: var(--danger-tint); }
  .tag { font-size: 0.75rem; font-weight: 600; white-space: nowrap; }
  .tag-right { color: var(--success); }
  .tag-wrong { color: var(--danger); }
  .mastery-title { margin: 0 0 0.2rem; }
  .mastery-row {
    display: grid; grid-template-columns: minmax(120px, 1fr) 2fr auto;
    align-items: center; gap: 0.8rem; padding: 0.35rem 0;
    border-bottom: 1px solid var(--border); font-size: 0.9rem;
  }
  .mastery-row:last-child { border-bottom: none; }
  .mastery-obj { color: var(--text-dim); overflow-wrap: anywhere; }
  .mastery-bar { height: 6px; border-radius: 3px; background: var(--border); overflow: hidden; }
  .mastery-fill { height: 100%; border-radius: 3px; background: var(--accent); }
  .mastery-num { font-family: var(--mono); font-size: 0.8rem; color: var(--text-dim); white-space: nowrap; }
  .small { font-size: 0.85rem; }
  .gen-progress { display: flex; flex-direction: column; gap: 0.3rem; }
  .progress-bar { height: 6px; border-radius: 3px; background: var(--border); overflow: hidden; }
  .progress-fill { height: 100%; border-radius: 3px; background: var(--accent, var(--success)); transition: width 0.4s ease; }

  .test-actions { display: flex; gap: 0.6rem; justify-content: center; flex-wrap: wrap; margin-top: 1rem; }
  .export-actions { display: flex; flex-direction: column; gap: 0.5rem; align-items: center; margin-top: 0.8rem; }
  .export-options { display: flex; gap: 1rem; align-items: center; flex-wrap: wrap; justify-content: center; }
  .field-label { display: block; font-size: 0.82rem; color: var(--text-dim); margin-bottom: 0.3rem; }
  .csv-count { justify-content: flex-start; margin-bottom: 0.4rem; }
  .csv-count .count-input { width: 5.5rem; }
  .export-opt { display: flex; gap: 0.35rem; align-items: center; font-size: 0.85rem; color: var(--text-dim); cursor: pointer; }
  .export-buttons { display: flex; gap: 0.5rem; align-items: center; }
  .btn-export {
    background: transparent; border: 1px solid var(--border); color: var(--text-dim);
    padding: 0.3rem 0.7rem; border-radius: 5px; cursor: pointer; font: inherit; font-size: 0.82rem;
  }
  .btn-export:hover { border-color: var(--accent-dim); color: var(--text); }
  .btn-action {
    background: var(--bg-alt); border: 1px solid var(--border); color: var(--text-dim);
    padding: 0.5rem 1rem; border-radius: 6px; cursor: pointer; font: inherit;
  }
  .btn-action:hover:not(:disabled) { border-color: var(--accent-dim); color: var(--text); }
  .btn-action:disabled { opacity: 0.5; cursor: not-allowed; }

  .modal-overlay {
    position: fixed; top: 0; left: 0; right: 0; bottom: 0;
    background: var(--overlay); display: flex; align-items: center; justify-content: center; z-index: 100;
  }
  .modal-box {
    background: var(--bg); border: 1px solid var(--border); border-radius: 12px;
    padding: 1.5rem; max-width: 400px; width: 90%; box-shadow: 0 8px 32px var(--shadow);
  }
  .modal-box h3 { margin: 0 0 0.6rem; }
  .modal-box p { margin: 0 0 1.2rem; }
  .modal-btns { display: flex; gap: 0.6rem; justify-content: flex-end; }

  .kind-tabs { display: flex; gap: 0.3rem; margin-bottom: 0.8rem; }
  .kind-tab {
    flex: 0; background: var(--bg); border: 1px solid var(--border); color: var(--text-dim);
    padding: 0.4rem 0.7rem; border-radius: 6px; cursor: pointer; font: inherit; font-size: 0.9rem;
  }
  .kind-tab.on { color: var(--accent); border-color: var(--accent-dim); }

  .text-answer {
    width: 100%; padding: 0.6rem; border: 1px solid var(--border); border-radius: 8px;
    background: var(--bg-alt); color: var(--text); font: inherit; font-size: 0.95rem;
    resize: vertical;
  }
  .text-answer:focus { border-color: var(--accent-dim); outline: none; }
  .essay-answer { min-height: 120px; }

  .rubric-preview { margin: 0.3rem 0 0.5rem; }
  .rubric-preview ul { margin: 0.3rem 0; padding-left: 1.2rem; }
  .rubric-preview li { font-size: 0.85rem; color: var(--text-dim); margin-bottom: 0.2rem; }

  .response-text {
    background: var(--bg-alt); border-left: 2px solid var(--accent-dim);
    padding: 0.4rem 0.6rem; margin: 0.4rem 0; border-radius: 4px;
    white-space: pre-wrap;
  }
  .criteria-breakdown { margin: 0.5rem 0; }
  .criterion {
    display: grid; grid-template-columns: 1fr auto; gap: 0.3rem;
    padding: 0.3rem 0; border-bottom: 1px solid var(--border);
  }
  .criterion-name { font-weight: 500; font-size: 0.9rem; }
  .criterion-score { font-weight: 600; color: var(--accent); font-size: 0.9rem; }
  .md-inline :global(p) { display: inline; margin: 0; }
  .md-inline :global(code) { font-family: var(--mono); font-size: 0.9em; color: var(--accent); }
  .waiting { margin-bottom: 1rem; display: flex; flex-direction: column; gap: 0.4rem; }
  .waiting h2 { margin: 0 0 0.3rem; font-size: 1.05rem; }
  .waiting p { margin: 0.2rem 0; }
  .waiting-row { display: flex; justify-content: space-between; text-align: left; }
</style>
