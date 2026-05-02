"""
Async Limble CMMS API v2 client.

Auth:   Basic base64(CLIENT_ID:CLIENT_SECRET)
Limits: 4000 GET/hr, 360 GET/min. Sleep when X-RateLimit-Minute-Remaining < 10.
Pages:  limit/page query params, max limit=1000.
429:    Exponential backoff, 5 attempts max.
"""
import asyncio
import base64
import logging
from typing import Any, AsyncIterator

import httpx

from shared.config import settings
from src.limble.models import LimbleTask

logger = logging.getLogger(__name__)

_RATE_LIMIT_BUFFER = 10   # sleep when remaining requests in window drops below this
_PAGE_SIZE = 1000
_TIMEOUT = 30.0


class LimbleClient:
    def __init__(self) -> None:
        raw = f"{settings.limble_client_id}:{settings.limble_client_secret}"
        token = base64.b64encode(raw.encode()).decode()
        self._headers = {"Authorization": f"Basic {token}"}
        self._base_url = (settings.limble_base_url or "").rstrip("/")
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "LimbleClient":
        self._client = httpx.AsyncClient(
            headers=self._headers,
            timeout=_TIMEOUT,
        )
        return self

    async def __aexit__(self, *_: Any) -> None:
        if self._client:
            await self._client.aclose()

    # ── Internal request layer ───────────────────────────────────────────────

    async def _request(self, path: str, params: dict | None = None) -> Any:
        assert self._client, "Use LimbleClient as an async context manager"
        url = f"{self._base_url}{path}"
        backoff = 10

        for attempt in range(5):
            try:
                response = await self._client.get(url, params=params)
            except httpx.TimeoutException:
                logger.warning("Timeout on %s (attempt %d)", path, attempt + 1)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 120)
                continue

            if response.status_code == 401:
                raise RuntimeError(
                    "Limble auth failed — check LIMBLE_CLIENT_ID and LIMBLE_CLIENT_SECRET"
                )

            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After")
                sleep_seconds = (
                    int(retry_after)
                    if retry_after and retry_after.isdigit()
                    else backoff
                )
                logger.warning(
                    "429 rate-limited on %s — sleeping %ds (attempt %d)",
                    path, sleep_seconds, attempt + 1,
                )
                await asyncio.sleep(sleep_seconds)
                backoff = min(backoff * 2, 120)
                continue

            response.raise_for_status()
            await self._maybe_sleep_for_rate_limit(response)
            return response.json()

        raise RuntimeError(f"GET {path} failed after 5 retries")

    async def _maybe_sleep_for_rate_limit(self, response: httpx.Response) -> None:
        header = response.headers.get("X-RateLimit-Minute-Remaining")
        if header is not None:
            try:
                remaining = int(header)
            except ValueError:
                return
            if remaining < _RATE_LIMIT_BUFFER:
                logger.info(
                    "Rate limit low (%d remaining) — sleeping 60s", remaining
                )
                await asyncio.sleep(60)

    # ── Pagination ───────────────────────────────────────────────────────────

    async def _paginate(
        self, path: str, params: dict | None = None
    ) -> AsyncIterator[list[dict]]:
        params = dict(params or {})
        params["limit"] = _PAGE_SIZE
        page = 1

        while True:
            params["page"] = page
            data = await self._request(path, params=params)

            # Limble may return a bare list or a dict wrapper
            if isinstance(data, list):
                items: list[dict] = data
            elif isinstance(data, dict):
                items = (
                    data.get("response")
                    or data.get("data")
                    or data.get("results")
                    or []
                )
            else:
                items = []

            if not items:
                break

            yield items

            if len(items) < _PAGE_SIZE:
                break

            page += 1

    # ── Public API methods ───────────────────────────────────────────────────

    async def list_locations(self) -> AsyncIterator[dict]:
        async for page in self._paginate("/v2/locations"):
            for item in page:
                yield item

    async def list_assets(self, location_id: int) -> AsyncIterator[dict]:
        async for page in self._paginate(
            "/v2/assets", {"locationID": location_id}
        ):
            for item in page:
                yield item

    async def list_tasks(
        self,
        location_id: int,
        asset_ids: list[int] | None = None,
    ) -> AsyncIterator[LimbleTask]:
        params: dict[str, Any] = {"locationID": location_id}
        if asset_ids:
            params["assetID"] = ",".join(str(i) for i in asset_ids)

        async for page in self._paginate("/v2/tasks", params):
            for raw in page:
                try:
                    yield LimbleTask.model_validate(raw)
                except Exception:
                    logger.exception(
                        "Failed to parse task %s — skipping", raw.get("taskID")
                    )

    async def get_task_instructions(self, task_id: int) -> list[dict]:
        """Returns raw instruction objects from GET /v2/tasks/{id}/instructions."""
        data = await self._request(f"/v2/tasks/{task_id}/instructions")
        if isinstance(data, list):
            return data
        logger.warning(
            "Unexpected instructions response type for task %d: %s",
            task_id, type(data).__name__,
        )
        return []

    async def get_status(self, status_id: int) -> str:
        """
        Returns the human-readable name for a Limble statusID.
        Falls back to 'status_{id}' if the API response has no recognisable name field.
        """
        data = await self._request("/v2/statuses/", params={"statuses": status_id})

        obj: dict | None = None
        if isinstance(data, list) and data:
            obj = data[0]
        elif isinstance(data, dict):
            obj = data

        if obj:
            name = obj.get("name") or obj.get("statusName")
            if name and isinstance(name, str):
                return name

        logger.warning(
            "Could not determine name for Limble statusID=%d — using fallback", status_id
        )
        return f"status_{status_id}"
