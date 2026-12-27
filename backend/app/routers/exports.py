"""Export curricula and test-exams as Markdown or PDF."""

import io
import json
import os
import re
import string
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse, Response
from fpdf import FPDF
from PIL import Image as PILImage
from sqlmodel import Session
from starlette.background import BackgroundTask

from ..anki_export import build_apkg
from ..curriculum_json import export_curriculum
from ..database import get_session
from ..models import (
    Assessment,
    AssessmentKind,
    AssetKind,
    AssetStatus,
    Curriculum,
    Lesson,
    LessonAsset,
    Source,
    User,
)
from ..security import get_current_user
from .learn import MEDIA_ROOT

router = APIRouter(prefix="/api/export", tags=["export"])

LETTERS = string.ascii_uppercase

# Standalone image line in lesson markdown: ![alt](url)
_IMG_RE = re.compile(r"^!\[([^\]]*)\]\(([^)\s]+)\s*[^)]*\)$")


def _embed_lesson_image(pdf: FPDF, src: str) -> bool:
    """Embed a /media lesson image into the PDF. Returns False if unavailable.

    Only serves files that resolve inside MEDIA_ROOT (no path traversal).
    Width fits the text column without upscaling; breaks page if it won't fit.
    """
    if not src.startswith("/media/"):
        return False
    path = (MEDIA_ROOT / src.removeprefix("/media/")).resolve()
    if not (path.is_file() and path.parent == MEDIA_ROOT.resolve()):
        return False
    try:
        full_w = pdf.w - pdf.l_margin - pdf.r_margin
        if path.suffix.lower() == ".svg":
            pdf.image(str(path), x=pdf.l_margin, w=full_w)
        else:
            with PILImage.open(path) as im:
                w_px, h_px = im.size
            w_mm = min(w_px * 25.4 / 96, full_w)  # 96 dpi natural size, capped to column
            h_mm = w_mm * h_px / w_px
            if pdf.get_y() + h_mm > pdf.page_break_trigger:
                pdf.add_page()
            pdf.image(str(path), x=pdf.l_margin, w=w_mm)
        pdf.ln(3)
        return True
    except Exception:
        return False


# Box-drawing/arrow chars → single-char ASCII (1:1 keeps diagram columns aligned)
_ASCII_ART = str.maketrans(
    {
        "─": "-",
        "━": "-",
        "═": "=",
        "│": "|",
        "┃": "|",
        "║": "|",
        "┌": "+",
        "┐": "+",
        "└": "+",
        "┘": "+",
        "╔": "+",
        "╗": "+",
        "╚": "+",
        "╝": "+",
        "├": "+",
        "┤": "+",
        "┬": "+",
        "┴": "+",
        "┼": "+",
        "→": ">",
        "←": "<",
        "↑": "^",
        "↓": "v",
        "↔": "=",
        "⇄": "=",
        "•": "-",
        "·": "-",
        "▸": ">",
        "►": ">",
        "✓": "y",
        "✗": "x",
    }
)


def _pdf_safe(text: str) -> str:
    """Coerce text to latin-1 safe for built-in PDF fonts."""
    return text.translate(_ASCII_ART).encode("latin-1", errors="replace").decode("latin-1")


def _header_safe(text: str) -> str:
    """Coerce text to ASCII-safe for HTTP headers (Content-Disposition)."""
    return text.encode("ascii", errors="replace").decode("ascii")


# ── Curriculum ──────────────────────────────────────────────────────────────


def _curriculum_markdown(cur: Curriculum, lessons: dict[tuple[int, int], Lesson]) -> str:
    modules = cur.structure.get("modules", [])
    lines: list[str] = []

    lines.append(f"# {cur.title}")
    if cur.subject:
        lines.append(f"**Subject:** {cur.subject}")
    if cur.description:
        lines.append(f"\n{cur.description}")
    lines.append("")

    # Table of Contents
    lines.append("---")
    lines.append("## Table of Contents\n")
    for mi, mod in enumerate(modules):
        mod_title = mod.get("title", f"Module {mi + 1}")
        lines.append(f"**{mi + 1}. {mod_title}**\n")
        for li, les in enumerate(mod.get("lessons", [])):
            les_title = les.get("title", f"Lesson {li + 1}")
            lines.append(f"  {mi + 1}.{li + 1}. {les_title}")
        lines.append("")
    lines.append("---\n")

    # Full content
    for mi, mod in enumerate(modules):
        mod_title = mod.get("title", f"Module {mi + 1}")
        lines.append(f"## {mi + 1}. {mod_title}\n")
        if mod.get("summary"):
            lines.append(f"{mod['summary']}\n")

        for li, les in enumerate(mod.get("lessons", [])):
            les_title = les.get("title", f"Lesson {li + 1}")
            lines.append(f"### {mi + 1}.{li + 1}. {les_title}\n")

            objectives = les.get("objectives", [])
            if objectives:
                lines.append("**Objectives:**\n")
                for obj in objectives:
                    lines.append(f"- {obj}")
                lines.append("")

            resources = les.get("resources", [])
            if resources:
                lines.append("**Resources:**\n")
                for res in resources:
                    lines.append(f"- {res}")
                lines.append("")

            compiled = lessons.get((mi, li))
            if compiled and compiled.body:
                lines.append(compiled.body)
                lines.append("")

    return "\n".join(lines)


