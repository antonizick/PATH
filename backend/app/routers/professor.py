"""Professor Mode: Socratic chat over a curriculum, streamed via SSE.

The Professor runs on the deep-reasoning model (qwen3.6:27b by default). The
endpoint streams tokens as Server-Sent Events so the UI feels live. Every
conversation turn is auto-persisted to a Session record for review.

Phase 2: RAG grounding — embeds the latest user message, retrieves relevant
chunks from the curriculum corpus, and injects them into the system prompt.
When docked in Learn Mode, also receives the current lesson as context.
"""

import json
import logging
import re

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlmodel import Session

from ..activity_log import log_activity
from ..database import engine, get_session
from ..embeddings import EmbeddingError, batch_embed
from ..models import Curriculum, SessionType, User, utcnow
from ..models import Session as ChatSession
from ..ollama_client import ModelRole, chat_stream
from ..prompts import build_professor_system
from ..schemas import ProfessorChat
from ..security import require_budget
from ..vectorstore import search as vs_search

_log = logging.getLogger("path.professor")

router = APIRouter(prefix="/api/professor", tags=["professor"])


def _enrich_message(msg: dict, **extra: object) -> dict:
    enriched = {"role": msg["role"], "content": msg["content"], "timestamp": utcnow().isoformat()}
    enriched.update({k: v for k, v in extra.items() if v is not None})
    return enriched


def _retrieve_rag_chunks(user_message: str, curriculum_id: int | None) -> list[dict]:
    """Embed the user message and retrieve relevant chunks. Best-effort."""
    if not curriculum_id or not user_message.strip():
        return []
    try:
        vecs = batch_embed([user_message])
        # k=5: one conversational turn needs focused grounding, not a wall of
        #   context. max_distance drops weak matches so an off-topic question
        #   doesn't get falsely "grounded" in unrelated chunks.
        # lucent: k=5 / max_distance=1.1 heuristics — see learn.py compile note
        return vs_search(vecs[0], curriculum_id=curriculum_id, k=5, max_distance=1.1) or []
    except (EmbeddingError, Exception) as exc:
        _log.debug("RAG retrieval skipped: %s", exc)
        return []


def _render_rag_context(chunks: list[dict]) -> str:
    lines = []
    for i, c in enumerate(chunks, 1):
        url_part = f" (source: {c['url']})" if c.get("url") else ""
        lines.append(f"[{i}] {c['text']}{url_part}")
    return "\n\n".join(lines)


def _retrieve_rag_context(user_message: str, curriculum_id: int | None) -> str:
    return _render_rag_context(_retrieve_rag_chunks(user_message, curriculum_id))


_CITE_MARK = re.compile(r"\[\d+\]")


def uncited_sources_note(response: str, chunks: list[dict]) -> str:
    """Honest fallback when grounding chunks were supplied but the answer carries no ``[N]``.

    Small local models often answer correctly from the chunks and still skip the markers
    and the References section the prompt asks for. The server then lists what it
    retrieved, and says plainly that these were not matched to claims. It never invents a
    citation: every line is a chunk the retrieval returned.
    """
    if not chunks or _CITE_MARK.search(response):
        return ""
    lines = [
        "",
        "",
        "---",
        "**Sources retrieved for this answer** (the Professor did not mark which claim each supports):",
    ]
    for i, c in enumerate(chunks, 1):
        quote = " ".join(str(c.get("text", "")).split())[:140]
        where = c.get("url") or c.get("title") or "uploaded source"
        lines.append(f'- [{i}] "{quote}…" — {where}')
    return "\n".join(lines)


def _build_system(
    user: User,
    curriculum: Curriculum | None,
    personality: str,
    rag_context: str = "",
    lesson_context: str | None = None,
) -> str:
    profile = json.dumps(user.learning_profile) if user.learning_profile else "(not yet set)"
    if curriculum:
        ctx = {
            "title": curriculum.title,
            "subject": curriculum.subject,
            "structure": curriculum.structure,
            "pedagogy": curriculum.pedagogy,
        }
        curr_text = json.dumps(ctx)
    else:
        curr_text = "(no specific curriculum — general tutoring)"

    base = build_professor_system(personality, profile, curr_text)

    # Inject RAG context if available
    if rag_context:
        base += (
            "\n\n## Retrieved source material\n"
            "These numbered chunks are the learner's own course sources — your "
            "only citable evidence. Ground factual claims in them and cite the "
            "specific chunk with an inline [N] right after the claim. Stay "
            "Socratic: lead with a question that points the learner toward the "
            "relevant chunk rather than dumping its contents. Quote a chunk only "
            "when the exact wording matters. Cite ONLY chunks listed here; if "
            "none of them answer the question, say so and reason from general "
            "knowledge without using [N] markers. Never invent a chunk, quote, "
            "or URL.\n\n" + rag_context
        )

    # Inject current lesson context when docked in Learn Mode
    if lesson_context:
        base += (
            "\n\n## Current lesson (Learn Mode)\n"
            "The learner is reading this lesson right now. Focus your tutoring "
            "on this material unless they explicitly ask about something else.\n\n" + lesson_context
        )

    return base


