from __future__ import annotations

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.core.config import settings

SEPARATORS = ["\n\n", "\n", ". ", " ", ""]


def split(pages: list[tuple[int | None, str]]) -> list[tuple[int | None, str]]:
    """Split page text into overlapping chunks and keep the page number."""
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=settings.ingest_chunk_size,
        chunk_overlap=settings.ingest_chunk_overlap,
        separators=SEPARATORS,
    )
    out: list[tuple[int | None, str]] = []
    for page, text in pages:
        text = text.strip()
        if not text:
            continue
        for piece in splitter.split_text(text):
            piece = piece.strip()
            if len(piece) >= 20:
                out.append((page, piece))
    return out
