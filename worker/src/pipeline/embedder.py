"""
Embedder: wraps the OpenAI embeddings API.

Concurrency is limited by settings.embed_concurrency via asyncio.Semaphore.
Transient failures (429, 5xx) are retried with exponential backoff, max 3 attempts.
Embeddings are returned in the same order as input texts.
"""
import asyncio
import logging

import openai
from openai import AsyncOpenAI

from shared.config import settings

logger = logging.getLogger(__name__)

_MAX_ATTEMPTS = 3
_BASE_BACKOFF = 5  # seconds


class Embedder:
    def __init__(self) -> None:
        self._client = AsyncOpenAI(api_key=settings.openai_api_key)
        self._semaphore = asyncio.Semaphore(settings.embed_concurrency)

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """
        Embed a list of texts, returning embeddings in the same order.
        Acquires the semaphore once per call — the caller controls parallelism
        by awaiting multiple embed_batch calls concurrently.
        """
        if not texts:
            return []

        async with self._semaphore:
            return await self._embed_with_retry(texts)

    async def _embed_with_retry(self, texts: list[str]) -> list[list[float]]:
        backoff = _BASE_BACKOFF

        for attempt in range(_MAX_ATTEMPTS):
            try:
                response = await self._client.embeddings.create(
                    model=settings.openai_embedding_model,
                    input=texts,
                    dimensions=settings.openai_embedding_dimensions,
                )
                # Sort by index to guarantee order matches input
                ordered = sorted(response.data, key=lambda item: item.index)
                return [item.embedding for item in ordered]

            except openai.RateLimitError:
                if attempt == _MAX_ATTEMPTS - 1:
                    raise
                logger.warning(
                    "OpenAI rate limit hit — sleeping %ds (attempt %d/%d)",
                    backoff, attempt + 1, _MAX_ATTEMPTS,
                )
                await asyncio.sleep(backoff)
                backoff *= 2

            except openai.APIStatusError as exc:
                if exc.status_code >= 500:
                    if attempt == _MAX_ATTEMPTS - 1:
                        raise
                    logger.warning(
                        "OpenAI %d error — sleeping %ds (attempt %d/%d)",
                        exc.status_code, backoff, attempt + 1, _MAX_ATTEMPTS,
                    )
                    await asyncio.sleep(backoff)
                    backoff *= 2
                else:
                    raise

        raise RuntimeError("embed_batch failed after all retries — this line should be unreachable")
