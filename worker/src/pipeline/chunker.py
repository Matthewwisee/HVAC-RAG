"""
Splits a document string into overlapping chunks for embedding.
Chunk size and overlap come from settings so they're tunable without code changes.
"""
from langchain_text_splitters import RecursiveCharacterTextSplitter

from shared.config import settings


def chunk_document(text: str) -> list[tuple[int, str]]:
    """
    Returns a list of (chunk_index, chunk_text) tuples.
    Returns an empty list if text is blank.
    """
    if not text or not text.strip():
        return []

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
    )
    chunks = splitter.split_text(text)
    return list(enumerate(chunks))
