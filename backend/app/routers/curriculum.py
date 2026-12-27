"""Curriculum Designer: conversational co-creation + CRUD.

The /design/turn endpoint drives the chat; when the model emits <CURRICULUM> +
JSON we return that structure so the client can preview and then save it via the
normal create/update endpoints. Every turn is auto-persisted to a Session record.
"""

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlmodel import Session, select

from .. import build_debug
from ..activity_log import log_activity
from ..budgets import effective_storage_quota_mb
from ..curriculum_log import CurriculumLogger, log_to_file
from ..curriculum_structure import check_structure, last_good_structure
from ..database import engine, get_session
from ..jobs import jobs
from ..lesson_identity import ensure_lesson_uids, reconcile_lessons
from ..llm_parse import extract_json, extract_tagged, split_on_token, strip_reasoning
from ..models import (
    Assessment,
    BulletinItem,
    Curriculum,
    CurriculumLog,
    Lesson,
    LessonAsset,
    ReviewCard,
    SessionType,
    Source,
    SourceOrigin,
    User,
    utcnow,
)
from ..models import (
    Session as ChatSession,
)
from ..ollama_client import (
    ModelRole,
    chat_stream_to_result,
    chat_with_meta,
    generate_json_stream,
    resolve_model,
)
from ..prompts import (
    CURRICULUM_FROM_SOURCES,
    CURRICULUM_REPLICATE,
    CURRICULUM_SYSTEM,
    FINALIZE_SYSTEM,
    format_learning_profile,
    learning_profile_directive,
)
from ..readiness import apply_profile as apply_profile_readiness
from ..readiness import normalize as normalize_readiness
from ..schemas import (
    CurriculumCreate,
    CurriculumDesignReply,
    CurriculumDesignTurn,
    CurriculumFromSources,
    CurriculumRead,
    CurriculumUpdate,
)
from ..security import get_current_user, require_budget
from ..source_feed import _SUMMARIZE_SYSTEM, CHAR_BUDGET, prepare_sources, render_for_prompt

router = APIRouter(prefix="/api/curricula", tags=["curriculum"])

# Shown when the model returns only tag blocks (no conversational prose) so the
# chat never displays raw <READINESS>/<CURRICULUM> markup to the learner.
_EMPTY_TURN_REPLY = (
    "Got it — I've updated the readiness above. Tell me more, or hit "
    "**Build curriculum** when you're ready."
)


# Appended server-side when a finalize request does not end on a learner turn (an API client
# that sends the transcript as it stands). Ollama's JSON mode fails to start on an assistant
# prefill, which surfaced as a 500.
_FINALIZE_NUDGE = "That is everything. Output the complete curriculum JSON now."


def _enrich_message(msg: dict, **extra: object) -> dict:
    """Add timestamp and optional metadata to a message dict."""
    enriched = {"role": msg["role"], "content": msg["content"], "timestamp": utcnow().isoformat()}
    enriched.update({k: v for k, v in extra.items() if v is not None})
    return enriched


# ── Phase 3: per-turn source awareness ──────────────────────────────────────
_MANIFEST_HEAD_CHARS = 1200  # excerpt shown per source
_MANIFEST_TOTAL_BUDGET = 6_000  # cap across all sources so the chat stays fast

# lucent: cheap head-excerpt manifest (no per-turn LLM calls) — the architect sees
#   enough to reference/route each source while conversing. Full map-reduce synthesis
#   over complete source text stays at finalize (deep model), not per turn.


def _load_attached(db: Session, user: User, source_ids: list[int]) -> list[Source]:
    """Owner-scoped sources (de-duped, order preserved) that have usable text."""
    out: list[Source] = []
    for sid in dict.fromkeys(source_ids):
        s = db.get(Source, sid)
        if s and s.owner_id == user.id and s.extracted_text and s.extracted_text.strip():
            out.append(s)
    return out


def _render_attached_manifest(sources: list[Source]) -> str:
    """Bounded plain-text manifest of attached materials for the system prompt."""
    parts: list[str] = []
    budget = _MANIFEST_TOTAL_BUDGET
    for i, s in enumerate(sources, 1):
        if s.origin == SourceOrigin.web:
            score = (s.credibility or {}).get("score")
            origin = (
                f"web source (credibility {score:.2f})"
                if isinstance(score, (int, float))
                else "web source"
            )
        else:
            origin = "learner upload"
        url = f" <{s.url}>" if s.url else ""
        text = (s.extracted_text or "").strip()
        head = text[: max(0, min(_MANIFEST_HEAD_CHARS, budget))]
        budget -= len(head)
        more = " …[more in full source]" if len(text) > len(head) else ""
        parts.append(
            f"### Material {i}: {s.title} — {origin}{url} ({len(text):,} chars)\n{head}{more}"
        )
        if budget <= 0 and i < len(sources):
            parts.append(f"…[{len(sources) - i} more attached source(s) omitted from this preview]")
            break
    return "\n\n".join(parts)


