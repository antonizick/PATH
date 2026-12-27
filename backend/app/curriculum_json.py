"""Versioned JSON export and strict import of a curriculum (Phase 14, ADR-0034).

The file is the learner's own copy of a course: the outline, the compiled lessons, the
test questions, source *metadata* and, only when asked, their spaced-repetition state and
test results. It is a **trust boundary** on the way back in: a file may come from anyone,
so the importer rebuilds every record from whitelisted, length-bounded fields and never
copies a key, id or path through.

* Unknown keys at any level are an error (a typo or a newer format must not be half-read).
* Ids that point into the exporter's database (``source_id`` in citations and lesson source
  lists) are dropped; the importer's rows are never linked to anything in the file.
* Source text, uploads, decks and media are not exported (size, licensing, privacy); sources
  come back as a list of references under the curriculum's ``resources`` to add again.
* The imported curriculum is a new draft owned by the importer; nothing is overwritten.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)
from sqlmodel import Session, select

from .curriculum_structure import check_structure
from .lesson_identity import ensure_lesson_uids
from .models import (
    Assessment,
    AssessmentKind,
    Curriculum,
    CurriculumStatus,
    Lesson,
    LessonStatus,
    ReviewCard,
    Source,
    User,
)

FORMAT = "aivu.curriculum"
VERSION = 1

MAX_IMPORT_BYTES = 20 * 1024 * 1024
MAX_MODULES = 100
MAX_LESSONS = 1000
MAX_TESTS = 200
MAX_ITEMS = 200
MAX_CARDS = 5000
MAX_BODY = 400_000


class ImportRejected(ValueError):
    """The file is not an acceptable curriculum export; the message is shown to the user."""


def _no_nul(value: str) -> str:
    # Postgres rejects NUL in text, and no legitimate field has one.
    if "\x00" in value:
        raise ValueError("contains a NUL character")
    return value


def _text(limit: int) -> Any:
    return Annotated[str, StringConstraints(max_length=limit), AfterValidator(_no_nul)]


Short = _text(300)
Medium = _text(2_000)
Long = _text(20_000)
Body = _text(MAX_BODY)
Url = _text(2_048)
Num = Annotated[float, Field(allow_inf_nan=False, ge=-1e9, le=1e9)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceRef(_Strict):
    title: Short
    kind: Short = ""
    origin: Short = ""
    url: Url | None = None
    credibility: Num | None = None


class LessonSource(_Strict):
    title: Short = ""
    url: Url | None = None
    credibility: Num | None = None
    source_id: int | None = None  # accepted so a real export validates; never imported


class LessonSpec(_Strict):
    title: Short
    objectives: list[Medium] = Field(max_length=50)
    resources: list[Medium] = Field(default_factory=list, max_length=50)
    uid: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,40}$")] | None = None
    sources: list[LessonSource] = Field(default_factory=list, max_length=50)


class ModuleSpec(_Strict):
    title: Short
    summary: Medium = ""
    lessons: list[LessonSpec] = Field(max_length=MAX_LESSONS)


class Structure(_Strict):
    title: Short = ""
    subject: Short = ""
    modules: list[ModuleSpec] = Field(max_length=MAX_MODULES)


class CurriculumPart(_Strict):
    title: Short = Field(min_length=1)
    subject: Short = ""
    description: Long = ""
    granularity: Literal["module", "lesson", "objective"] = "module"
    pedagogy: list[Short] = Field(default_factory=list, max_length=20)
    structure: Structure


class Citation(_Strict):
    quote: Medium = ""
    url: Url | None = None
    source_id: int | None = None  # never imported


class LessonPart(_Strict):
    module_idx: int = Field(ge=0, le=MAX_MODULES)
    lesson_idx: int = Field(ge=0, le=MAX_LESSONS)
    title: Short
    body: Body = ""
    citations: list[Citation] = Field(default_factory=list, max_length=200)
    model: Short = ""


class Rubric(_Strict):
    criterion: Short
    weight: int = Field(default=25, ge=0, le=100)
    description: Medium = ""


class McqItem(_Strict):
    question: Long
    choices: list[Medium] = Field(min_length=2, max_length=10)
    answer_index: int = Field(ge=0)
    explanation: Long = ""
    objective: Short = ""

    @model_validator(mode="after")
    def _answer_in_range(self) -> McqItem:
        if self.answer_index >= len(self.choices):
            raise ValueError("answer_index is outside the choices")
        return self


class ShortItem(_Strict):
    question: Long
    model_answer: Long
    keywords: list[Short] = Field(default_factory=list, max_length=50)
    explanation: Long = ""
    objective: Short = ""


class EssayItem(_Strict):
    question: Long
    model_answer: Long
    rubric: list[Rubric] = Field(min_length=1, max_length=20)
    explanation: Long = ""
    objective: Short = ""


_ITEM_MODEL = {
    AssessmentKind.mcq: McqItem,
    AssessmentKind.short_answer: ShortItem,
    AssessmentKind.essay: EssayItem,
}


class Attempt(_Strict):
    responses: dict[Annotated[str, StringConstraints(max_length=6)], Any] = Field(
        default_factory=dict, max_length=MAX_ITEMS
    )
    score: Num | None = None
    performance_vector: dict[Short, Any] = Field(default_factory=dict, max_length=500)

    @model_validator(mode="after")
    def _small(self) -> Attempt:
        if len(json.dumps([self.responses, self.performance_vector])) > 200_000:
            raise ValueError("attempt data is too large")
        return self


class TestPart(_Strict):
    __test__ = False  # not a pytest class

    title: Short = ""
    kind: AssessmentKind = AssessmentKind.mcq
    topic: Short = ""
    bloom_level: Short = "understand"
    items: list[dict[str, Any]] = Field(max_length=MAX_ITEMS)
    attempt: Attempt | None = None

    @model_validator(mode="after")
    def _items_match_kind(self) -> TestPart:
        model = _ITEM_MODEL[self.kind]
        clean = []
        for n, raw in enumerate(self.items, 1):
            try:
                clean.append(model.model_validate(raw).model_dump())
            except ValidationError as exc:
                first = exc.errors()[0]
                where = ".".join(str(p) for p in first["loc"])
                raise ValueError(f"question {n}: {where}: {first['msg']}") from exc
        self.items = clean
        return self


class CardPart(_Strict):
    objective: Short = Field(min_length=1)
    difficulty: Num = 0.0
    stability: Num = 0.0
    reps: int = Field(default=0, ge=0, le=100_000)
    lapses: int = Field(default=0, ge=0, le=100_000)
    interval_days: int = Field(default=0, ge=0, le=100_000)
    due: datetime
    last_review: datetime | None = None
    total_reviews: int = Field(default=0, ge=0, le=1_000_000)
    total_correct: int = Field(default=0, ge=0, le=1_000_000)
    last_item: McqItem | None = None


class Document(_Strict):
    format: Literal["aivu.curriculum"]
    version: int
    exported_at: datetime | None = None
    curriculum: CurriculumPart
    sources: list[SourceRef] = Field(default_factory=list, max_length=500)
    lessons: list[LessonPart] = Field(default_factory=list, max_length=MAX_LESSONS)
    tests: list[TestPart] = Field(default_factory=list, max_length=MAX_TESTS)
    review_cards: list[CardPart] = Field(default_factory=list, max_length=MAX_CARDS)

    @model_validator(mode="after")
    def _consistent(self) -> Document:
        structure = self.curriculum.structure.model_dump()
        # A syllabus replicated from a document may have lessons with no objectives yet.
        problems = check_structure(structure, require_objectives=False)
        if problems:
            raise ValueError("the outline is not a curriculum: " + "; ".join(problems[:4]))
        uids = [
            lesson["uid"]
            for mod in structure["modules"]
            for lesson in mod["lessons"]
            if lesson.get("uid")
        ]
        if len(uids) != len(set(uids)):
            raise ValueError("two lessons share the same uid")
        shape = {
            (m, i) for m, mod in enumerate(structure["modules"]) for i in range(len(mod["lessons"]))
        }
        seen: set[tuple[int, int]] = set()
        for lesson in self.lessons:
            pos = (lesson.module_idx, lesson.lesson_idx)
            if pos not in shape:
                raise ValueError(
                    f"lesson '{lesson.title}' points at module {pos[0]}, lesson {pos[1]}, "
                    "which the outline does not have"
                )
            if pos in seen:
                raise ValueError(f"two compiled lessons claim module {pos[0]}, lesson {pos[1]}")
            seen.add(pos)
        if len({c.objective for c in self.review_cards}) != len(self.review_cards):
            raise ValueError("review_cards lists the same objective twice")
        return self


# ── Export ──────────────────────────────────────────────────────────────────
def _iso(dt: datetime | None) -> str | None:
    return dt.replace(tzinfo=None).isoformat() if dt else None


def _clean_structure(structure: dict[str, Any]) -> dict[str, Any]:
    """Only the keys the importer accepts (drops ``demo_id`` and any experiment)."""
    modules = []
    for mod in structure.get("modules") or []:
        lessons = []
        for spec in mod.get("lessons") or []:
            lessons.append(
                {
                    "title": spec.get("title", ""),
                    "objectives": [str(o) for o in spec.get("objectives") or []],
                    "resources": [str(r) for r in spec.get("resources") or []],
                    "uid": spec.get("uid"),
                    "sources": [
                        {
                            "title": str(s.get("title") or ""),
                            "url": s.get("url"),
                            "credibility": s.get("credibility"),
                        }
                        for s in spec.get("sources") or []
                        if isinstance(s, dict)
                    ],
                }
            )
        modules.append(
            {"title": mod.get("title", ""), "summary": mod.get("summary", ""), "lessons": lessons}
        )
    return {
        "title": structure.get("title", ""),
        "subject": structure.get("subject", ""),
        "modules": modules,
    }


def export_curriculum(
    session: Session, cur: Curriculum, *, include_progress: bool = False
) -> dict[str, Any]:
    """The export document for ``cur`` (the caller has checked ownership)."""
    sources = session.exec(select(Source).where(Source.curriculum_id == cur.id)).all()
    lessons = session.exec(
        select(Lesson).where(Lesson.curriculum_id == cur.id, Lesson.status == LessonStatus.ready)
    ).all()
    tests = session.exec(select(Assessment).where(Assessment.curriculum_id == cur.id)).all()
    doc: dict[str, Any] = {
        "format": FORMAT,
        "version": VERSION,
        "exported_at": datetime.now(UTC).replace(tzinfo=None).isoformat(),
        "curriculum": {
            "title": cur.title,
            "subject": cur.subject,
            "description": cur.description,
            "granularity": cur.granularity
            if cur.granularity in ("module", "lesson", "objective")
            else "module",
            "pedagogy": [str(p) for p in cur.pedagogy or []],
            "structure": _clean_structure(cur.structure or {}),
        },
        "sources": [
            {
                "title": s.title,
                "kind": s.kind.value,
                "origin": s.origin.value,
                "url": s.url,
                "credibility": (s.credibility or {}).get("score")
                if isinstance((s.credibility or {}).get("score"), (int, float))
                else None,
            }
            for s in sources
        ],
        "lessons": [
            {
                "module_idx": x.module_idx,
                "lesson_idx": x.lesson_idx,
                "title": x.title,
                "body": x.body,
                "citations": [
                    {"quote": str(c.get("quote") or ""), "url": c.get("url") or None}
                    for c in x.citations or []
                    if isinstance(c, dict)
                ],
                "model": x.model,
            }
            for x in sorted(lessons, key=lambda x: (x.module_idx, x.lesson_idx))
        ],
        "tests": [],
        "review_cards": [],
    }
    for a in sorted(tests, key=lambda a: (a.created_at, a.id or 0)):
        part: dict[str, Any] = {
            "title": a.title,
            "kind": a.kind.value,
            "topic": a.topic,
            "bloom_level": a.bloom_level,
            "items": a.items or [],
        }
        if include_progress and a.completed:
            part["attempt"] = {
                "responses": {str(k): v for k, v in (a.responses or {}).items()},
                "score": a.score,
                "performance_vector": a.performance_vector or {},
            }
        doc["tests"].append(part)
    if include_progress:
        cards = session.exec(
            select(ReviewCard).where(
                ReviewCard.curriculum_id == cur.id, ReviewCard.user_id == cur.owner_id
            )
        ).all()
        for c in cards:
            doc["review_cards"].append(
                {
                    "objective": c.objective,
                    "difficulty": c.difficulty,
                    "stability": c.stability,
                    "reps": c.reps,
                    "lapses": c.lapses,
                    "interval_days": c.interval_days,
                    "due": _iso(c.due),
                    "last_review": _iso(c.last_review),
                    "total_reviews": c.total_reviews,
                    "total_correct": c.total_correct,
                    "last_item": c.last_item if _is_mcq(c.last_item) else None,
                }
            )
    return doc


def _is_mcq(item: Any) -> bool:
    if not isinstance(item, dict):
        return False
    keys = ("question", "choices", "answer_index", "explanation", "objective")
    try:
        McqItem.model_validate({k: item[k] for k in keys if k in item})
    except ValidationError:
        return False
    return True


# ── Import ──────────────────────────────────────────────────────────────────
def parse(raw: bytes) -> Document:
    """Validate an uploaded file; raises ``ImportRejected`` with a message fit to show."""
    if len(raw) > MAX_IMPORT_BYTES:
        raise ImportRejected(f"The file is larger than {MAX_IMPORT_BYTES // 1024 // 1024} MB.")
    try:
        data = json.loads(raw.decode("utf-8-sig"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError) as exc:
        raise ImportRejected(f"This is not a JSON file ({exc}).") from exc
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ImportRejected(
            "This is not a PATH curriculum export (format must be 'aivu.curriculum')."
        )
    version = data.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version != VERSION:
        raise ImportRejected(
            f"This export is version {version!r}; this PATH reads version {VERSION}. "
            "Update PATH, or export again from the same release."
        )
    try:
        return Document.model_validate(data)
    except ValidationError as exc:
        errs = exc.errors()
        lines = [f"{'.'.join(str(p) for p in e['loc']) or 'file'}: {e['msg']}" for e in errs[:5]]
        more = f" (and {len(errs) - 5} more)" if len(errs) > 5 else ""
        raise ImportRejected("The file is not a valid export: " + "; ".join(lines) + more) from exc


def _reject_constant(name: str) -> Any:
    raise ValueError(f"{name} is not valid JSON")


def import_curriculum(session: Session, user: User, doc: Document) -> Curriculum:
    """Create the document's curriculum as a new draft owned by ``user``; one commit."""
    part = doc.curriculum
    structure = part.structure.model_dump(exclude_none=True)
    for mod in structure["modules"]:
        for spec in mod["lessons"]:
            spec["sources"] = [
                {k: v for k, v in s.items() if k != "source_id"} for s in spec.get("sources", [])
            ]
    ensure_lesson_uids(structure)

    cur = Curriculum(
        owner_id=user.id,
        title=part.title,
        subject=part.subject,
        description=part.description,
        structure=structure,
        granularity=part.granularity,
        pedagogy=list(part.pedagogy),
        resources=[{**s.model_dump(exclude_none=True), "imported": True} for s in doc.sources],
        status=CurriculumStatus.draft,
    )
    session.add(cur)
    session.flush()

    for lp in doc.lessons:
        spec = structure["modules"][lp.module_idx]["lessons"][lp.lesson_idx]
        session.add(
            Lesson(
                curriculum_id=cur.id,
                module_idx=lp.module_idx,
                lesson_idx=lp.lesson_idx,
                lesson_uid=spec["uid"],
                title=lp.title,
                body=lp.body,
                citations=[
                    c.model_dump(exclude={"source_id"}, exclude_none=True) for c in lp.citations
                ],
                model=lp.model,
                status=LessonStatus.ready,
            )
        )
    for tp in doc.tests:
        a = Assessment(
            owner_id=user.id,
            curriculum_id=cur.id,
            title=tp.title,
            kind=tp.kind,
            topic=tp.topic,
            bloom_level=tp.bloom_level,
            items=tp.items,
            action_origin="original",
        )
        if tp.attempt is not None:
            a.responses = dict(tp.attempt.responses)
            a.score = tp.attempt.score
            a.performance_vector = dict(tp.attempt.performance_vector)
            a.completed = True
        session.add(a)
    for cp in doc.review_cards:
        session.add(
            ReviewCard(
                user_id=user.id,
                curriculum_id=cur.id,
                objective=cp.objective,
                difficulty=cp.difficulty,
                stability=cp.stability,
                reps=cp.reps,
                lapses=cp.lapses,
                interval_days=cp.interval_days,
                due=_naive(cp.due),
                last_review=_naive(cp.last_review) if cp.last_review else None,
                last_item=cp.last_item.model_dump() if cp.last_item else {},
                total_reviews=cp.total_reviews,
                total_correct=cp.total_correct,
            )
        )
    session.commit()
    session.refresh(cur)
    return cur


def _naive(dt: datetime) -> datetime:
    """The database holds naive UTC; a zone-aware time in the file is converted first."""
    return dt.astimezone(UTC).replace(tzinfo=None) if dt.tzinfo is not None else dt
