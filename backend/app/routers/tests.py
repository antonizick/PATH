"""MCQ testing: auto-generate, store, submit, and auto-grade.

Generation uses the fast model in JSON mode. Grading is deterministic (no LLM)
so scores are auditable. A simple per-objective performance vector is produced as
the seed for the Phase 1 FSRS/SRS engine.
"""

import random
import re
from copy import deepcopy

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlmodel import Session, select

from .. import build_debug
from ..csv_parse import parse_qa_csv
from ..database import engine, get_session
from ..embeddings import batch_embed
from ..jobs import jobs
from ..llm_parse import extract_json
from ..models import Assessment, AssessmentKind, Curriculum, Source, SourceStatus, User, utcnow
from ..ollama_client import ModelRole, generate_json, generate_json_stream
from ..prompts import (
    CSV_FULL_SUITE_SYSTEM,
    DISTRACTOR_GEN_SYSTEM,
    ESSAY_GEN_SYSTEM,
    ESSAY_GRADE_SYSTEM,
    ESSAY_RAG_SYSTEM,
    SHORT_ANSWER_GEN_SYSTEM,
    SHORT_ANSWER_GRADE_SYSTEM,
    SHORT_ANSWER_RAG_SYSTEM,
    TEST_GEN_RAG_SYSTEM,
    TEST_GEN_SYSTEM,
)
from ..schemas import (
    TestGenerateFromSourceRequest,
    TestGenerateRequest,
    TestRead,
    TestResult,
    TestSubmit,
)
from ..security import get_current_user, require_budget
from ..vectorstore import search as vectorstore_search
from .srs import upsert_cards_from_assessment

router = APIRouter(prefix="/api/tests", tags=["tests"])


def _normalize_items(raw: dict) -> list[dict]:
    """Validate/clean LLM-generated MCQ items; drop malformed ones.

    Shuffles choice order so correct answer lands in a random position —
    LLMs reliably place it first/second otherwise.
    """
    items = raw.get("items", []) if isinstance(raw, dict) else []
    clean: list[dict] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        q = it.get("question")
        choices = it.get("choices")
        ans = it.get("answer_index")
        if not q or not isinstance(choices, list) or len(choices) < 2:
            continue
        if not isinstance(ans, int) or not (0 <= ans < len(choices)):
            ans = 0
        str_choices = [str(c) for c in choices]
        correct_text = str_choices[ans]
        random.shuffle(str_choices)
        ans = str_choices.index(correct_text)
        clean.append(
            {
                "question": str(q),
                "choices": str_choices,
                "answer_index": ans,
                "explanation": str(it.get("explanation", "")),
                "objective": str(it.get("objective", "")),
            }
        )
    return clean


def _normalize_sa_items(raw: dict) -> list[dict]:
    """Validate/clean LLM-generated short-answer items."""
    items = raw.get("items", []) if isinstance(raw, dict) else []
    clean: list[dict] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        q = it.get("question")
        model_answer = it.get("model_answer")
        if not q or not model_answer:
            continue
        keywords = it.get("keywords", [])
        if not isinstance(keywords, list):
            keywords = []
        clean.append(
            {
                "question": str(q),
                "model_answer": str(model_answer),
                "keywords": [str(k) for k in keywords],
                "explanation": str(it.get("explanation", "")),
                "objective": str(it.get("objective", "")),
            }
        )
    return clean


def _normalize_essay_items(raw: dict) -> list[dict]:
    """Validate/clean LLM-generated essay items."""
    items = raw.get("items", []) if isinstance(raw, dict) else []
    clean: list[dict] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        q = it.get("question")
        model_answer = it.get("model_answer")
        if not q or not model_answer:
            continue
        rubric = it.get("rubric", [])
        if not isinstance(rubric, list) or not rubric:
            rubric = [
                {
                    "criterion": "Overall quality",
                    "weight": 100,
                    "description": "Demonstrates understanding of the topic",
                }
            ]
        valid_rubric = []
        for r in rubric:
            if isinstance(r, dict) and r.get("criterion"):
                valid_rubric.append(
                    {
                        "criterion": str(r["criterion"]),
                        "weight": int(r.get("weight", 25)),
                        "description": str(r.get("description", "")),
                    }
                )
        if not valid_rubric:
            valid_rubric = [
                {
                    "criterion": "Overall quality",
                    "weight": 100,
                    "description": "Demonstrates understanding",
                }
            ]
        clean.append(
            {
                "question": str(q),
                "rubric": valid_rubric,
                "model_answer": str(model_answer),
                "explanation": str(it.get("explanation", "")),
                "objective": str(it.get("objective", "")),
            }
        )
    return clean


def _normalize_for_kind(kind: AssessmentKind, raw: dict) -> list[dict]:
    if kind == AssessmentKind.short_answer:
        return _normalize_sa_items(raw)
    elif kind == AssessmentKind.essay:
        return _normalize_essay_items(raw)
    return _normalize_items(raw)


def _system_prompt_for_kind(kind: AssessmentKind) -> str:
    if kind == AssessmentKind.short_answer:
        return SHORT_ANSWER_GEN_SYSTEM
    elif kind == AssessmentKind.essay:
        return ESSAY_GEN_SYSTEM
    return TEST_GEN_SYSTEM


def _rag_system_prompt_for_kind(kind: AssessmentKind, chunks: str, num_choices: int) -> str:
    if kind == AssessmentKind.short_answer:
        return SHORT_ANSWER_RAG_SYSTEM.format(chunks=chunks)
    elif kind == AssessmentKind.essay:
        return ESSAY_RAG_SYSTEM.format(chunks=chunks)
    return TEST_GEN_RAG_SYSTEM.format(chunks=chunks, num_choices=num_choices)


ALL_CURRICULUM_TOPIC = "__ALL__"


def _curriculum_outline(curriculum: Curriculum) -> str:
    lines = []
    for mod in (curriculum.structure or {}).get("modules", []):
        lines.append(f"Module: {mod.get('title', '')}")
        for lesson in mod.get("lessons", []):
            objs = ", ".join(lesson.get("objectives", []))
            lines.append(
                f"  - {lesson.get('title', '')}" + (f" (objectives: {objs})" if objs else "")
            )
    return "\n".join(lines)