def _clean_research_proposal(raw: object) -> Optional[dict]:
    """Validate a parsed <RESEARCH> block into {query, reason} or None."""
    if not isinstance(raw, dict):
        return None
    query = str(raw.get("query", "")).strip()
    if not query:
        return None
    return {"query": query[:300], "reason": str(raw.get("reason", "")).strip()[:300]}


# ── Phase 4: unified synthesis + per-lesson attribution ─────────────────────
def _render_conversation(messages: list[dict]) -> str:
    """Flatten the design dialogue into a transcript for the synthesis prompt."""
    lines: list[str] = []
    for m in messages:
        role = m.get("role", "")
        if role == "system":
            continue
        content = (m.get("content") or "").strip()
        if not content:
            continue
        lines.append(f"{'Learner' if role == 'user' else 'Architect'}: {content}")
    return "\n".join(lines) if lines else "(no conversation captured — synthesize from the sources)"


def _resolve_lesson_sources(structure: object, by_num: dict[int, Source]) -> object:
    """Turn model-emitted lesson `source_refs` (Source numbers) into authoritative
    `sources` objects, sourced from the DB records — never the model's own claims.

    Credibility + URL come from the Source row, so a confidently-wrong model can't
    forge provenance; it can only point at which numbered source it used.
    """
    if not isinstance(structure, dict):
        return structure
    for mod in structure.get("modules", []) or []:
        if not isinstance(mod, dict):
            continue
        for lesson in mod.get("lessons", []) or []:
            if not isinstance(lesson, dict):
                continue
            refs = lesson.pop("source_refs", None) or []
            resolved: list[dict] = []
            seen: set[int] = set()
            for r in refs:
                try:
                    n = int(r)
                except (TypeError, ValueError):
                    continue
                src = by_num.get(n)
                if not src or src.id in seen:
                    continue
                seen.add(src.id)
                score = (src.credibility or {}).get("score") if src.credibility else None
                resolved.append(
                    {"source_id": src.id, "title": src.title, "url": src.url, "credibility": score}
                )
            if resolved:
                lesson["sources"] = resolved
    return structure


def _fallback_research_proposal(
    subject: str, readiness: dict, attached: list, history: list[dict]
) -> Optional[dict]:
    """A deterministic <RESEARCH> proposal for models that never emit one.

    Small local models propose web research rarely or only at the very end, and the
    learner then has to find the manual research box. Once the interview is ready and
    nothing is attached, offer a search for the stated subject, once per conversation.
    The learner still accepts or ignores it, exactly like a model-written proposal.
    """
    subject = subject.strip()
    if not subject or attached or not readiness.get("ready"):
        return None
    if any(m.get("research_proposal") for m in history):
        return None
    return {
        "query": subject[:300],
        "reason": "No sources are attached yet. Searching the web for this subject gives "
        "the curriculum something to be grounded in.",
    }


_FALLBACK_NOTE = (
    "The build came back malformed twice, so I kept the last complete outline from our "
    "conversation. Review it on the right, ask for changes in chat, then save."
)
_INVALID_NOTE = "⚠️ The outline the model returned looks incomplete: "


def _last_good_draft(db: Session, user: User, session_id: Optional[int]) -> Optional[dict]:
    """Newest well-formed outline stored in this learner's design session, if any."""
    if not session_id:
        return None
    chat_session = db.get(ChatSession, session_id)
    if not chat_session or chat_session.owner_id != user.id:
        return None
    return last_good_structure(chat_session.messages)


def _owned(session: Session, curriculum_id: int, user: User) -> Curriculum:
    curr = session.get(Curriculum, curriculum_id)
    if not curr or curr.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Curriculum not found")
    return curr


