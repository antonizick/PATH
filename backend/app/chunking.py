"""Text chunker for knowledge ingestion.

Splits extracted text into overlapping chunks sized for embedding (~800 tokens).
Uses word-boundary splitting with a character-based token approximation.

# lucent: word-split ceiling — upgrade to tiktoken/sentencepiece for precise
#   token counts if retrieval quality suffers on boundary-sensitive content
"""


def chunk_text(
    text: str,
    chunk_size: int = 3200,
    overlap: int = 400,
) -> list[str]:
    """Split text into overlapping chunks by character count.

    Args:
        text: Source text to chunk.
        chunk_size: Target chunk size in characters (~800 tokens at ~4 chars/token).
        overlap: Character overlap between consecutive chunks.

    Returns:
        List of text chunks. Empty list if text is empty/whitespace.
    """
    text = text.strip()
    if not text:
        return []

    # Single chunk if text fits
    if len(text) <= chunk_size:
        return [text]

    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = start + chunk_size

        # Try to break at a word boundary (look back up to 200 chars)
        if end < len(text):
            boundary = text.rfind(" ", max(start, end - 200), end)
            if boundary > start:
                end = boundary

        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)

        # Advance by chunk_size minus overlap
        start = end - overlap if end < len(text) else len(text)

    return chunks


if __name__ == "__main__":
    # Runnable check: verify chunking produces expected output
    sample = "word " * 2000  # 10000 chars
    result = chunk_text(sample)
    assert len(result) > 1, f"Expected multiple chunks, got {len(result)}"
    assert all(len(c) <= 3200 for c in result), "Chunk exceeds max size"
    # Verify overlap: end of chunk N should appear at start of chunk N+1
    for i in range(len(result) - 1):
        tail = result[i][-100:]
        assert tail in result[i + 1], f"Chunk {i} tail not found in chunk {i+1} (no overlap)"
    # Edge cases
    assert chunk_text("") == []
    assert chunk_text("   ") == []
    assert chunk_text("short") == ["short"]
    print(f"OK: {len(result)} chunks from {len(sample)} chars, overlap verified")