class _SafePDF(FPDF):
    """FPDF subclass that auto-sanitizes unicode for built-in fonts."""

    def cell(self, *args, **kwargs):
        if args and len(args) >= 3 and isinstance(args[2], str):
            args = list(args)
            args[2] = _pdf_safe(args[2])
        if "text" in kwargs and isinstance(kwargs["text"], str):
            kwargs["text"] = _pdf_safe(kwargs["text"])
        return super().cell(*args, **kwargs)

    def multi_cell(self, *args, **kwargs):
        if args and len(args) >= 3 and isinstance(args[2], str):
            args = list(args)
            args[2] = _pdf_safe(args[2])
        if "text" in kwargs and isinstance(kwargs["text"], str):
            kwargs["text"] = _pdf_safe(kwargs["text"])
        return super().multi_cell(*args, **kwargs)

    def get_string_width(self, s, *args, **kwargs):
        return super().get_string_width(_pdf_safe(s) if isinstance(s, str) else s, *args, **kwargs)


class _CurriculumPDF(_SafePDF):
    def __init__(self, title: str):
        super().__init__()
        self._doc_title = _pdf_safe(title)

    def header(self):
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(120, 120, 120)
        self.cell(0, 8, self._doc_title, align="L")
        self.ln(10)

    def footer(self):
        self.set_y(-15)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(120, 120, 120)
        self.cell(0, 10, f"Page {self.page_no()}/{{nb}}", align="C")


def _curriculum_pdf(cur: Curriculum, lessons: dict[tuple[int, int], Lesson]) -> bytes:
    modules = cur.structure.get("modules", [])
    pdf = _CurriculumPDF(cur.title)
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=20)
    pdf.add_page()

    # Title page
    pdf.set_font("Helvetica", "B", 24)
    pdf.ln(40)
    pdf.multi_cell(0, 12, cur.title, align="C")
    pdf.ln(8)
    if cur.subject:
        pdf.set_font("Helvetica", "", 14)
        pdf.set_text_color(80, 80, 80)
        pdf.multi_cell(0, 8, cur.subject, align="C")
        pdf.set_text_color(0, 0, 0)
    if cur.description:
        pdf.ln(6)
        pdf.set_font("Helvetica", "", 11)
        pdf.multi_cell(0, 6, cur.description, align="C")
    pdf.ln(10)
    pdf.set_font("Helvetica", "I", 10)
    pdf.set_text_color(120, 120, 120)
    pdf.cell(0, 8, f"Exported {datetime.now(UTC).strftime('%Y-%m-%d')}", align="C")
    pdf.set_text_color(0, 0, 0)

    # Table of Contents
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 12, "Table of Contents", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    for mi, mod in enumerate(modules):
        mod_title = mod.get("title", f"Module {mi + 1}")
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 8, f"{mi + 1}.  {mod_title}", new_x="LMARGIN", new_y="NEXT")
        for li, les in enumerate(mod.get("lessons", [])):
            les_title = les.get("title", f"Lesson {li + 1}")
            pdf.set_font("Helvetica", "", 10)
            pdf.cell(12)
            pdf.cell(0, 6, f"{mi + 1}.{li + 1}  {les_title}", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)

    # Content
    for mi, mod in enumerate(modules):
        mod_title = mod.get("title", f"Module {mi + 1}")
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 18)
        pdf.multi_cell(0, 10, f"{mi + 1}. {mod_title}")
        pdf.ln(2)

        if mod.get("summary"):
            pdf.set_font("Helvetica", "I", 10)
            pdf.multi_cell(0, 6, mod["summary"])
            pdf.ln(4)

        for li, les in enumerate(mod.get("lessons", [])):
            les_title = les.get("title", f"Lesson {li + 1}")
            pdf.set_font("Helvetica", "B", 13)
            pdf.multi_cell(0, 8, f"{mi + 1}.{li + 1}  {les_title}")
            pdf.ln(2)

            objectives = les.get("objectives", [])
            if objectives:
                pdf.set_font("Helvetica", "B", 10)
                pdf.cell(0, 7, "Objectives:", new_x="LMARGIN", new_y="NEXT")
                pdf.set_font("Helvetica", "", 10)
                for obj in objectives:
                    pdf.set_x(pdf.l_margin + 6)
                    pdf.multi_cell(
                        pdf.w - pdf.l_margin - pdf.r_margin - 6,
                        6,
                        f"- {obj}",
                        new_x="LMARGIN",
                        new_y="NEXT",
                    )
                pdf.ln(2)

            resources = les.get("resources", [])
            if resources:
                pdf.set_font("Helvetica", "B", 10)
                pdf.cell(0, 7, "Resources:", new_x="LMARGIN", new_y="NEXT")
                pdf.set_font("Helvetica", "", 10)
                for res in resources:
                    pdf.set_x(pdf.l_margin + 6)
                    pdf.multi_cell(
                        pdf.w - pdf.l_margin - pdf.r_margin - 6,
                        6,
                        f"- {res}",
                        new_x="LMARGIN",
                        new_y="NEXT",
                    )
                pdf.ln(2)

            compiled = lessons.get((mi, li))
            if compiled and compiled.body:
                pdf.set_font("Helvetica", "", 10)
                full_w = pdf.w - pdf.l_margin - pdf.r_margin
                in_code = False
                for para in compiled.body.split("\n"):
                    stripped = para.strip()
                    if stripped.startswith("```"):
                        in_code = not in_code
                        pdf.ln(2)
                        continue
                    if in_code:
                        # Monospace + preserved leading whitespace, or ASCII art shears
                        pdf.set_font("Courier", "", 8)
                        pdf.set_x(pdf.l_margin)
                        pdf.multi_cell(
                            full_w, 4, para.rstrip() or " ", new_x="LMARGIN", new_y="NEXT"
                        )
                        pdf.set_font("Helvetica", "", 10)
                        continue
                    if not stripped:
                        pdf.ln(3)
                    elif stripped.startswith("## "):
                        pdf.set_font("Helvetica", "B", 12)
                        pdf.set_x(pdf.l_margin)
                        pdf.multi_cell(full_w, 7, stripped[3:], new_x="LMARGIN", new_y="NEXT")
                        pdf.set_font("Helvetica", "", 10)
                    elif stripped.startswith("### "):
                        pdf.set_font("Helvetica", "B", 11)
                        pdf.set_x(pdf.l_margin)
                        pdf.multi_cell(full_w, 7, stripped[4:], new_x="LMARGIN", new_y="NEXT")
                        pdf.set_font("Helvetica", "", 10)
                    elif stripped.startswith("!["):
                        m = _IMG_RE.match(stripped)
                        if not (m and _embed_lesson_image(pdf, m.group(2))):
                            alt = m.group(1) if m else stripped
                            pdf.set_font("Helvetica", "I", 9)
                            pdf.set_x(pdf.l_margin)
                            pdf.multi_cell(
                                full_w,
                                5,
                                f"[image: {alt or 'unavailable'}]",
                                new_x="LMARGIN",
                                new_y="NEXT",
                            )
                            pdf.set_font("Helvetica", "", 10)
                    elif stripped.startswith("- ") or stripped.startswith("* "):
                        pdf.set_x(pdf.l_margin + 6)
                        pdf.multi_cell(
                            full_w - 6, 5, f"- {stripped[2:]}", new_x="LMARGIN", new_y="NEXT"
                        )
                    else:
                        pdf.set_x(pdf.l_margin)
                        pdf.multi_cell(full_w, 5, stripped, new_x="LMARGIN", new_y="NEXT")
                pdf.ln(4)

            pdf.ln(4)

    buf = io.BytesIO()
    pdf.output(buf)
    return buf.getvalue()