def _resolve_topic_context(topic: str, curriculum: Curriculum | None) -> tuple[str, str]:
    """Return (display_topic, prompt_context). Handles the all-curriculum sentinel."""
    if topic == ALL_CURRICULUM_TOPIC:
        if curriculum is None:
            raise ValueError("A curriculum is required to test on all curriculum material")
        return curriculum.title, (
            f", spanning the ENTIRE curriculum '{curriculum.title}'. Distribute "
            f"questions evenly across all of the following modules and lessons:\n"
            f"{_curriculum_outline(curriculum)}\n"
        )
    if curriculum is not None:
        return topic, f" within the curriculum '{curriculum.title}'"
    return topic, ""


def _gen_prompt_for_kind(
    kind: AssessmentKind, num_questions: int, topic: str, bloom_level: str, context: str
) -> str:
    kind_label = {
        AssessmentKind.mcq: "multiple-choice",
        AssessmentKind.short_answer: "short-answer",
        AssessmentKind.essay: "essay",
    }.get(kind, "multiple-choice")
    return (
        f"Generate {num_questions} {kind_label} questions on the topic "
        f"'{topic}'{context} at Bloom's level '{bloom_level}'."
    )


def _generate_items_with_retry(kind: AssessmentKind, prompt: str, on_token) -> list[dict]:
    """Stream-generate + parse test items; retry once on unusable output.

    Raw model output is captured to the build-debug log on every parse failure
    so a bad generation can be reconstructed (see build_debug.LOG_PATH).
    """
    for attempt in (1, 2):
        raw_text = generate_json_stream(
            prompt,
            role=ModelRole.fast,
            system=_system_prompt_for_kind(kind),
            on_token=on_token,
        )
        parsed = extract_json(raw_text) or {}
        items = _normalize_for_kind(kind, parsed)
        if items:
            return items
        build_debug.event(
            "test_gen_parse_fail", attempt=attempt, kind=kind.value, raw_len=len(raw_text)
        )
        build_debug.response("test_gen_parse_fail", raw_text)
    return []


def _grade_short_answers(items: list[dict], responses: dict[str, str]) -> list[dict]:
    """LLM-grade short-answer responses in a single batched call."""
    grading_items = []
    for idx, item in enumerate(items):
        response = responses.get(str(idx), "")
        grading_items.append(
            f"Item {idx}:\n  Question: {item['question']}\n"
            f"  Model answer: {item['model_answer']}\n"
            f"  Key concepts: {', '.join(item.get('keywords', []))}\n"
            f"  Student response: {response}"
        )

    prompt = "\n\n".join(grading_items)
    raw = generate_json(prompt, role=ModelRole.fast, system=SHORT_ANSWER_GRADE_SYSTEM)
    parsed = extract_json(raw)
    if not parsed or "grades" not in parsed:
        return [
            {"index": i, "correct": False, "score": 0, "feedback": "Grading failed"}
            for i in range(len(items))
        ]

    grade_map = {g["index"]: g for g in parsed["grades"] if isinstance(g, dict)}
    result = []
    for i in range(len(items)):
        g = grade_map.get(i, {"correct": False, "score": 0, "feedback": "Not graded"})
        result.append(
            {
                "index": i,
                "correct": bool(g.get("correct", False)),
                "score": int(g.get("score", 0)),
                "feedback": str(g.get("feedback", "")),
            }
        )
    return result


def _grade_essays(items: list[dict], responses: dict[str, str]) -> list[dict]:
    """LLM-grade essay responses in a single batched call."""
    grading_items = []
    for idx, item in enumerate(items):
        response = responses.get(str(idx), "")
        rubric_text = "\n".join(
            f"    - {r['criterion']} ({r['weight']}%): {r.get('description', '')}"
            for r in item.get("rubric", [])
        )
        grading_items.append(
            f"Item {idx}:\n  Question: {item['question']}\n"
            f"  Rubric:\n{rubric_text}\n"
            f"  Model answer outline: {item['model_answer']}\n"
            f"  Student response: {response}"
        )

    prompt = "\n\n".join(grading_items)
    # Open-judgment task (rubric-weighed prose evaluation, not keyed to fixed
    # concepts) — professor lane, not fast. Live A/B testing (2026-07-23) showed
    # Nova Lite missed planted factual errors in confident-sounding prose and
    # over-scored a wrong answer above a correct one; Sonnet caught both. See
    # CLAUDE.md "Runtime model router" for the full split rationale.
    raw = generate_json(prompt, role=ModelRole.professor, system=ESSAY_GRADE_SYSTEM)
    parsed = extract_json(raw)
    if not parsed or "grades" not in parsed:
        return [
            {"index": i, "score": 0, "criterion_scores": [], "feedback": "Grading failed"}
            for i in range(len(items))
        ]

    grade_map = {g["index"]: g for g in parsed["grades"] if isinstance(g, dict)}
    result = []
    for i in range(len(items)):
        g = grade_map.get(i, {"score": 0, "criterion_scores": [], "feedback": "Not graded"})
        result.append(
            {
                "index": i,
                "score": int(g.get("score", 0)),
                "criterion_scores": g.get("criterion_scores", []),
                "feedback": str(g.get("feedback", "")),
            }
        )
    return result


@router.post("/generate", response_model=TestRead, status_code=status.HTTP_201_CREATED)
def generate_test(
    payload: TestGenerateRequest,
    user: User = Depends(require_budget("test")),
    session: Session = Depends(get_session),
) -> Assessment:
    curriculum = None
    if payload.curriculum_id is not None:
        curriculum = session.get(Curriculum, payload.curriculum_id)
        if not curriculum or curriculum.owner_id != user.id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Curriculum not found"
            )

    try:
        topic, context = _resolve_topic_context(payload.topic, curriculum)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    prompt = _gen_prompt_for_kind(
        payload.kind, payload.num_questions, topic, payload.bloom_level, context
    )
    raw_text = generate_json(
        prompt, role=ModelRole.fast, system=_system_prompt_for_kind(payload.kind)
    )
    parsed = extract_json(raw_text) or {}
    items = _normalize_for_kind(payload.kind, parsed)
    if not items:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Model did not return usable questions; try again.",
        )

    assessment = Assessment(
        owner_id=user.id,
        curriculum_id=payload.curriculum_id,
        title=f"{topic} ({payload.bloom_level})",
        kind=payload.kind,
        topic=topic,
        bloom_level=payload.bloom_level,
        items=items,
        action_origin="original",
        generation_params={
            "mode": "standard",
            "kind": payload.kind.value,
            "topic": payload.topic,
            "bloom_level": payload.bloom_level,
            "num_questions": payload.num_questions,
            "curriculum_id": payload.curriculum_id,
        },
    )
    session.add(assessment)
    session.commit()
    session.refresh(assessment)
    return assessment


