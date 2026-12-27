"""Smoke test for extract.py — runs offline, no DB needed."""

import tempfile
import os

from app.extract import extract_text
from app.models import SourceKind


def test_txt():
    with tempfile.NamedTemporaryFile(suffix=".txt", mode="w", delete=False) as f:
        f.write("Hello, this is a test document.\nLine two.")
        path = f.name
    result = extract_text(path, SourceKind.txt)
    assert "Hello" in result and "Line two" in result, f"FAIL: {result!r}"
    os.unlink(path)
    print("PASS: txt")


def test_md():
    with tempfile.NamedTemporaryFile(suffix=".md", mode="w", delete=False) as f:
        f.write("# Title\n\nSome **bold** content.")
        path = f.name
    result = extract_text(path, SourceKind.md)
    assert "Title" in result and "bold" in result, f"FAIL: {result!r}"
    os.unlink(path)
    print("PASS: md")


def test_docx():
    from docx import Document

    doc = Document()
    doc.add_paragraph("This is a test DOCX paragraph.")
    doc.add_paragraph("Second paragraph here.")
    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as f:
        path = f.name
    doc.save(path)
    result = extract_text(path, SourceKind.docx)
    assert "test DOCX paragraph" in result, f"FAIL: {result!r}"
    os.unlink(path)
    print("PASS: docx")


def test_xlsx():
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(["Name", "Score"])
    ws.append(["Alice", 95])
    ws.append(["Bob", 87])
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
        path = f.name
    wb.save(path)
    result = extract_text(path, SourceKind.xlsx)
    assert "Alice" in result and "95" in result, f"FAIL: {result!r}"
    os.unlink(path)
    print("PASS: xlsx")


def test_pptx():
    from pptx import Presentation

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Test Slide Title"
    with tempfile.NamedTemporaryFile(suffix=".pptx", delete=False) as f:
        path = f.name
    prs.save(path)
    result = extract_text(path, SourceKind.pptx)
    assert "Test Slide Title" in result, f"FAIL: {result!r}"
    os.unlink(path)
    print("PASS: pptx")


if __name__ == "__main__":
    test_txt()
    test_md()
    test_docx()
    test_xlsx()
    test_pptx()
    print("\nAll extraction tests passed.")