def _get_compiled_lessons(cur_id: int, session: Session) -> dict[tuple[int, int], Lesson]:
    from sqlmodel import select as sel

    rows = session.exec(
        sel(Lesson).where(Lesson.curriculum_id == cur_id, Lesson.status == "ready")
    ).all()
    return {(l.module_idx, l.lesson_idx): l for l in rows}


@router.get("/curriculum/{curriculum_id}/md")
def export_curriculum_md(
    curriculum_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    cur = session.get(Curriculum, curriculum_id)
    if not cur or cur.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Curriculum not found")
    lessons = _get_compiled_lessons(curriculum_id, session)
    md = _curriculum_markdown(cur, lessons)
    slug = _header_safe(cur.title.replace(" ", "_")[:40])
    return Response(
        content=md.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{slug}.md"'},
    )


@router.get("/curriculum/{curriculum_id}/pdf")
def export_curriculum_pdf(
    curriculum_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    cur = session.get(Curriculum, curriculum_id)
    if not cur or cur.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Curriculum not found")
    lessons = _get_compiled_lessons(curriculum_id, session)
    data = _curriculum_pdf(cur, lessons)
    slug = _header_safe(cur.title.replace(" ", "_")[:40])
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{slug}.pdf"'},
    )


def _owned_curriculum(session: Session, curriculum_id: int, user: User) -> Curriculum:
    cur = session.get(Curriculum, curriculum_id)
    if not cur or cur.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Curriculum not found")
    return cur


@router.get("/curriculum/{curriculum_id}/anki")
def export_curriculum_anki(
    curriculum_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Anki deck (.apkg) of the curriculum's test questions; see ``anki_export``."""
    from sqlmodel import select as sel

    cur = _owned_curriculum(session, curriculum_id, user)
    tests = session.exec(
        sel(Assessment).where(Assessment.curriculum_id == cur.id, Assessment.owner_id == user.id)
    ).all()
    sources = session.exec(sel(Source).where(Source.curriculum_id == cur.id)).all()
    data, count = build_apkg(cur, list(tests), list(sources))
    if not count:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This curriculum has no test questions yet. Generate a test first, then export.",
        )
    slug = _header_safe(cur.title.replace(" ", "_")[:40]) or "curriculum"
    return Response(
        content=data,
        media_type="application/apkg",
        headers={
            "Content-Disposition": f'attachment; filename="{slug}.apkg"',
            "X-Anki-Notes": str(count),
        },
    )


@router.get("/curriculum/{curriculum_id}/json")
def export_curriculum_json(
    curriculum_id: int,
    include_progress: bool = False,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Versioned JSON copy of the curriculum that Import can read back (ADR-0034).

    ``include_progress`` adds the learner's spaced-repetition cards and test results.
    """
    cur = _owned_curriculum(session, curriculum_id, user)
    doc = export_curriculum(session, cur, include_progress=include_progress)
    slug = _header_safe(cur.title.replace(" ", "_")[:40]) or "curriculum"
    return Response(
        content=json.dumps(doc, ensure_ascii=False, indent=2).encode("utf-8"),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{slug}.path.json"'},
    )


# ── Test Exam ───────────────────────────────────────────────────────────────

_EXAM_INSTRUCTIONS = {
    AssessmentKind.mcq: (
        "Select the single best answer for each question. "
        "Mark your answer clearly. Each question is worth equal points."
    ),
    AssessmentKind.short_answer: (
        "Answer each question briefly (1-3 sentences). " "Each question is worth equal points."
    ),
    AssessmentKind.essay: (
        "Write an extended response for each prompt. "
        "Responses are graded against the rubric shown with each question."
    ),
}


def _exam_markdown(a: Assessment, answered: bool = False, include_key: bool = True) -> str:
    is_mcq = a.kind == AssessmentKind.mcq
    lines: list[str] = []
    lines.append(f"# {a.title}")
    lines.append("")
    lines.append(f"**Topic:** {a.topic}  ")
    lines.append(f"**Difficulty:** {a.bloom_level}  ")
    lines.append(f"**Questions:** {len(a.items)}  ")
    lines.append(f"**Date:** {datetime.now(UTC).strftime('%Y-%m-%d')}")
    if answered:
        score_line = f"**Score:** {a.score}%"
        if is_mcq:
            correct = sum(
                1
                for i, item in enumerate(a.items)
                if a.responses.get(str(i)) == item["answer_index"]
            )
            score_line += f" ({correct}/{len(a.items)} correct)"
        lines.append(score_line)
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(f"**Instructions:** {_EXAM_INSTRUCTIONS[a.kind]}")
    lines.append("")
    lines.append("---\n")

    for i, item in enumerate(a.items):
        lines.append(f"### Question {i + 1}\n")
        if answered and is_mcq:
            chosen = a.responses.get(str(i))
            verdict = "**Correct**" if chosen == item["answer_index"] else "**Incorrect**"
            if chosen is None:
                verdict = "**No answer recorded**"
            lines.append(f"{verdict}\n")
        lines.append(f"{item['question']}\n")
        if is_mcq:
            chosen = a.responses.get(str(i)) if answered else None
            for ci, choice in enumerate(item.get("choices", [])):
                tag = ""
                if answered:
                    if ci == item["answer_index"] and ci == chosen:
                        tag = "  — **your answer, correct**"
                    elif ci == item["answer_index"]:
                        tag = "  — **correct answer**"
                    elif ci == chosen:
                        tag = "  — your answer"
                lines.append(f"  {LETTERS[ci]}.  {choice}{tag}")
            if answered and item.get("explanation"):
                lines.append(f"\n> {item['explanation']}")
        else:
            for r in item.get("rubric") or []:
                lines.append(
                    f"- **{r.get('criterion', '')}** ({r.get('weight', '')}%): {r.get('description', '')}"
                )
            if answered:
                response = a.responses.get(str(i), "")
                lines.append("")
                lines.append("**Your answer:**\n")
                lines.append(response if response else "_(no answer recorded)_")
                if item.get("model_answer"):
                    lines.append("")
                    lines.append(f"**Model answer:** {item['model_answer']}")
        lines.append("")

    # Answer key (blank exports only; answered exports carry answers inline)
    if answered or not include_key:
        return "\n".join(lines)

    lines.append("---\n")
    lines.append("## Answer Key\n")
    if is_mcq:
        lines.append("| # | Answer | Explanation |")
        lines.append("|---|--------|-------------|")
        for i, item in enumerate(a.items):
            letter = LETTERS[item["answer_index"]]
            explanation = item.get("explanation", "").replace("|", "\\|")
            lines.append(f"| {i + 1} | {letter} | {explanation} |")
        lines.append("")
    else:
        for i, item in enumerate(a.items):
            lines.append(f"**{i + 1}. Model answer:** {item.get('model_answer', '(none)')}\n")

    return "\n".join(lines)


class _ExamPDF(_SafePDF):
    def __init__(self, title: str, answered: bool = False):
        super().__init__()
        self._doc_title = _pdf_safe(title)
        self._answered = answered
        self._in_answer_key = False

    def header(self):
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(120, 120, 120)
        label = (
            "ANSWER KEY"
            if self._in_answer_key
            else ("RESULTS" if self._answered else "EXAMINATION")
        )
        self.cell(0, 8, f"{self._doc_title}  --  {label}", align="C")
        self.set_draw_color(180, 180, 180)
        self.line(10, 14, self.w - 10, 14)
        self.set_text_color(0, 0, 0)
        self.ln(10)

    def footer(self):
        self.set_y(-15)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(120, 120, 120)
        self.cell(0, 10, f"Page {self.page_no()}/{{nb}}", align="C")


def _exam_pdf(a: Assessment, answered: bool = False, include_key: bool = True) -> bytes:
    pdf = _ExamPDF(a.title, answered=answered)
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=25)

    # ── Cover / header page ─────────────────────────────────────────────
    pdf.add_page()
    pdf.ln(30)
    pdf.set_font("Helvetica", "B", 26)
    pdf.multi_cell(0, 13, a.title, align="C")
    pdf.ln(12)

    pdf.set_draw_color(60, 60, 60)
    mid = pdf.w / 2
    pdf.line(mid - 40, pdf.get_y(), mid + 40, pdf.get_y())
    pdf.ln(12)

    pdf.set_font("Helvetica", "", 12)
    pdf.set_text_color(60, 60, 60)
    is_mcq = a.kind == AssessmentKind.mcq
    info_lines = [
        f"Topic:  {a.topic}",
        f"Difficulty:  {a.bloom_level.title()}",
        f"Questions:  {len(a.items)}",
        f"Date:  {datetime.now(UTC).strftime('%B %d, %Y')}",
    ]
    if answered:
        score_line = f"Score:  {a.score}%"
        if is_mcq:
            n_correct = sum(
                1
                for i, item in enumerate(a.items)
                if a.responses.get(str(i)) == item["answer_index"]
            )
            score_line += f"  ({n_correct}/{len(a.items)} correct)"
        info_lines.append(score_line)
    for line in info_lines:
        pdf.cell(0, 8, line, align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)

    pdf.ln(20)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 8, "Instructions", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(0, 6, _EXAM_INSTRUCTIONS[a.kind])

    if not answered:
        # Name / Date fields
        pdf.ln(16)
        pdf.set_font("Helvetica", "", 11)
        pdf.cell(20, 8, "Name:")
        pdf.set_draw_color(0, 0, 0)
        y = pdf.get_y() + 8
        pdf.line(30, y, 120, y)
        pdf.cell(60)
        pdf.cell(20, 8, "Date:")
        pdf.line(160, y, 200, y)
        pdf.ln(14)

    # ── Questions ───────────────────────────────────────────────────────
    pdf.add_page()
    answer_lines = 4 if a.kind == AssessmentKind.short_answer else 14
    for i, item in enumerate(a.items):
        per_item = (
            len(item.get("choices", [])) * 8 if is_mcq else (0 if answered else answer_lines * 9)
        )
        if pdf.get_y() + 12 + per_item + 10 > pdf.h - 30:
            pdf.add_page()

        chosen = a.responses.get(str(i)) if answered else None

        # Verdict line (answered MCQ)
        if answered and is_mcq:
            is_correct = chosen == item["answer_index"]
            pdf.set_font("Helvetica", "B", 10)
            if chosen is None:
                pdf.set_text_color(120, 120, 120)
                pdf.cell(0, 6, "NO ANSWER RECORDED", new_x="LMARGIN", new_y="NEXT")
            elif is_correct:
                pdf.set_text_color(0, 128, 0)
                pdf.cell(0, 6, "CORRECT", new_x="LMARGIN", new_y="NEXT")
            else:
                pdf.set_text_color(178, 34, 34)
                pdf.cell(0, 6, "INCORRECT", new_x="LMARGIN", new_y="NEXT")
            pdf.set_text_color(0, 0, 0)

        # Question number + text
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(12, 7, f"{i + 1}.")
        pdf.set_font("Helvetica", "", 11)
        x_start = pdf.get_x()
        w_remaining = pdf.w - x_start - pdf.r_margin
        pdf.multi_cell(w_remaining, 7, item["question"])
        pdf.ln(2)

        if is_mcq:
            # Choices
            for ci, choice in enumerate(item.get("choices", [])):
                pdf.cell(16)
                pdf.set_font("Helvetica", "B", 10)
                pdf.cell(8, 7, f"{LETTERS[ci]}.")
                pdf.set_font("Helvetica", "", 10)
                tag = ""
                if answered:
                    if ci == item["answer_index"] and ci == chosen:
                        tag = "   << your answer (correct)"
                        pdf.set_text_color(0, 128, 0)
                    elif ci == item["answer_index"]:
                        tag = "   << correct answer"
                        pdf.set_text_color(0, 128, 0)
                    elif ci == chosen:
                        tag = "   << your answer"
                        pdf.set_text_color(178, 34, 34)
                x_ch = pdf.get_x()
                w_ch = pdf.w - x_ch - pdf.r_margin
                pdf.multi_cell(w_ch, 7, f"{choice}{tag}")
                pdf.set_text_color(0, 0, 0)
                pdf.ln(0.5)
            if answered and item.get("explanation"):
                pdf.set_font("Helvetica", "I", 9)
                pdf.set_text_color(90, 90, 90)
                pdf.set_x(pdf.l_margin + 12)
                pdf.multi_cell(pdf.w - pdf.l_margin - 12 - pdf.r_margin, 5, item["explanation"])
                pdf.set_text_color(0, 0, 0)
        else:
            # Rubric (essay)
            rubric = item.get("rubric") or []
            if rubric:
                pdf.set_font("Helvetica", "I", 9)
                pdf.set_text_color(90, 90, 90)
                for r in rubric:
                    pdf.set_x(pdf.l_margin + 12)
                    w_r = pdf.w - pdf.l_margin - 12 - pdf.r_margin
                    pdf.multi_cell(
                        w_r,
                        5,
                        f"- {r.get('criterion', '')} ({r.get('weight', '')}%): {r.get('description', '')}",
                    )
                pdf.set_text_color(0, 0, 0)
                pdf.ln(2)
            if answered:
                # Recorded response + model answer
                w_full = pdf.w - pdf.l_margin - 12 - pdf.r_margin
                pdf.set_font("Helvetica", "B", 10)
                pdf.set_x(pdf.l_margin + 12)
                pdf.cell(0, 6, "Your answer:", new_x="LMARGIN", new_y="NEXT")
                pdf.set_font("Helvetica", "", 10)
                pdf.set_x(pdf.l_margin + 12)
                pdf.multi_cell(w_full, 6, str(chosen) if chosen else "(no answer recorded)")
                if item.get("model_answer"):
                    pdf.ln(2)
                    pdf.set_font("Helvetica", "B", 10)
                    pdf.set_x(pdf.l_margin + 12)
                    pdf.cell(0, 6, "Model answer:", new_x="LMARGIN", new_y="NEXT")
                    pdf.set_font("Helvetica", "", 10)
                    pdf.set_text_color(90, 90, 90)
                    pdf.set_x(pdf.l_margin + 12)
                    pdf.multi_cell(w_full, 6, item["model_answer"])
                    pdf.set_text_color(0, 0, 0)
            else:
                # Ruled lines for the written answer
                pdf.set_draw_color(180, 180, 180)
                for _ in range(answer_lines):
                    if pdf.get_y() + 9 > pdf.h - 30:
                        pdf.add_page()
                    pdf.ln(8)
                    pdf.line(pdf.l_margin + 12, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())

        # Spacer between questions
        pdf.ln(6)
        pdf.set_draw_color(210, 210, 210)
        pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
        pdf.ln(5)

    # ── Answer Key (blank exports only; answered exports carry answers inline)
    if answered or not include_key:
        buf = io.BytesIO()
        pdf.output(buf)
        return buf.getvalue()

    pdf._in_answer_key = True
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 12, "Answer Key", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)

    if not is_mcq:
        # Model answers, numbered
        full_w = pdf.w - pdf.l_margin - pdf.r_margin
        for i, item in enumerate(a.items):
            pdf.set_font("Helvetica", "B", 10)
            pdf.multi_cell(full_w, 6, f"{i + 1}. {item['question']}")
            pdf.set_font("Helvetica", "", 10)
            pdf.set_x(pdf.l_margin + 6)
            pdf.multi_cell(full_w - 6, 6, item.get("model_answer", "(none)"))
            pdf.ln(4)
        buf = io.BytesIO()
        pdf.output(buf)
        return buf.getvalue()

    # Table header
    col_num = 14
    col_ans = 16
    col_exp = pdf.w - pdf.l_margin - pdf.r_margin - col_num - col_ans
    row_h = 7

    pdf.set_font("Helvetica", "B", 10)
    pdf.set_fill_color(240, 240, 240)
    pdf.cell(col_num, row_h, "#", border=1, fill=True, align="C")
    pdf.cell(col_ans, row_h, "Ans", border=1, fill=True, align="C")
    pdf.cell(col_exp, row_h, "Explanation", border=1, fill=True)
    pdf.ln(row_h)

    pdf.set_font("Helvetica", "", 9)
    for i, item in enumerate(a.items):
        letter = LETTERS[item["answer_index"]]
        explanation = _pdf_safe(item.get("explanation", ""))

        # Calculate row height from explanation text
        n_lines = pdf.get_string_width(explanation) / col_exp + 1
        rh = max(row_h, int(n_lines) * 5 + 2)

        if pdf.get_y() + rh > pdf.h - 25:
            pdf.add_page()
            pdf.set_font("Helvetica", "B", 10)
            pdf.set_fill_color(240, 240, 240)
            pdf.cell(col_num, row_h, "#", border=1, fill=True, align="C")
            pdf.cell(col_ans, row_h, "Ans", border=1, fill=True, align="C")
            pdf.cell(col_exp, row_h, "Explanation", border=1, fill=True)
            pdf.ln(row_h)
            pdf.set_font("Helvetica", "", 9)

        y0 = pdf.get_y()
        pdf.cell(col_num, rh, str(i + 1), border="LBR", align="C")
        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(col_ans, rh, letter, border="LBR", align="C")
        pdf.set_font("Helvetica", "", 9)
        x_exp = pdf.get_x()
        pdf.multi_cell(col_exp, 5, explanation, border=0)
        y1 = max(pdf.get_y(), y0 + rh)
        # draw right and bottom border for explanation cell
        pdf.line(x_exp + col_exp, y0, x_exp + col_exp, y1)
        pdf.line(x_exp, y1, x_exp + col_exp, y1)
        pdf.set_y(y1)

    buf = io.BytesIO()
    pdf.output(buf)
    return buf.getvalue()


def _load_exam(test_id: int, user: User, session: Session, variant: str) -> Assessment:
    if variant not in ("blank", "answered"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="variant must be 'blank' or 'answered'"
        )
    a = session.get(Assessment, test_id)
    if not a or a.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test not found")
    if variant == "answered" and not a.completed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Test has no recorded attempt"
        )
    return a


def _exam_slug(a: Assessment, answered: bool) -> str:
    slug = _header_safe(a.title.replace(" ", "_")[:40])
    return f"{slug}_results" if answered else slug


@router.get("/test/{test_id}/md")
def export_test_md(
    test_id: int,
    variant: str = "blank",
    answer_key: bool = True,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    a = _load_exam(test_id, user, session, variant)
    answered = variant == "answered"
    md = _exam_markdown(a, answered=answered, include_key=answer_key)
    return Response(
        content=md.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{_exam_slug(a, answered)}.md"'},
    )


@router.get("/test/{test_id}/pdf")
def export_test_pdf(
    test_id: int,
    variant: str = "blank",
    answer_key: bool = True,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    a = _load_exam(test_id, user, session, variant)
    answered = variant == "answered"
    data = _exam_pdf(a, answered=answered, include_key=answer_key)
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{_exam_slug(a, answered)}.pdf"'},
    )


# ── Slide decks (ZIP) ───────────────────────────────────────────────────────
# A deck on disk is already self-contained (CSS/JS inline, audio relative), so a
# zip is close to a straight copy. The one thing that would break offline is an
# absolute /media/... image reference, which is rewritten to a bundled
# images/ path below.

_DECK_MEDIA_REF = re.compile(r'(?:src|href)="(/media/([A-Za-z0-9._-]+))"')


def _safe_name(text: str, limit: int = 48) -> str:
    """Filesystem-safe folder name — ASCII, no separators, never empty."""
    cleaned = re.sub(r"[^A-Za-z0-9._ -]", "", text).strip().replace(" ", "_")
    return cleaned[:limit] or "lesson"


def _deck_arcname(lesson: Lesson) -> str:
    return f"M{lesson.module_idx + 1:02d}L{lesson.lesson_idx + 1:02d}_{_safe_name(lesson.title)}"


def _add_deck(zf: zipfile.ZipFile, deck_dir: Path, root: str) -> int:
    """Add one deck directory to the zip under `root/`. Returns files written.

    Audio is stored, not deflated — mp3 is already compressed and re-deflating
    it costs CPU for ~0% gain on the dominant share of the bundle.
    """
    index = deck_dir / "index.html"
    if not index.is_file():
        return 0

    html = index.read_text(encoding="utf-8")
    images: dict[str, Path] = {}
    for full_ref, filename in _DECK_MEDIA_REF.findall(html):
        candidate = (MEDIA_ROOT / filename).resolve()
        # Never bundle anything that resolves outside MEDIA_ROOT.
        if candidate.is_file() and candidate.is_relative_to(MEDIA_ROOT.resolve()):
            images[filename] = candidate
            html = html.replace(f'"{full_ref}"', f'"images/{filename}"')

    written = 0
    zf.writestr(f"{root}/index.html", html, compress_type=zipfile.ZIP_DEFLATED)
    written += 1
    for name, src in images.items():
        zf.write(src, f"{root}/images/{name}", compress_type=zipfile.ZIP_STORED)
        written += 1
    for f in sorted(deck_dir.rglob("*")):
        if not f.is_file() or f.name == "index.html":
            continue
        rel = f.relative_to(deck_dir).as_posix()
        compress = (
            zipfile.ZIP_STORED
            if f.suffix.lower() in (".mp3", ".mp4", ".png", ".jpg")
            else zipfile.ZIP_DEFLATED
        )
        zf.write(f, f"{root}/{rel}", compress_type=compress)
        written += 1
    return written


_LAUNCHER_CSS = (
    "body{background:#0a0a0a;color:#c0c0c0;font-family:'Inter',system-ui,sans-serif;"
    "margin:0;padding:3rem 6vw;line-height:1.6}"
    "h1{font-family:Georgia,serif;color:#7fdcff;font-size:2.2rem;margin:0 0 .3rem}"
    ".sub{color:#8a8a92;margin-bottom:2rem}"
    "h2{font-family:Georgia,serif;color:#c0c0c0;font-size:1.15rem;margin:2rem 0 .6rem;"
    "border-bottom:1px solid #26262c;padding-bottom:.3rem}"
    "a{display:block;color:#00bfff;text-decoration:none;padding:.45rem .8rem;"
    "border:1px solid #26262c;border-radius:8px;margin-bottom:.4rem;max-width:52rem}"
    "a:hover{border-color:#2a6e85;background:#17171b}"
    ".meta{color:#8a8a92;font-size:.85rem;float:right}"
)


def _launcher_html(cur: Curriculum, entries: list[tuple[str, str, str, float]]) -> str:
    """Offline index so the bundle opens to one clickable page, not N folders."""
    from html import escape

    by_module: dict[str, list[tuple[str, str, float]]] = {}
    for module_title, lesson_title, arc, duration in entries:
        by_module.setdefault(module_title, []).append((lesson_title, arc, duration))

    parts = [
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="UTF-8" />',
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">',
        f"<title>{escape(cur.title)} — Presentations</title>",
        f"<style>{_LAUNCHER_CSS}</style>\n</head>\n<body>",
        f"<h1>{escape(cur.title)}</h1>",
        f'<p class="sub">{len(entries)} narrated presentation'
        f'{"s" if len(entries) != 1 else ""} · offline copy · open any lesson below</p>',
    ]
    for module_title, lessons in by_module.items():
        parts.append(f"<h2>{escape(module_title)}</h2>")
        for lesson_title, arc, duration in lessons:
            mins = f"{round(duration / 60)} min" if duration else ""
            parts.append(
                f'<a href="{escape(arc)}/index.html">'
                f'<span class="meta">{mins}</span>{escape(lesson_title)}</a>'
            )
    parts.append("</body>\n</html>\n")
    return "\n".join(parts)


def _zip_response(tmp_path: Path, filename: str) -> FileResponse:
    return FileResponse(
        tmp_path,
        media_type="application/zip",
        filename=filename,
        headers={"Content-Disposition": f'attachment; filename="{_header_safe(filename)}"'},
        # Streamed from disk rather than held in memory: a 40-lesson bundle is
        # ~240 MB of audio.
        background=BackgroundTask(lambda: tmp_path.unlink(missing_ok=True)),
    )


def _ready_assets(session: Session, curriculum_id: int) -> list[tuple[LessonAsset, Lesson]]:
    from sqlmodel import select as sel

    rows = session.exec(
        sel(LessonAsset, Lesson)
        .join(Lesson, Lesson.id == LessonAsset.lesson_id)  # type: ignore[arg-type]
        .where(LessonAsset.curriculum_id == curriculum_id, LessonAsset.kind == AssetKind.slides)
    ).all()
    # `stale` decks still play — they are merely older than the lesson.
    return [
        (a, x) for a, x in rows if a.status in (AssetStatus.ready, AssetStatus.stale) and a.path
    ]


@router.get("/curriculum/{curriculum_id}/slides")
def export_curriculum_slides(
    curriculum_id: int,
    # Selected on the Presentations tile -> only those decks. Omitted/empty ->
    # every deck, same as before this option existed.
    lesson_ids: Optional[list[int]] = Query(None),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> FileResponse:
    """ZIP every narrated deck in a curriculum, plus an offline launcher page."""
    cur = session.get(Curriculum, curriculum_id)
    if not cur or cur.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Curriculum not found")

    assets = _ready_assets(session, curriculum_id)
    if lesson_ids:
        wanted = set(lesson_ids)
        assets = [(a, x) for a, x in assets if x.id in wanted]
    if not assets:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No presentations built for this curriculum yet",
        )

    modules = (cur.structure or {}).get("modules", [])
    root = _safe_name(cur.title)
    fd, tmp_name = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    tmp_path = Path(tmp_name)

    entries: list[tuple[str, str, str, float]] = []
    try:
        with zipfile.ZipFile(tmp_path, "w") as zf:
            for asset, lesson in sorted(assets, key=lambda r: (r[1].module_idx, r[1].lesson_idx)):
                deck_dir = MEDIA_ROOT / asset.path
                arc = _deck_arcname(lesson)
                if _add_deck(zf, deck_dir, f"{root}/{arc}"):
                    module_title = (
                        modules[lesson.module_idx].get("title", "Module")
                        if lesson.module_idx < len(modules)
                        else "Module"
                    )
                    entries.append((module_title, lesson.title, arc, asset.duration_s))
            if not entries:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Presentation files are missing on disk — rebuild them",
                )
            zf.writestr(
                f"{root}/index.html",
                _launcher_html(cur, entries),
                compress_type=zipfile.ZIP_DEFLATED,
            )
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    return _zip_response(tmp_path, f"{root}_presentations.zip")


@router.get("/curriculum/{curriculum_id}/lesson/{module_idx}/{lesson_idx}/slides")
def export_lesson_slides(
    curriculum_id: int,
    module_idx: int,
    lesson_idx: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> FileResponse:
    """ZIP one lesson's narrated deck, self-contained and openable offline."""
    cur = session.get(Curriculum, curriculum_id)
    if not cur or cur.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Curriculum not found")

    match = [
        (a, x)
        for a, x in _ready_assets(session, curriculum_id)
        if x.module_idx == module_idx and x.lesson_idx == lesson_idx
    ]
    if not match:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No presentation built for this lesson yet",
        )
    asset, lesson = match[0]

    arc = _deck_arcname(lesson)
    fd, tmp_name = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp_path, "w") as zf:
            if not _add_deck(zf, MEDIA_ROOT / asset.path, arc):
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Presentation files are missing on disk — rebuild it",
                )
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    return _zip_response(tmp_path, f"{arc}.zip")