@router.post("/design/turn", response_model=CurriculumDesignReply)
def design_turn(
    payload: CurriculumDesignTurn,
    user: User = Depends(require_budget("professor")),
    db: Session = Depends(get_session),
) -> CurriculumDesignReply:
    logger = CurriculumLogger(
        "design_turn",
        user.id,
        subject=payload.subject,
        message_count=len(payload.messages),
        source_count=len(payload.source_ids),
    )
    logger.checkpoint("start")

    try:
        system = FINALIZE_SYSTEM if payload.finalize else CURRICULUM_SYSTEM
        if payload.subject:
            system += f"\n\nThe learner wants to build a curriculum about: {payload.subject}."
        if not payload.finalize:
            system += learning_profile_directive(user.learning_profile)

        # Phase 3: make the architect aware of attached materials this turn.
        attached = _load_attached(db, user, payload.source_ids)
        logger.checkpoint("sources_loaded", attached_count=len(attached))
        if attached:
            system += "\n\n## Materials the learner has attached\n" + _render_attached_manifest(
                attached
            )

        messages = [{"role": "system", "content": system}, *payload.messages]
        if payload.finalize and (
            not payload.messages or payload.messages[-1].get("role") != "user"
        ):
            messages.append({"role": "user", "content": _FINALIZE_NUDGE})
        logger.checkpoint(
            "prompt_prepared", system_len=len(system), forced_finalize=payload.finalize
        )

        # Verbose capture only on the build (finalize) path; normal turns stay quiet.
        if payload.finalize:
            build_debug.event(
                "FINALIZE START (no-sources)",
                user_id=user.id,
                subject=payload.subject,
                model=resolve_model(ModelRole.fast),
            )
            build_debug.prompt(
                "design_turn_finalize", messages, model=resolve_model(ModelRole.fast)
            )

        # Finalize is a STRUCTURED-OUTPUT task: force JSON mode + disable thinking so a
        # reasoning model can't ramble into a draft-in-<think> or emit broken JSON.
        # Normal turns stay free-form (they carry prose + <READINESS>/<RESEARCH> tags).
        # Thinking off for the whole designer flow: the interview and the build are
        # both structured tasks, and CoT on this fast model produced empty-prose turns
        # (only a <READINESS> tag) and token runaway. JSON mode is finalize-only.
        # The qwen3.5 Modelfile ships presence_penalty=1.5 + temperature=1 —
        # fine for chat, degenerative on long JSON (repeated keys get penalized
        # into word-salad). Override sampling on the build only.
        result = chat_with_meta(
            messages,
            role=ModelRole.fast,
            json_mode=payload.finalize,
            think=False,
            options={"temperature": 0.6, "presence_penalty": 0.0} if payload.finalize else None,
        )
        if payload.finalize:
            build_debug.response(
                "design_turn_finalize",
                result.content,
                model=result.model,
                prompt_tokens=result.prompt_eval_count,
                gen_tokens=result.eval_count,
                duration_ms=result.duration_ms,
            )
        logger.llm_call(
            "design_turn",
            result.model,
            result.prompt_eval_count,
            result.eval_count,
            result.duration_ms,
            input_summary=payload.messages[-1].get("content", "")[:100]
            if payload.messages
            else None,
        )

        if payload.finalize:
            # JSON mode → the whole reply is the curriculum object. No tags/prose.
            structure = extract_json(strip_reasoning(result.content))
            build_debug.parsed("design_turn_finalize", structure=structure, prose="")
            prose = ""
            problems = check_structure(structure)
            if problems:
                # A small model can return JSON that parses but is not a curriculum
                # (a lesson emitted as a module, modules with no lessons). Ask once with the
                # errors, then fall back to the last well-formed draft of this conversation,
                # and only then hand back what we have, with a warning the learner sees.
                logger.checkpoint("structure_invalid", problems=problems[:5])
                retry = chat_with_meta(
                    [
                        *messages,
                        {"role": "assistant", "content": result.content},
                        {
                            "role": "user",
                            "content": "That JSON is not a usable curriculum: "
                            + "; ".join(problems[:6])
                            + ". Return the complete corrected curriculum JSON only. Every "
                            "module needs a title and a list of lessons; every lesson needs "
                            "a title and a list of objectives.",
                        },
                    ],
                    role=ModelRole.fast,
                    json_mode=True,
                    think=False,
                    options={"temperature": 0.3, "presence_penalty": 0.0},
                )
                structure = extract_json(strip_reasoning(retry.content))
                problems = check_structure(structure)
                if problems:
                    kept = _last_good_draft(db, user, payload.session_id)
                    if kept is not None:
                        structure, prose = kept, _FALLBACK_NOTE
                    else:
                        prose = _INVALID_NOTE + "; ".join(problems[:4]) + "."
            readiness = normalize_readiness(None, payload.messages, payload.subject)
            research_proposal = None
        else:
            # Order-independent extraction: local models reorder these blocks and sometimes
            # wrap them in closing tags, which collapses a positional split. extract_tagged
            # pulls each token's JSON wherever it sits and returns clean prose.
            prose, tags = extract_tagged(
                result.content, ("<CURRICULUM>", "<RESEARCH>", "<READINESS>")
            )
            structure = tags["<CURRICULUM>"]
            readiness = normalize_readiness(tags["<READINESS>"], payload.messages, payload.subject)
            readiness = apply_profile_readiness(readiness, user.learning_profile)
            research_proposal = _clean_research_proposal(tags["<RESEARCH>"])
        logger.checkpoint("response_parsed", structure_present=structure is not None)

        # The model sometimes emits ONLY a <READINESS>/tag block with no prose (or hides
        # its whole reply inside a stripped <think>). Never surface raw tags — show a
        # friendly nudge instead so the chat always reads sensibly.
        reply_text = prose if prose.strip() else _EMPTY_TURN_REPLY

        # ── Session persistence ──────────────────────────────────────────────
        if payload.session_id:
            chat_session = db.get(ChatSession, payload.session_id)
            if not chat_session or chat_session.owner_id != user.id:
                chat_session = None
        else:
            chat_session = None

        if chat_session is None:
            chat_session = ChatSession(
                owner_id=user.id,
                session_type=SessionType.design,
                title=f"Design: {payload.subject}" if payload.subject else "Curriculum Design",
                messages=[_enrich_message(m) for m in payload.messages],
            )
            db.add(chat_session)
            db.flush()
        else:
            existing_count = len(chat_session.messages)
            new_user_msgs = payload.messages[existing_count:]
            updated = list(chat_session.messages)
            for m in new_user_msgs:
                updated.append(_enrich_message(m))
            chat_session.messages = updated

        if research_proposal is None and not payload.finalize:
            research_proposal = _fallback_research_proposal(
                payload.subject, readiness, attached, chat_session.messages
            )
        assistant_msg = _enrich_message(
            {"role": "assistant", "content": reply_text},
            model=result.model,
            tokens_generated=result.eval_count,
            tokens_prompt=result.prompt_eval_count,
            duration_ms=result.duration_ms,
            structure_snapshot=structure,
            readiness=readiness,
            research_proposal=research_proposal,
        )
        chat_session.messages = [*chat_session.messages, assistant_msg]
        chat_session.updated_at = utcnow()
        db.add(chat_session)
        db.commit()
        db.refresh(chat_session)
        logger.checkpoint(
            "session_persisted",
            session_id=chat_session.id,
            message_count=len(chat_session.messages),
        )

        log_activity(
            db,
            user.id,
            action="design_turn",
            resource_type="session",
            resource_id=chat_session.id,
            description=f"Curriculum design turn ({len(chat_session.messages)} messages)",
            extra_data={
                "subject": payload.subject,
                "has_structure": structure is not None,
                "attached": [s.id for s in attached],
                "proposed_research": bool(research_proposal),
            },
        )

        summary = logger.finish(
            result=prose or result.content,
            structure_generated=structure is not None,
            curriculum_id=None,  # design_turn doesn't have curriculum_id yet
        )
        log_to_file(summary, db)

        return CurriculumDesignReply(
            reply=reply_text,
            structure=structure,
            session_id=chat_session.id,
            readiness=readiness,
            research_proposal=research_proposal,
        )

    except Exception as e:
        build_debug.error("design_turn", e)
        summary = logger.finish(error=str(e))
        log_to_file(summary, db)
        raise


