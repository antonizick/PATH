"""CSV/TSV parser for question-answer pairs.

Auto-detects comma vs. tab delimiter. Auto-detects and skips header row.
Returns list of (question, correct_answer) tuples.
"""

import csv
import io


def parse_qa_csv(text: str) -> list[tuple[str, str]]:
    """Parse CSV/TSV with question and correct_answer columns.

    Auto-detects delimiter (comma or tab). Skips header row if detected.
    Returns list of (question, correct_answer) tuples.

    Raises:
        ValueError: On empty input, malformed CSV, or no valid pairs found.
    """
    if not text or not text.strip():
        raise ValueError("CSV is empty")

    # Sniff delimiter from first few lines
    sample = "\n".join(text.split("\n")[:10])
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t")
    except csv.Error:
        # Fallback: guess delimiter by counting commas vs tabs
        comma_count = text.count(",")
        tab_count = text.count("\t")
        dialect = "excel-tab" if tab_count > comma_count else "excel"

    reader = csv.reader(io.StringIO(text), dialect)
    rows = list(reader)

    if not rows:
        raise ValueError("CSV has no rows")

    # Filter out empty rows
    rows = [r for r in rows if any(c.strip() for c in r)]

    if not rows:
        raise ValueError("CSV has no non-empty rows")

    first = rows[0]
    if len(first) < 2:
        raise ValueError("CSV must have at least 2 columns (question, correct_answer)")

    # Auto-detect header: check if first row contains likely header words
    header_words = {"question", "answer", "correct_answer", "correct", "q", "a", "qa"}
    has_header = any(c.strip().lower().replace(" ", "_") in header_words for c in first[:2])

    data_rows = rows[1:] if has_header else rows
    pairs: list[tuple[str, str]] = []

    for row in data_rows:
        if len(row) < 2:
            continue
        q = row[0].strip()
        a = row[1].strip()
        if q and a:
            pairs.append((q, a))

    if not pairs:
        raise ValueError("No valid question-answer pairs found in CSV")

    return pairs


if __name__ == "__main__":
    # Test: comma-delimited with header
    csv_comma = "question,correct_answer\nWhat is 2+2?,4\nWhat is 3*3?,9"
    print("Comma CSV:", parse_qa_csv(csv_comma))

    # Test: tab-delimited without header
    csv_tab = "What is the capital of France?\tParis\nWhat is the capital of Spain?\tMadrid"
    print("Tab CSV:", parse_qa_csv(csv_tab))

    # Test: error case
    try:
        parse_qa_csv("")
    except ValueError as e:
        print(f"Empty CSV error (expected): {e}")
