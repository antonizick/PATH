"""Per-type text extraction for knowledge sources.

Single entry point: extract_text(path, kind) -> str.
Raises ValueError on unsupported kind, and on a URL that the outbound trust
boundary refused. Returns empty string (not crash) on unextractable content
(e.g. a scanned PDF with no embedded text, or a page with no article body).

URL sources are fetched through `net_fetch.fetch_and_extract` — never directly.
See that module for why: this path takes a URL straight from an authenticated
user, so an unguarded fetch here is server-side request forgery against whatever
the host can reach, including cloud instance metadata.
"""

from pathlib import Path

from .models import SourceKind
from .net_fetch import NO_ARTICLE_TEXT, fetch_and_extract


def _extract_pdf(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(path)
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n\n".join(p for p in pages if p.strip())


def _extract_docx(path: Path) -> str:
    from docx import Document

    doc = Document(path)
    return "\n\n".join(p.text for p in doc.paragraphs if p.text.strip())


def _extract_pptx(path: Path) -> str:
    from pptx import Presentation

    prs = Presentation(path)
    parts: list[str] = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                text = shape.text_frame.text.strip()
                if text:
                    parts.append(text)
    return "\n\n".join(parts)


def _extract_xlsx(path: Path) -> str:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    parts: list[str] = []
    for ws in wb.worksheets:
        rows: list[str] = []
        for row in ws.iter_rows(values_only=True):
            cells = [str(c) if c is not None else "" for c in row]
            if any(cells):
                rows.append("\t".join(cells))
        if rows:
            parts.append(f"[{ws.title}]\n" + "\n".join(rows))
    wb.close()
    return "\n\n".join(parts)


def _extract_plaintext(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _extract_url(url: str) -> str:
    text, err = fetch_and_extract(url)
    if err == NO_ARTICLE_TEXT:
        return ""  # fetched fine, nothing to extract — caller's empty-text path
    if err:
        raise ValueError(err)  # blocked or failed: surface the reason on the source
    return text


def extract_text(path_or_url: str, kind: SourceKind) -> str:
    """Extract text from a file path or URL based on kind.

    Returns extracted text (may be empty for unextractable content like scanned PDFs).
    Raises ValueError for unsupported kinds.
    """
    if kind == SourceKind.url:
        return _extract_url(path_or_url)

    path = Path(path_or_url)

    extractors = {
        SourceKind.pdf: _extract_pdf,
        SourceKind.docx: _extract_docx,
        SourceKind.pptx: _extract_pptx,
        SourceKind.xlsx: _extract_xlsx,
        SourceKind.txt: _extract_plaintext,
        SourceKind.md: _extract_plaintext,
    }

    fn = extractors.get(kind)
    if fn is None:
        raise ValueError(f"Unsupported source kind for extraction: {kind}")
    return fn(path)