def _synthesize_from_sources(
    payload: CurriculumFromSources,
    user_id: int,
    source_ids: list[int],
    job_id: str | None = None,
) -> CurriculumDesignReply:
    """Background worker for curriculum synthesis from sources."""
    logger = CurriculumLogger(
        "synthesize_from_sources",
        user_id,
        subject=payload.subject,
        source_count=len(source_ids),
    )
    logger.checkpoint("start")

    def _progress(stage: str, message: str, pct: int) -> None:
        if job_id:
            jobs.update_progress(job_id, stage, message, pct)

    try:
        with Session(engine) as db:
            user = db.get(User, user_id)
            if not user:
                raise ValueError("User not found")

            _progress("loading_sources", f"Loading {len(source_ids)} source(s)…", 5)

            # Owner-scoped load; require non-empty extracted text
            sources: list[tuple[int, str, str]] = []
            src_objs: list[Source] = []
            skipped: list[str] = []
            for sid in dict.fromkeys(source_ids):
                src = db.get(Source, sid)
                if not src or src.owner_id != user.id:
                    raise ValueError(f"Source {sid} not found")
                if src.extracted_text and src.extracted_text.strip():
                    sources.append((src.id, src.title, src.extracted_text))
                    src_objs.append(src)
                else:
                    skipped.append(src.title)

            if not sources:
                raise ValueError("None of the selected sources have extracted text to build from.")

            logger.checkpoint("sources_loaded", loaded=len(sources), skipped=len(skipped))

            if payload.replicate:
                # Verbatim structure extraction: no summarize step (a summarized
                # outline breaks fidelity), no lesson source stamping (the syllabus
                # has no lesson content — stamping it would suppress gap-fill).
                src_id, src_title, src_text = sources[0]
                text = src_text[:CHAR_BUDGET]
                truncated = len(src_text) > CHAR_BUDGET
                _progress("extracting", "Extracting the document's structure verbatim…", 35)
                system = CURRICULUM_REPLICATE.format(
                    document=text,
                    guidance=payload.guidance or "(none)",
                )
                user_msg = "Transcribe this document's structure into the curriculum JSON now."
                # lucent: fast model suffices for transcription; swap to
                #   ModelRole.professor if long-syllabus fidelity disappoints.
                model_name = resolve_model(ModelRole.fast)
                extract_messages = [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user_msg},
                ]
                build_debug.event(
                    "REPLICATE START", user_id=user_id, source_id=src_id, model=model_name
                )
                build_debug.prompt("replicate_extract", extract_messages, model=model_name)

                def _on_json_token(token_count: int) -> None:
                    pct = min(40 + token_count // 10, 89)
                    _progress("extracting", f"Extracting structure… ({token_count} tokens)", pct)

                raw = generate_json_stream(
                    user_msg,
                    role=ModelRole.fast,
                    system=system,
                    options={"temperature": 0.2},
                    on_token=_on_json_token,
                )
                build_debug.response("replicate_extract", raw, model=model_name)

                _progress("parsing", "Parsing extracted structure…", 92)
                structure = extract_json(raw)
                build_debug.parsed("replicate_extract", structure=structure)
                logger.checkpoint(
                    "structure_extracted",
                    modules_count=len(structure.get("modules", [])) if structure else 0,
                )

                modules = structure.get("modules", []) if structure else []
                lessons = [l for m in modules for l in m.get("lessons", [])]
                bare = sum(1 for l in lessons if not l.get("objectives"))
                parts = [
                    f"Extracted {len(modules)} module(s) and {len(lessons)} lesson(s) "
                    f"mirroring “{src_title}”."
                ]
                if bare:
                    parts.append(
                        f"{bare} lesson(s) have no descriptions in the document — "
                        "web research will fill them at compile."
                    )
                if truncated:
                    parts.append(
                        "⚠️ The document exceeded the extraction budget and was "
                        "truncated — check that the final modules aren't missing."
                    )
                parts.append(
                    "Review the structure on the right — it should mirror your "
                    "document exactly. Fix anything via chat, then save."
                )
                reply_text = " ".join(parts)

                seed = f"Replicate the structure of: {src_title}." + (
                    f" Guidance: {payload.guidance}" if payload.guidance else ""
                )
                session_title = f"Replicate: {src_title}"
                msg_meta: dict = {"model": model_name}
                summarized_ids: list[int] = []
                action = "design_replicate"
                description = f"Curriculum structure replicated from “{src_title}”"
            else:
                _progress("summarizing", f"Preparing {len(sources)} source(s)…", 15)

                # Map step (fast model, streamed to avoid read-timeout on slow
                # prompt eval / model swap) then deep synthesis (professor model)
                def _summarize(text: str) -> str:
                    result = chat_stream_to_result(
                        [
                            {"role": "system", "content": _SUMMARIZE_SYSTEM},
                            {"role": "user", "content": text},
                        ],
                        role=ModelRole.fast,
                    )
                    return result.content

                def _source_progress(current: int, total: int, title: str) -> None:
                    pct = 15 + int((current / max(total, 1)) * 20)
                    short = title[:60] + "…" if len(title) > 60 else title
                    _progress("summarizing", f"Summarizing source {current}/{total}: {short}", pct)

                fed = prepare_sources(
                    sources, summarize=_summarize, on_source_progress=_source_progress
                )
                logger.checkpoint(
                    "sources_summarized", summarized_count=len([f for f in fed if f.summarized])
                )
                by_num = {i: s for i, s in enumerate(src_objs, 1)}

                _progress("preparing_prompt", "Preparing synthesis prompt…", 35)
                system = CURRICULUM_FROM_SOURCES.format(
                    conversation=_render_conversation(payload.messages),
                    profile=format_learning_profile(user.learning_profile),
                    sources=render_for_prompt(fed),
                    guidance=payload.guidance or "(none provided)",
                )
                user_msg = "Synthesize the curriculum now, weaving the conversation with the sources, and output the <CURRICULUM> JSON."
                if payload.subject:
                    user_msg = f"Subject focus: {payload.subject}. {user_msg}"

                logger.checkpoint(
                    "synthesis_prompt_ready", system_len=len(system), user_msg_len=len(user_msg)
                )
                _progress(
                    "generating",
                    "Starting professor model — analyzing your sources (this can take several minutes)…",
                    38,
                )

                def _on_token(_text: str, token_count: int) -> None:
                    pct = min(40 + int(token_count / 10), 89)
                    _progress(
                        "generating",
                        f"Professor is building your curriculum… ({token_count} tokens generated)",
                        pct,
                    )

                synth_messages = [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user_msg},
                ]
                build_debug.event(
                    "SYNTHESIS START (from-sources)",
                    user_id=user_id,
                    subject=payload.subject,
                    sources=len(sources),
                    model=resolve_model(ModelRole.professor),
                )
                build_debug.prompt(
                    "deep_synthesis", synth_messages, model=resolve_model(ModelRole.professor)
                )

                result = chat_stream_to_result(
                    synth_messages,
                    role=ModelRole.professor,
                    on_token=_on_token,
                )
                build_debug.response(
                    "deep_synthesis",
                    result.content,
                    model=result.model,
                    prompt_tokens=result.prompt_eval_count,
                    gen_tokens=result.eval_count,
                    duration_ms=result.duration_ms,
                )
                logger.llm_call(
                    "deep_synthesis",
                    result.model,
                    result.prompt_eval_count,
                    result.eval_count,
                    result.duration_ms,
                )

                _progress("parsing", "Parsing curriculum structure…", 92)
                prose, structure = split_on_token(result.content, "<CURRICULUM>")
                build_debug.parsed("deep_synthesis", structure=structure, prose=prose)
                structure = _resolve_lesson_sources(structure, by_num)
                problems = check_structure(structure)
                if problems:
                    logger.checkpoint("structure_invalid", problems=problems[:5])
                    prose = (
                        prose + f"\n\n{_INVALID_NOTE}{'; '.join(problems[:4])}. "
                        "Ask in chat to fix it, or build again."
                    ).strip()
                logger.checkpoint(
                    "structure_resolved",
                    modules_count=len(structure.get("modules", [])) if structure else 0,
                )

                if skipped:
                    prose = (
                        prose + f"\n\n(Skipped {len(skipped)} source(s) with no extractable text: "
                        f"{', '.join(skipped)}.)"
                    ).strip()

                reply_text = prose or result.content
                seed = (
                    f"Build a curriculum from {len(sources)} source(s): "
                    f"{', '.join(t for _, t, _ in sources)}."
                    + (f" Guidance: {payload.guidance}" if payload.guidance else "")
                )
                session_title = (
                    f"From sources: {payload.subject}"
                    if payload.subject
                    else "Curriculum from sources"
                )
                msg_meta = {
                    "model": result.model,
                    "tokens_generated": result.eval_count,
                    "tokens_prompt": result.prompt_eval_count,
                    "duration_ms": result.duration_ms,
                }
                summarized_ids = [f.source_id for f in fed if f.summarized]
                action = "design_from_sources"
                description = f"Curriculum synthesized from {len(sources)} source(s)"
                model_name = result.model

            _progress("saving", "Saving session…", 95)

            # Persist the design session
            chat_session = ChatSession(
                owner_id=user.id,
                session_type=SessionType.design,
                title=session_title,
                messages=[_enrich_message({"role": "user", "content": seed})],
            )
            db.add(chat_session)
            db.flush()
            assistant_msg = _enrich_message(
                {"role": "assistant", "content": reply_text},
                structure_snapshot=structure,
                **msg_meta,
            )
            chat_session.messages = [*chat_session.messages, assistant_msg]
            chat_session.updated_at = utcnow()
            db.add(chat_session)
            db.commit()
            db.refresh(chat_session)
            logger.checkpoint(
                "session_persisted",
                session_id=chat_session.id,
                message_count=len(chat_session.messages),
            )

            log_activity(
                db,
                user.id,
                action=action,
                resource_type="session",
                resource_id=chat_session.id,
                description=description,
                extra_data={
                    "source_ids": [s[0] for s in sources],
                    "summarized": summarized_ids,
                    "model": model_name,
                    "has_structure": structure is not None,
                },
            )

            summary = logger.finish(
                result=reply_text,
                structure_generated=structure is not None,
                curriculum_id=None,
            )
            log_to_file(summary, db)

            return CurriculumDesignReply(
                reply=reply_text,
                structure=structure,
                session_id=chat_session.id,
            )

    except Exception as e:
        build_debug.error("synthesize_from_sources", e)
        summary = logger.finish(error=str(e))
        try:
            log_to_file(summary, db)
        except Exception:
            pass
        raise