@router.post("/chat")
def professor_chat(
    payload: ProfessorChat,
    user: User = Depends(require_budget("professor")),
    db: Session = Depends(get_session),
) -> StreamingResponse:
    curriculum = None
    if payload.curriculum_id is not None:
        curriculum = db.get(Curriculum, payload.curriculum_id)
        if not curriculum or curriculum.owner_id != user.id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Curriculum not found"
            )

    # ── Session: create or load ──────────────────────────────────────────
    chat_session = None
    if payload.session_id:
        chat_session = db.get(ChatSession, payload.session_id)
        if not chat_session or chat_session.owner_id != user.id:
            chat_session = None

    if chat_session is None:
        title = f"Professor: {curriculum.title}" if curriculum else "Professor: General"
        chat_session = ChatSession(
            owner_id=user.id,
            curriculum_id=payload.curriculum_id,
            session_type=SessionType.professor,
            title=title,
            messages=[_enrich_message(m) for m in payload.messages],
        )
        db.add(chat_session)
        db.flush()
    else:
        existing_count = len(chat_session.messages)
        new_user_msgs = payload.messages[existing_count:]
        if new_user_msgs:
            updated = list(chat_session.messages)
            for m in new_user_msgs:
                updated.append(_enrich_message(m))
            chat_session.messages = updated
            db.add(chat_session)
            db.flush()

    session_id = chat_session.id
    db.commit()

    # RAG grounding: embed the latest user message and retrieve chunks
    latest_user_msg = ""
    for m in reversed(payload.messages):
        if m.get("role") == "user":
            latest_user_msg = m.get("content", "")
            break
    rag_chunks = _retrieve_rag_chunks(latest_user_msg, payload.curriculum_id)
    rag_context = _render_rag_context(rag_chunks)

    system = _build_system(
        user,
        curriculum,
        payload.personality,
        rag_context=rag_context,
        lesson_context=payload.lesson_context,
    )
    messages = [{"role": "system", "content": system}, *payload.messages]

    def event_stream():
        meta: dict = {}
        collected = []
        try:
            yield f"data: {json.dumps({'session_id': session_id})}\n\n"
            for delta in chat_stream(messages, role=ModelRole.professor, meta=meta):
                collected.append(delta)
                yield f"data: {json.dumps({'delta': delta})}\n\n"
            note = uncited_sources_note("".join(collected), rag_chunks)
            if note:
                collected.append(note)
                yield f"data: {json.dumps({'delta': note})}\n\n"
            yield f"data: {json.dumps({'done': True, 'session_id': session_id})}\n\n"
        except Exception as exc:  # noqa: BLE001
            yield f"data: {json.dumps({'error': str(exc)})}\n\n"
        finally:
            full_response = "".join(collected)
            if full_response:
                assistant_msg = _enrich_message(
                    {"role": "assistant", "content": full_response},
                    model=meta.get("model"),
                    tokens_generated=meta.get("eval_count"),
                    tokens_prompt=meta.get("prompt_eval_count"),
                    duration_ms=(meta.get("total_duration", 0) // 1_000_000) or None,
                )
                with Session(engine) as post_db:
                    s = post_db.get(ChatSession, session_id)
                    if s:
                        s.messages = [*s.messages, assistant_msg]
                        s.updated_at = utcnow()
                        post_db.add(s)
                        post_db.commit()

                        log_activity(
                            post_db,
                            user.id,
                            action="professor_turn",
                            resource_type="session",
                            resource_id=session_id,
                            description=f"Professor turn ({len(s.messages)} messages)",
                            extra_data={
                                "model": meta.get("model", ""),
                                "tokens": meta.get("eval_count", 0),
                            },
                        )

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