def _assessment_to_dict(a: Assessment) -> dict:
    """Serialize an Assessment to a dict matching TestRead shape."""
    return {
        "id": a.id,
        "title": a.title,
        "kind": a.kind.value,
        "topic": a.topic,
        "bloom_level": a.bloom_level,
        "items": a.items,
        "completed": a.completed,
        "score": a.score,
        "responses": a.responses,
        "performance_vector": a.performance_vector,
        "parent_id": a.parent_id,
        "action_origin": a.action_origin,
        "generation_params": a.generation_params,
    }


def _generate_standard_worker(
    topic: str,
    bloom_level: str,
    num_questions: int,
    curriculum_id: int | None,
    user_id: int,
    job_id: str,
    kind: AssessmentKind = AssessmentKind.mcq,
) -> dict:
    """Background worker for standard test generation."""

    def _progress(stage: str, message: str, pct: int) -> None:
        jobs.update_progress(job_id, stage, message, pct)

    _progress("preparing", "Preparing prompt…", 5)

    with Session(engine) as session:
        curriculum = session.get(Curriculum, curriculum_id) if curriculum_id is not None else None
        raw_topic = topic
        topic, context = _resolve_topic_context(topic, curriculum)

        prompt = _gen_prompt_for_kind(kind, num_questions, topic, bloom_level, context)

        _progress("generating", "Model is generating questions…", 10)

        def _on_token(tc: int) -> None:
            _progress("generating", f"Generating… ({tc} tokens)", min(10 + tc // 5, 85))

        items = _generate_items_with_retry(kind, prompt, _on_token)
        _progress("parsing", "Parsing questions…", 90)

        if not items:
            raise ValueError("Model did not return usable questions; try again.")

        _progress("saving", "Saving test…", 95)
        assessment = Assessment(
            owner_id=user_id,
            curriculum_id=curriculum_id,
            title=f"{topic} ({bloom_level})",
            kind=kind,
            topic=topic,
            bloom_level=bloom_level,
            items=items,
            action_origin="original",
            generation_params={
                "mode": "standard",
                "kind": kind.value,
                "topic": raw_topic,
                "bloom_level": bloom_level,
                "num_questions": num_questions,
                "curriculum_id": curriculum_id,
            },
        )
        session.add(assessment)
        session.commit()
        session.refresh(assessment)
        return _assessment_to_dict(assessment)


@router.post("/generate/async", status_code=status.HTTP_202_ACCEPTED)
def generate_test_async(
    payload: TestGenerateRequest,
    user: User = Depends(require_budget("test")),
) -> dict:
    """Start async test generation, return job ID for polling."""
    job_id = jobs.create()
    jobs.run_async(
        job_id,
        lambda jid=job_id: _generate_standard_worker(
            payload.topic,
            payload.bloom_level,
            payload.num_questions,
            payload.curriculum_id,
            user.id,
            jid,
            payload.kind,
        ),
    )
    return {"job_id": job_id, "status": "pending"}


def _generate_from_source_worker(
    source_id: int,
    topic: str,
    bloom_level: str,
    num_questions: int,
    num_choices: int,
    user_id: int,
    job_id: str,
    kind: AssessmentKind = AssessmentKind.mcq,
) -> dict:
    """Background worker for document RAG test generation."""

    def _progress(stage: str, message: str, pct: int) -> None:
        jobs.update_progress(job_id, stage, message, pct)

    _progress("preparing", "Loading source document…", 5)

    with Session(engine) as session:
        source = session.get(Source, source_id)
        if not source or source.owner_id != user_id:
            raise ValueError("Source not found")
        if source.status != SourceStatus.embedded:
            raise ValueError("Source has not finished embedding.")

        query_text = topic or source.title or "general knowledge"

        _progress("embedding", "Embedding query…", 15)
        vectors = batch_embed([query_text])
        query_vec = vectors[0]

        _progress("searching", "Searching source content…", 25)
        chunks_raw = vectorstore_search(query_vec, source_id=source_id, k=15, max_distance=1.5)
        if not chunks_raw:
            raise ValueError("No relevant content found in the source.")

        chunks_text = "\n\n".join(c["text"] for c in chunks_raw)
        kind_label = {
            "mcq": "multiple-choice",
            "short_answer": "short-answer",
            "essay": "essay",
        }.get(kind.value, "multiple-choice")
        prompt = (
            f"Generate {num_questions} {kind_label} questions on '{query_text}' "
            f"at Bloom's level '{bloom_level}'. Ground all questions in the provided source material."
        )
        sys_prompt = _rag_system_prompt_for_kind(kind, chunks_text, num_choices)

        _progress("generating", "Model is generating questions…", 35)

        def _on_token(tc: int) -> None:
            _progress("generating", f"Generating… ({tc} tokens)", min(35 + tc // 5, 85))

        raw_text = generate_json_stream(
            prompt,
            role=ModelRole.fast,
            system=sys_prompt,
            on_token=_on_token,
        )

        _progress("parsing", "Parsing questions…", 90)
        parsed = extract_json(raw_text) or {}
        items = _normalize_for_kind(kind, parsed)
        if not items:
            raise ValueError("Model did not return usable questions; try again.")

        _progress("saving", "Saving test…", 95)
        title = f"{topic or source.title} from {source.title} ({bloom_level})"
        assessment = Assessment(
            owner_id=user_id,
            curriculum_id=None,
            title=title,
            kind=kind,
            topic=topic or source.title,
            bloom_level=bloom_level,
            items=items,
            action_origin="original",
            generation_params={
                "mode": "doc_rag",
                "kind": kind.value,
                "source_id": source_id,
                "topic": topic or source.title,
                "bloom_level": bloom_level,
                "num_questions": num_questions,
                "num_choices": num_choices,
            },
        )
        session.add(assessment)
        session.commit()
        session.refresh(assessment)
        return _assessment_to_dict(assessment)


@router.post("/generate-from-source/async", status_code=status.HTTP_202_ACCEPTED)
def generate_from_source_async(
    payload: TestGenerateFromSourceRequest,
    user: User = Depends(require_budget("test")),
) -> dict:
    """Start async document RAG test generation."""
    job_id = jobs.create()
    jobs.run_async(
        job_id,
        lambda jid=job_id: _generate_from_source_worker(
            payload.source_id,
            payload.topic,
            payload.bloom_level,
            payload.num_questions,
            payload.num_choices,
            user.id,
            jid,
            payload.kind,
        ),
    )
    return {"job_id": job_id, "status": "pending"}


def _generate_from_csv_worker(
    content: str,
    filename: str,
    csv_mode: str,
    num_distractors: int,
    num_choices: int,
    num_extra: int,
    topic: str,
    user_id: int,
    job_id: str,
    num_questions: int = 0,
) -> dict:
    """Background worker for CSV test generation."""

    def _progress(stage: str, message: str, pct: int) -> None:
        jobs.update_progress(job_id, stage, message, pct)

    _progress("parsing", "Parsing CSV…", 5)
    pairs = parse_qa_csv(content)
    random.shuffle(pairs)  # shuffle before slicing → random sample, not the first N
    if 0 < num_questions < len(pairs):
        pairs = pairs[:num_questions]

    batch_size = 20
    all_items: list[dict] = []
    total_batches = (len(pairs) + batch_size - 1) // batch_size

    for batch_idx in range(0, len(pairs), batch_size):
        batch = pairs[batch_idx : batch_idx + batch_size]
        batch_num = batch_idx // batch_size + 1
        base_pct = 10 + int(75 * (batch_num - 1) / total_batches)

        _progress("generating", f"Generating batch {batch_num}/{total_batches}…", base_pct)

        qa_text = "\n".join(f"- Question: {q}\n  Correct answer: {a}" for q, a in batch)

        if csv_mode == "distractors":
            sys_prompt = DISTRACTOR_GEN_SYSTEM.format(n=num_distractors)
            user_prompt = f"Generate {num_distractors} plausible distractors for each:\n\n{qa_text}"

            def _on_token(tc: int, bp=base_pct, bn=batch_num, tb=total_batches) -> None:
                _progress("generating", f"Batch {bn}/{tb}… ({tc} tokens)", min(bp + tc // 10, 85))

            raw_text = generate_json_stream(
                user_prompt,
                role=ModelRole.professor,
                system=sys_prompt,
                on_token=_on_token,
            )
        else:
            extra_instruction = (
                f"Additionally, generate {num_extra} new original questions on the same topic."
                if num_extra > 0
                else "Do not generate additional questions."
            )
            sys_prompt = CSV_FULL_SUITE_SYSTEM.format(
                num_choices=num_choices,
                extra_instruction=extra_instruction,
            )
            user_prompt = f"Generate complete MCQ items:\n\n{qa_text}"

            def _on_token(tc: int, bp=base_pct, bn=batch_num, tb=total_batches) -> None:
                _progress("generating", f"Batch {bn}/{tb}… ({tc} tokens)", min(bp + tc // 10, 85))

            raw_text = generate_json_stream(
                user_prompt,
                role=ModelRole.fast,
                system=sys_prompt,
                on_token=_on_token,
            )

        parsed = extract_json(raw_text) or {}
        all_items.extend(_normalize_items(parsed))

    if not all_items:
        raise ValueError("Model did not return usable questions; try again.")

    random.shuffle(all_items)  # ask order independent of CSV order and batch boundaries

    _progress("saving", "Saving test…", 95)

    with Session(engine) as session:
        title_prefix = topic or filename or "CSV Import"
        assessment = Assessment(
            owner_id=user_id,
            curriculum_id=None,
            title=f"{title_prefix} ({csv_mode})",
            kind=AssessmentKind.mcq,
            topic=topic or "CSV",
            bloom_level="understand",
            items=all_items,
            action_origin="original",
            generation_params={
                "mode": "csv",
                "topic": topic or "CSV",
                "csv_mode": csv_mode,
                "num_distractors": num_distractors,
                "num_choices": num_choices,
                "num_extra": num_extra,
                "num_questions": num_questions,
            },
        )
        session.add(assessment)
        session.commit()
        session.refresh(assessment)
        return _assessment_to_dict(assessment)


@router.post("/generate-from-csv/async", status_code=status.HTTP_202_ACCEPTED)
def generate_from_csv_async(
    file: UploadFile = File(...),
    mode: str = Form("distractors"),
    num_distractors: int = Form(3),
    num_choices: int = Form(4),
    num_extra_questions: int = Form(0),
    num_questions: int = Form(0),
    topic: str = Form(""),
    user: User = Depends(require_budget("test")),
) -> dict:
    """Start async CSV test generation. num_questions=0 uses all CSV rows."""
    if mode not in ("distractors", "full_suite"):
        raise HTTPException(status_code=400, detail="mode must be 'distractors' or 'full_suite'")
    try:
        content = file.file.read().decode("utf-8")
        parse_qa_csv(content)  # validate upfront
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    job_id = jobs.create()
    jobs.run_async(
        job_id,
        lambda jid=job_id: _generate_from_csv_worker(
            content,
            file.filename or "",
            mode,
            num_distractors,
            num_choices,
            num_extra_questions,
            topic,
            user.id,
            jid,
            num_questions,
        ),
    )
    return {"job_id": job_id, "status": "pending"}


@router.get("/job/{job_id}")
def get_test_job(job_id: str) -> dict:
    """Poll status of async test generation."""
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return job.to_dict()


@router.get("", response_model=list[TestRead])
def list_tests(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[Assessment]:
    return list(session.exec(select(Assessment).where(Assessment.owner_id == user.id)).all())


@router.get("/stats")
def get_test_stats(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    """Aggregate test statistics for the current user."""
    all_tests = list(session.exec(select(Assessment).where(Assessment.owner_id == user.id)).all())
    completed = [t for t in all_tests if t.completed]
    # Suppressed tests stay listed in recent_scores but are excluded from all aggregates.
    active = [t for t in completed if not t.suppressed]
    curricula = list(session.exec(select(Curriculum).where(Curriculum.owner_id == user.id)).all())

    scores = [t.score for t in active if t.score is not None]
    avg_score = round(sum(scores) / len(scores), 1) if scores else None

    recent_completed = sorted(completed, key=lambda t: t.updated_at, reverse=True)
    recent_scores = [
        {
            "id": t.id,
            "title": t.title,
            "score": t.score,
            "date": t.updated_at.isoformat(),
            "num_questions": len(t.items),
            "suppressed": t.suppressed,
        }
        for t in recent_completed
    ]

    topic_stats: dict[str, dict] = {}
    bloom_stats: dict[str, dict] = {}
    for t in active:
        topic = t.topic or "general"
        if topic not in topic_stats:
            topic_stats[topic] = {
                "tests": 0,
                "total_score": 0.0,
                "total_questions": 0,
                "total_correct": 0,
            }
        ts = topic_stats[topic]
        ts["tests"] += 1
        ts["total_score"] += t.score or 0
        total_q = len(t.items)
        correct_q = sum(
            1
            for i, item in enumerate(t.items)
            if t.responses.get(str(i)) == item.get("answer_index")
        )
        ts["total_questions"] += total_q
        ts["total_correct"] += correct_q

        bl = t.bloom_level or "understand"
        if bl not in bloom_stats:
            bloom_stats[bl] = {
                "tests": 0,
                "total_score": 0.0,
                "total_questions": 0,
                "total_correct": 0,
            }
        bs = bloom_stats[bl]
        bs["tests"] += 1
        bs["total_score"] += t.score or 0
        bs["total_questions"] += total_q
        bs["total_correct"] += correct_q

    topic_summary = sorted(
        [
            {
                "topic": k,
                "tests_taken": v["tests"],
                "avg_score": round(v["total_score"] / v["tests"], 1),
                "total_questions": v["total_questions"],
                "total_correct": v["total_correct"],
                "mastery": round(v["total_correct"] / v["total_questions"] * 100, 1)
                if v["total_questions"]
                else 0,
            }
            for k, v in topic_stats.items()
        ],
        key=lambda x: x["mastery"],
    )

    bloom_summary = [
        {
            "level": k,
            "tests_taken": v["tests"],
            "avg_score": round(v["total_score"] / v["tests"], 1),
            "total_questions": v["total_questions"],
            "total_correct": v["total_correct"],
            "mastery": round(v["total_correct"] / v["total_questions"] * 100, 1)
            if v["total_questions"]
            else 0,
        }
        for k, v in bloom_stats.items()
    ]

    total_questions_answered = sum(len(t.items) for t in active)
    total_correct = sum(
        sum(
            1
            for i, item in enumerate(t.items)
            if t.responses.get(str(i)) == item.get("answer_index")
        )
        for t in active
    )

    return {
        "curricula_count": len(curricula),
        "tests_generated": len(all_tests),
        "tests_completed": len(completed),
        "total_questions_answered": total_questions_answered,
        "total_correct": total_correct,
        "average_score": avg_score,
        "best_score": max(scores) if scores else None,
        "worst_score": min(scores) if scores else None,
        "recent_scores": recent_scores,
        "topic_performance": topic_summary,
        "bloom_performance": bloom_summary,
        "weakest_topics": topic_summary,
        "strongest_topics": topic_summary[-3:][::-1] if len(topic_summary) >= 3 else [],
    }


@router.get("/{test_id}", response_model=TestRead)
def get_test(
    test_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Assessment:
    a = session.get(Assessment, test_id)
    if not a or a.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test not found")
    return a


@router.post("/{test_id}/suppress", response_model=TestRead)
def toggle_suppress(
    test_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Assessment:
    """Toggle whether this test's score counts toward dashboard statistics.
    Intentionally does not bump updated_at — it's the recent-scores sort key."""
    a = session.get(Assessment, test_id)
    if not a or a.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test not found")
    a.suppressed = not a.suppressed
    session.add(a)
    session.commit()
    session.refresh(a)
    return a


# lucent: dev/test account gate for hard-delete, for development and testing purposes.
def _is_dev_test_account(email: str) -> bool:
    """True if 'antonizick' appears in the email's local part or domain (case-insensitive)."""
    local, _, domain = (email or "").partition("@")
    needle = "antonizick"
    return needle in local.lower() or needle in domain.lower()


@router.delete("/{test_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_test(
    test_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> None:
    """Hard-delete a suppressed score. Antonizick dev/test accounts only,
    for development and testing purposes."""
    if not _is_dev_test_account(user.email):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test not found")
    a = session.get(Assessment, test_id)
    if not a or a.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test not found")
    if not a.suppressed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Suppress the score before deleting it"
        )
    # Retake/scramble/regenerate children reference this row via parent_id (no cascade) — reparent first.
    children = session.exec(select(Assessment).where(Assessment.parent_id == test_id)).all()
    for child in children:
        child.parent_id = None
        session.add(child)
    session.delete(a)
    session.commit()


@router.post("/{test_id}/submit", response_model=TestResult)
def submit_test(
    test_id: int,
    payload: TestSubmit,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> TestResult:
    a = session.get(Assessment, test_id)
    if not a or a.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test not found")

    if a.kind == AssessmentKind.short_answer:
        return _submit_short_answer(a, payload, session)
    elif a.kind == AssessmentKind.essay:
        return _submit_essay(a, payload, session)
    return _submit_mcq(a, payload, session)


_SMALL_MODEL_B = 24  # billions of parameters; below this a local grader is called "small"
_PARAMS = re.compile(r"[:\-_](\d+(?:\.\d+)?)b\b", re.IGNORECASE)


def grading_confidence_note() -> str | None:
    """Honest caveat for free-text grading by a small local model, else ``None``.

    Measured in Phase 14 (and Phase 04) with the planted-error essay fixture, ``qwen3:8b``
    named both planted factual errors in 2 of 4 runs and ``qwen3:4b-instruct`` in 2 of 4. The
    result screen says so instead of presenting the grade as authoritative. A hosted model,
    or a local one of 24 B parameters or more, gets no note.
    """
    from ..providers.router import resolve_provider_model

    provider, model = resolve_provider_model(ModelRole.professor)
    if provider != "ollama":
        return None
    size = _PARAMS.search(model)
    if size and float(size.group(1)) >= _SMALL_MODEL_B:
        return None
    return (
        f"Graded by a small local model ({model}). In our check it caught planted factual "
        "errors in about half of the essays it read, so treat this grade as a guide, not a "
        "verdict, and compare your answer with the model answer. A larger or hosted model "
        "grades more reliably (Admin → Model Router)."
    )


def _submit_mcq(a: Assessment, payload: TestSubmit, session: Session) -> TestResult:
    detail: list[dict] = []
    obj_totals: dict[str, list[int]] = {}
    correct = 0
    for idx, item in enumerate(a.items):
        chosen = payload.responses.get(str(idx))
        is_correct = chosen == item["answer_index"]
        correct += int(is_correct)
        detail.append(
            {
                "index": idx,
                "question": item["question"],
                "chosen": chosen,
                "answer_index": item["answer_index"],
                "correct": is_correct,
                "explanation": item.get("explanation", ""),
            }
        )
        obj = item.get("objective") or "general"
        bucket = obj_totals.setdefault(obj, [0, 0])
        bucket[0] += int(is_correct)
        bucket[1] += 1

    total = len(a.items)
    score = round(100.0 * correct / total, 1) if total else 0.0
    performance_vector = {
        obj: {"correct": c, "total": t, "mastery": round(c / t, 3) if t else 0.0}
        for obj, (c, t) in obj_totals.items()
    }

    a.responses = {str(k): v for k, v in payload.responses.items()}
    a.score = score
    a.completed = True
    a.performance_vector = performance_vector
    a.updated_at = utcnow()
    session.add(a)
    session.commit()

    upsert_cards_from_assessment(session, a)

    return TestResult(
        id=a.id,
        score=score,
        correct=correct,
        total=total,
        detail=detail,
        performance_vector=performance_vector,
    )


def _submit_short_answer(a: Assessment, payload: TestSubmit, session: Session) -> TestResult:
    str_responses = {str(k): str(v) for k, v in payload.responses.items()}
    grades = _grade_short_answers(a.items, str_responses)

    detail: list[dict] = []
    obj_totals: dict[str, list[int]] = {}
    correct = 0
    for g in grades:
        idx = g["index"]
        item = a.items[idx]
        is_correct = g["correct"]
        correct += int(is_correct)
        detail.append(
            {
                "index": idx,
                "question": item["question"],
                "response": str_responses.get(str(idx), ""),
                "model_answer": item.get("model_answer", ""),
                "correct": is_correct,
                "score": g["score"],
                "feedback": g["feedback"],
            }
        )
        obj = item.get("objective") or "general"
        bucket = obj_totals.setdefault(obj, [0, 0])
        bucket[0] += int(is_correct)
        bucket[1] += 1

    total = len(a.items)
    score = round(100.0 * correct / total, 1) if total else 0.0
    performance_vector = {
        obj: {"correct": c, "total": t, "mastery": round(c / t, 3) if t else 0.0}
        for obj, (c, t) in obj_totals.items()
    }

    a.responses = str_responses
    a.score = score
    a.completed = True
    a.performance_vector = performance_vector
    a.updated_at = utcnow()
    session.add(a)
    session.commit()

    upsert_cards_from_assessment(session, a)

    return TestResult(
        id=a.id,
        score=score,
        correct=correct,
        total=total,
        detail=detail,
        performance_vector=performance_vector,
        grading_note=grading_confidence_note(),
    )


def _submit_essay(a: Assessment, payload: TestSubmit, session: Session) -> TestResult:
    str_responses = {str(k): str(v) for k, v in payload.responses.items()}
    grades = _grade_essays(a.items, str_responses)

    detail: list[dict] = []
    obj_totals: dict[str, list[float]] = {}
    score_sum = 0.0
    for g in grades:
        idx = g["index"]
        item = a.items[idx]
        item_score = g["score"]
        score_sum += item_score
        is_correct = item_score >= 60
        detail.append(
            {
                "index": idx,
                "question": item["question"],
                "response": str_responses.get(str(idx), ""),
                "model_answer": item.get("model_answer", ""),
                "correct": is_correct,
                "score": item_score,
                "criterion_scores": g.get("criterion_scores", []),
                "feedback": g["feedback"],
            }
        )
        obj = item.get("objective") or "general"
        bucket = obj_totals.setdefault(obj, [0.0, 0.0])
        bucket[0] += item_score / 100.0
        bucket[1] += 1

    total = len(a.items)
    score = round(score_sum / total, 1) if total else 0.0
    correct = sum(1 for d in detail if d["correct"])
    performance_vector = {
        obj: {"correct": round(c), "total": round(t), "mastery": round(c / t, 3) if t else 0.0}
        for obj, (c, t) in obj_totals.items()
    }

    a.responses = str_responses
    a.score = score
    a.completed = True
    a.performance_vector = performance_vector
    a.updated_at = utcnow()
    session.add(a)
    session.commit()

    upsert_cards_from_assessment(session, a)

    return TestResult(
        id=a.id,
        score=score,
        correct=correct,
        total=total,
        detail=detail,
        performance_vector=performance_vector,
        grading_note=grading_confidence_note(),
    )


@router.post("/{test_id}/retake", response_model=TestRead, status_code=status.HTTP_201_CREATED)
def retake_test(
    test_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Assessment:
    """Create an identical copy of a test for retaking."""
    original = session.get(Assessment, test_id)
    if not original or original.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test not found")

    retake = Assessment(
        owner_id=original.owner_id,
        curriculum_id=original.curriculum_id,
        title=f"{original.title} (Retake)",
        kind=original.kind,
        topic=original.topic,
        bloom_level=original.bloom_level,
        items=deepcopy(original.items),
        parent_id=original.id,
        action_origin="retake",
        generation_params=original.generation_params,
    )
    session.add(retake)
    session.commit()
    session.refresh(retake)
    return retake


@router.post("/{test_id}/scramble", response_model=TestRead, status_code=status.HTTP_201_CREATED)
def scramble_test(
    test_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Assessment:
    """Create a randomized version of a test (questions + choices shuffled)."""
    original = session.get(Assessment, test_id)
    if not original or original.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test not found")

    # Deep copy and shuffle items
    scrambled_items = deepcopy(original.items)
    random.shuffle(scrambled_items)

    # Shuffle choices within each MCQ question
    if original.kind == AssessmentKind.mcq:
        for item in scrambled_items:
            choices = item["choices"]
            old_answer_idx = item["answer_index"]
            old_answer = choices[old_answer_idx]
            random.shuffle(choices)
            new_answer_idx = choices.index(old_answer)
            item["answer_index"] = new_answer_idx
            item["choices"] = choices

    scrambled = Assessment(
        owner_id=original.owner_id,
        curriculum_id=original.curriculum_id,
        title=f"{original.title} (Scrambled)",
        kind=original.kind,
        topic=original.topic,
        bloom_level=original.bloom_level,
        items=scrambled_items,
        parent_id=original.id,
        action_origin="scramble",
        generation_params=original.generation_params,
    )
    session.add(scrambled)
    session.commit()
    session.refresh(scrambled)
    return scrambled


def _regenerate_worker(
    original_id: int,
    generation_params: dict,
    user_id: int,
    job_id: str,
) -> dict:
    """Replay generation pipeline with stored parameters."""

    def _progress(stage: str, message: str, pct: int) -> None:
        jobs.update_progress(job_id, stage, message, pct)

    mode = generation_params.get("mode", "standard")
    _progress("preparing", f"Regenerating ({mode})…", 5)

    with Session(engine) as session:
        original = session.get(Assessment, original_id)
        if not original:
            raise ValueError("Original test not found")

        kind_str = generation_params.get("kind", original.kind.value)
        kind = AssessmentKind(kind_str)

        if mode == "standard":
            topic = generation_params["topic"]
            bloom_level = generation_params["bloom_level"]
            num_questions = generation_params["num_questions"]
            curriculum_id = generation_params.get("curriculum_id")

            curriculum = (
                session.get(Curriculum, curriculum_id) if curriculum_id is not None else None
            )
            topic, context = _resolve_topic_context(topic, curriculum)

            prompt = _gen_prompt_for_kind(kind, num_questions, topic, bloom_level, context)

            _progress("generating", "Model is generating questions…", 10)

            def _on_token(tc: int) -> None:
                _progress("generating", f"Generating… ({tc} tokens)", min(10 + tc // 5, 85))

            items = _generate_items_with_retry(kind, prompt, _on_token)
            _progress("parsing", "Parsing questions…", 90)
            title = f"{topic} ({bloom_level})"

        elif mode == "doc_rag":
            source_id = generation_params["source_id"]
            topic = generation_params.get("topic", "")
            bloom_level = generation_params["bloom_level"]
            num_questions = generation_params["num_questions"]
            num_choices = generation_params.get("num_choices", 4)

            source = session.get(Source, source_id)
            if not source or source.owner_id != user_id:
                raise ValueError("Source not found or no longer accessible")
            if source.status != SourceStatus.embedded:
                raise ValueError("Source has not finished embedding.")

            query_text = topic or source.title or "general knowledge"

            _progress("embedding", "Embedding query…", 15)
            vectors = batch_embed([query_text])
            query_vec = vectors[0]

            _progress("searching", "Searching source content…", 25)
            chunks_raw = vectorstore_search(query_vec, source_id=source_id, k=15, max_distance=1.5)
            if not chunks_raw:
                raise ValueError("No relevant content found in the source.")

            chunks_text = "\n\n".join(c["text"] for c in chunks_raw)
            kind_label = {
                "mcq": "multiple-choice",
                "short_answer": "short-answer",
                "essay": "essay",
            }.get(kind.value, "multiple-choice")
            prompt = (
                f"Generate {num_questions} {kind_label} questions on '{query_text}' "
                f"at Bloom's level '{bloom_level}'. Ground all questions in the provided source material."
            )
            sys_prompt = _rag_system_prompt_for_kind(kind, chunks_text, num_choices)

            _progress("generating", "Model is generating questions…", 35)

            def _on_token(tc: int) -> None:
                _progress("generating", f"Generating… ({tc} tokens)", min(35 + tc // 5, 85))

            raw_text = generate_json_stream(
                prompt,
                role=ModelRole.fast,
                system=sys_prompt,
                on_token=_on_token,
            )

            _progress("parsing", "Parsing questions…", 90)
            parsed = extract_json(raw_text) or {}
            items = _normalize_for_kind(kind, parsed)
            title = f"{topic or source.title} from {source.title} ({bloom_level})"

        else:
            raise ValueError(
                f"Cannot regenerate tests created from CSV uploads (mode='{mode}'). "
                "Use Retake or Scramble instead."
            )

        if not items:
            raise ValueError("Model did not return usable questions; try again.")

        _progress("saving", "Saving regenerated test…", 95)
        assessment = Assessment(
            owner_id=user_id,
            curriculum_id=original.curriculum_id,
            title=f"{title} (Regenerated)",
            kind=original.kind,
            topic=original.topic,
            bloom_level=original.bloom_level,
            items=items,
            parent_id=original_id,
            action_origin="regenerate",
            generation_params=generation_params,
        )
        session.add(assessment)
        session.commit()
        session.refresh(assessment)
        return _assessment_to_dict(assessment)


@router.post("/{test_id}/regenerate/async", status_code=status.HTTP_202_ACCEPTED)
def regenerate_test_async(
    test_id: int,
    user: User = Depends(require_budget("test")),
    session: Session = Depends(get_session),
) -> dict:
    """Regenerate a test using the original generation parameters."""
    original = session.get(Assessment, test_id)
    if not original or original.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test not found")

    if not original.generation_params:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot regenerate: this test was created before generation parameters were tracked.",
        )

    if original.generation_params.get("mode") == "csv":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot regenerate CSV-imported tests. Use Retake or Scramble instead.",
        )

    job_id = jobs.create()
    jobs.run_async(
        job_id,
        lambda jid=job_id: _regenerate_worker(
            test_id,
            original.generation_params,
            user.id,
            jid,
        ),
    )
    return {"job_id": job_id, "status": "pending"}


@router.post("/csv-preview")
def preview_csv(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
) -> dict:
    """Preview CSV file: parse and return (question, answer) pairs without generating."""
    try:
        content = file.file.read().decode("utf-8")
        pairs = parse_qa_csv(content)
        return {
            "pairs": [{"question": q, "answer": a} for q, a in pairs],
            "count": len(pairs),
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to parse CSV: {str(e)}")


@router.post("/generate-from-csv", response_model=TestRead, status_code=status.HTTP_201_CREATED)
def generate_from_csv(
    file: UploadFile = File(...),
    mode: str = Form("distractors"),
    num_distractors: int = Form(3),
    num_choices: int = Form(4),
    num_extra_questions: int = Form(0),
    topic: str = Form(""),
    user: User = Depends(require_budget("test")),
    session: Session = Depends(get_session),
) -> Assessment:
    """Generate MCQ test from CSV file.

    Modes:
    - "distractors": Generate plausible wrong answers for given Q+A pairs (uses professor model).
    - "full_suite": Generate all choices for each Q+A pair + optional extra questions (uses fast model).
    """
    if mode not in ("distractors", "full_suite"):
        raise HTTPException(status_code=400, detail="mode must be 'distractors' or 'full_suite'")

    if num_distractors < 1 or num_distractors > 7:
        raise HTTPException(status_code=400, detail="num_distractors must be 1-7")

    if num_choices < 2 or num_choices > 8:
        raise HTTPException(status_code=400, detail="num_choices must be 2-8")

    try:
        content = file.file.read().decode("utf-8")
        pairs = parse_qa_csv(content)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to parse CSV: {str(e)}")

    # Batch pairs into groups of ~20 to avoid context overflow
    batch_size = 20
    all_items = []
    for i in range(0, len(pairs), batch_size):
        batch = pairs[i : i + batch_size]

        if mode == "distractors":
            # Format Q+A for distractor generation
            qa_text = "\n".join(f"- Question: {q}\n  Correct answer: {a}" for q, a in batch)
            sys_prompt = DISTRACTOR_GEN_SYSTEM.format(n=num_distractors)
            user_prompt = f"Generate {num_distractors} plausible distractors for each:\n\n{qa_text}"
            raw_text = generate_json(user_prompt, role=ModelRole.professor, system=sys_prompt)
        else:  # full_suite
            # Format Q+A for full suite generation
            qa_text = "\n".join(f"- Question: {q}\n  Correct answer: {a}" for q, a in batch)
            extra_instruction = (
                f"Additionally, generate {num_extra_questions} new original questions on the same topic."
                if num_extra_questions > 0
                else "Do not generate additional questions."
            )
            sys_prompt = CSV_FULL_SUITE_SYSTEM.format(
                num_choices=num_choices, extra_instruction=extra_instruction
            )
            user_prompt = f"Generate complete MCQ items:\n\n{qa_text}"
            raw_text = generate_json(user_prompt, role=ModelRole.fast, system=sys_prompt)

        parsed = extract_json(raw_text) or {}
        batch_items = _normalize_items(parsed)
        all_items.extend(batch_items)

    if not all_items:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Model did not return usable questions; try again.",
        )

    # Use filename or topic for title
    title_prefix = topic or file.filename or "CSV Import"
    assessment_title = f"{title_prefix} ({mode})"

    assessment = Assessment(
        owner_id=user.id,
        curriculum_id=None,
        title=assessment_title,
        kind=AssessmentKind.mcq,
        topic=topic or "CSV",
        bloom_level="understand",  # CSV mode doesn't specify Bloom level
        items=all_items,
        action_origin="original",
        generation_params={
            "mode": "csv",
            "topic": topic or "CSV",
            "csv_mode": mode,
            "num_distractors": num_distractors,
            "num_choices": num_choices,
            "num_extra_questions": num_extra_questions,
        },
    )
    session.add(assessment)
    session.commit()
    session.refresh(assessment)
    return assessment


@router.post("/generate-from-source", response_model=TestRead, status_code=status.HTTP_201_CREATED)
def generate_from_source(
    payload: TestGenerateFromSourceRequest,
    user: User = Depends(require_budget("test")),
    session: Session = Depends(get_session),
) -> Assessment:
    """Generate test from an embedded document source via RAG."""
    source = session.get(Source, payload.source_id)
    if not source or source.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Source not found")

    if source.status != SourceStatus.embedded:
        raise HTTPException(
            status_code=400,
            detail="Source has not finished embedding; try again in a moment.",
        )

    query_text = payload.topic or source.title or "general knowledge"

    try:
        vectors = batch_embed([query_text])
        query_vec = vectors[0]
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Embedding failed: {str(e)}")

    chunks_raw = vectorstore_search(query_vec, source_id=payload.source_id, k=15, max_distance=1.5)

    if not chunks_raw:
        raise HTTPException(
            status_code=400,
            detail="No relevant content found in the source; the source may be too thin.",
        )

    chunks_text = "\n\n".join(c["text"] for c in chunks_raw)
    kind = payload.kind
    kind_label = {"mcq": "multiple-choice", "short_answer": "short-answer", "essay": "essay"}.get(
        kind.value, "multiple-choice"
    )
    prompt = (
        f"Generate {payload.num_questions} {kind_label} questions on '{query_text}' "
        f"at Bloom's level '{payload.bloom_level}'. Ground all questions in the provided source material."
    )
    sys_prompt = _rag_system_prompt_for_kind(kind, chunks_text, payload.num_choices)

    raw_text = generate_json(prompt, role=ModelRole.fast, system=sys_prompt)
    parsed = extract_json(raw_text) or {}
    items = _normalize_for_kind(kind, parsed)

    if not items:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Model did not return usable questions; try again.",
        )

    title = f"{payload.topic or source.title} from {source.title} ({payload.bloom_level})"

    assessment = Assessment(
        owner_id=user.id,
        curriculum_id=None,
        title=title,
        kind=kind,
        topic=payload.topic or source.title,
        bloom_level=payload.bloom_level,
        items=items,
        action_origin="original",
        generation_params={
            "mode": "doc_rag",
            "kind": kind.value,
            "source_id": payload.source_id,
            "topic": payload.topic or source.title,
            "bloom_level": payload.bloom_level,
            "num_questions": payload.num_questions,
            "num_choices": payload.num_choices,
        },
    )
    session.add(assessment)
    session.commit()
    session.refresh(assessment)
    return assessment