@router.post("/design/from-sources/async", response_model=dict)
def design_from_sources_async(
    payload: CurriculumFromSources,
    user: User = Depends(require_budget("professor")),
) -> dict:
    """Start async curriculum synthesis, return job ID for polling."""
    if not payload.source_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No sources selected")
    if payload.replicate and len(payload.source_ids) != 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Replicate mode takes exactly one document",
        )

    job_id = jobs.create()
    jobs.run_async(
        job_id,
        lambda jid=job_id: _synthesize_from_sources(
            payload, user.id, payload.source_ids, job_id=jid
        ),
    )
    return {"job_id": job_id, "status": "pending"}


@router.get("/design/from-sources/job/{job_id}", response_model=dict)
def get_synthesis_job(job_id: str) -> dict:
    """Poll status of async curriculum synthesis."""
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return job.to_dict()


@router.post("/design/from-sources", response_model=CurriculumDesignReply)
def design_from_sources(
    payload: CurriculumFromSources,
    user: User = Depends(require_budget("professor")),
    db: Session = Depends(get_session),
) -> CurriculumDesignReply:
    """Synchronous synthesis (kept for backward compatibility, but slow).

    For large sources, use POST /design/from-sources/async + polling instead.
    """
    if not payload.source_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No sources selected")
    if payload.replicate and len(payload.source_ids) != 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Replicate mode takes exactly one document",
        )

    return _synthesize_from_sources(payload, user.id, payload.source_ids)


@router.post("", response_model=CurriculumRead, status_code=status.HTTP_201_CREATED)
def create_curriculum(
    payload: CurriculumCreate,
    user: User = Depends(require_budget("curriculum")),
    db: Session = Depends(get_session),
) -> Curriculum:
    curr = Curriculum(
        owner_id=user.id,
        title=payload.title,
        subject=payload.subject,
        description=payload.description,
    )
    db.add(curr)
    db.commit()
    db.refresh(curr)

    # Back-link the design session to this curriculum
    if payload.session_id:
        chat_session = db.get(ChatSession, payload.session_id)
        if chat_session and chat_session.owner_id == user.id:
            chat_session.curriculum_id = curr.id
            chat_session.updated_at = utcnow()
            db.add(chat_session)
            db.commit()

    return curr


@router.get("", response_model=list[CurriculumRead])
def list_curricula(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[Curriculum]:
    return list(session.exec(select(Curriculum).where(Curriculum.owner_id == user.id)).all())


# ── Orphaned design sessions (never finalized into a curriculum) ────────────


@router.get("/design/sessions", response_model=list[dict])
def list_design_sessions(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
):
    rows = db.exec(
        select(ChatSession)
        .where(
            ChatSession.owner_id == user.id,
            ChatSession.session_type == SessionType.design,
            ChatSession.curriculum_id.is_(None),  # type: ignore[union-attr]
        )
        .order_by(ChatSession.updated_at.desc())
    ).all()
    return [
        {
            "id": s.id,
            "title": s.title,
            "message_count": len(s.messages),
            "updated_at": s.updated_at.isoformat(),
        }
        for s in rows
    ]


@router.get("/design/sessions/{session_id}")
def get_design_session(
    session_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
):
    s = db.get(ChatSession, session_id)
    if not s or s.owner_id != user.id or s.session_type != SessionType.design:
        raise HTTPException(status_code=404, detail="Session not found")
    subject = s.title.removeprefix("Design: ").removeprefix("From sources: ")
    return {
        "id": s.id,
        "title": s.title,
        "subject": subject,
        "messages": s.messages,
        "updated_at": s.updated_at.isoformat(),
    }


@router.delete("/design/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_design_session(
    session_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
):
    s = db.get(ChatSession, session_id)
    if not s or s.owner_id != user.id or s.session_type != SessionType.design:
        raise HTTPException(status_code=404, detail="Session not found")
    if s.curriculum_id is not None:
        raise HTTPException(status_code=400, detail="Session is linked to a curriculum")
    db.delete(s)
    db.commit()


@router.get("/{curriculum_id}", response_model=CurriculumRead)
def get_curriculum(
    curriculum_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Curriculum:
    return _owned(session, curriculum_id, user)


@router.put("/{curriculum_id}", response_model=CurriculumRead)
def update_curriculum(
    curriculum_id: int,
    payload: CurriculumUpdate,
    response: Response,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Curriculum:
    curr = _owned(session, curriculum_id, user)
    data = payload.model_dump(exclude_unset=True)
    # Editing the structure bumps the version (in-place versioning per planning).
    if "structure" in data:
        ensure_lesson_uids(data["structure"])
    if "structure" in data and data["structure"] != curr.structure:
        from .learn import compile_active  # local import — avoids router import cycle

        if compile_active(curriculum_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Lesson compilation in progress — retry after it finishes",
            )
        # Re-point compiled lesson rows to their uid's new position; rows whose
        # lesson was removed from the structure are deleted (surfaced in header).
        summary = reconcile_lessons(session, curriculum_id, curr.structure, data["structure"])
        response.headers["X-Lessons-Reconciled"] = json.dumps(summary)
        if summary["deleted"]:
            log_activity(
                session,
                user.id,
                action="reconcile_lessons",
                resource_type="curriculum",
                resource_id=curriculum_id,
                description=f"Structure edit discarded {summary['deleted']} compiled lesson(s), "
                f"moved {summary['moved']}",
            )
        curr.version += 1
    for key, value in data.items():
        setattr(curr, key, value)
    curr.updated_at = utcnow()
    session.add(curr)
    session.commit()
    session.refresh(curr)
    return curr


def purge_curriculum_records(session: Session, curriculum_id: int) -> None:
    """Delete a curriculum's DB rows and uploaded source files.

    Caller is responsible for commit() and for the post-commit sweep
    (gc_media_files/gc_deck_dirs/delete_by_curriculum) — shared by the
    single-curriculum delete endpoint and the admin user-purge endpoint,
    which calls this once per owned curriculum before its own commit.
    """
    # Delete child records before removing the curriculum (no cascade FKs yet).
    session.query(BulletinItem).filter(BulletinItem.curriculum_id == curriculum_id).delete()
    session.query(ReviewCard).filter(ReviewCard.curriculum_id == curriculum_id).delete()
    session.query(Lesson).filter(Lesson.curriculum_id == curriculum_id).delete()
    session.query(ChatSession).filter(ChatSession.curriculum_id == curriculum_id).delete()
    session.query(Assessment).filter(Assessment.curriculum_id == curriculum_id).delete()
    session.query(CurriculumLog).filter(CurriculumLog.curriculum_id == curriculum_id).delete()

    from .sources import UPLOADS_ROOT  # local import — avoids router import cycle

    sources = session.query(Source).filter(Source.curriculum_id == curriculum_id).all()
    for src in sources:
        if src.file_path:
            full_path = UPLOADS_ROOT / src.file_path
            if full_path.exists():
                full_path.unlink()
        session.delete(src)

    curr = session.get(Curriculum, curriculum_id)
    if curr:
        session.delete(curr)


@router.delete("/{curriculum_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_curriculum(
    curriculum_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> None:
    _owned(session, curriculum_id, user)
    purge_curriculum_records(session, curriculum_id)
    session.commit()

    from ..deck_build import gc_deck_dirs
    from ..vectorstore import delete_by_curriculum
    from .learn import gc_media_files  # local import — avoids router import cycle

    gc_media_files()
    gc_deck_dirs()  # decks cascade in the DB; their files do not
    delete_by_curriculum(curriculum_id)  # LanceDB chunks have no DB row to cascade from


@router.get("/storage/stats", response_model=dict)
def get_storage_stats(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    """Get storage usage stats for the current user."""
    curricula = list(session.exec(select(Curriculum).where(Curriculum.owner_id == user.id)))

    # Calculate storage per curriculum
    curriculum_storage = {}
    for c in curricula:
        sources_bytes = session.exec(select(Source).where(Source.curriculum_id == c.id)).all()
        sources_total = sum(s.bytes for s in sources_bytes)

        assets_bytes = session.exec(
            select(LessonAsset).where(LessonAsset.curriculum_id == c.id)
        ).all()
        assets_total = sum(a.bytes for a in assets_bytes)

        curriculum_storage[c.id] = {
            "title": c.title,
            "sources_bytes": sources_total,
            "assets_bytes": assets_total,
            "total_bytes": sources_total + assets_total,
        }

    # Document storage (uploaded files, including orphaned ones)
    all_uploaded_sources = session.exec(
        select(Source).where(Source.owner_id == user.id, Source.origin == SourceOrigin.upload)
    ).all()
    documents_total = sum(s.bytes for s in all_uploaded_sources)

    # Total used storage (curricula + orphaned documents)
    total_used_bytes = (
        sum(cs["total_bytes"] for cs in curriculum_storage.values()) + documents_total
    )
    total_quota_bytes = effective_storage_quota_mb(session, user) * 1024 * 1024

    # Top 5 curricula by storage
    top_curricula = sorted(
        [
            {
                "curriculum_id": cid,
                "title": data["title"],
                "bytes": data["total_bytes"],
            }
            for cid, data in curriculum_storage.items()
            if data["total_bytes"] > 0
        ],
        key=lambda x: x["bytes"],
        reverse=True,
    )[:5]

    return {
        "total_used_bytes": total_used_bytes,
        "total_quota_bytes": total_quota_bytes,
        "percent_used": round(100 * total_used_bytes / total_quota_bytes)
        if total_quota_bytes > 0
        else 0,
        "top_curricula": top_curricula,
        "documents_bytes": documents_total,
    }
