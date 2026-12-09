"""Query the Notion database to deduplicate by Match ID and create new match review pages."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Sequence

from notion_client import Client
from notion_client.errors import APIResponseError

logger = logging.getLogger(__name__)

_NOTION_FILTER_OR_LIMIT = 100
_NOTION_BLOCK_CHUNK_SIZE = 100
_TRANSIENT_STATUS_CODES = frozenset({500, 502, 503, 504})


def _extract_plain_text(prop_value: dict[str, Any] | None) -> str:
    if not isinstance(prop_value, dict):
        return ""
    prop_type = prop_value.get("type")
    if prop_type in ("rich_text", "title"):
        items = prop_value.get(prop_type) or []
        return "".join(
            str(item.get("plain_text") or (item.get("text") or {}).get("content") or "")
            for item in items
            if isinstance(item, dict)
        ).strip()
    if prop_type == "number":
        num = prop_value.get("number")
        return "" if num is None else str(num)
    return ""


class NotionSync:
    """Client wrapper for Notion schema discovery, Match ID deduplication, and page creation."""

    def __init__(
        self,
        token: str,
        database_id: str,
        *,
        client: Any | None = None,
        min_request_interval: float = 0.35,
        max_retries: int = 3,
        sleep_fn: Callable[[float], None] = time.sleep,
        monotonic_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.database_id = database_id
        self._client = client or Client(auth=token)
        self.min_request_interval = min_request_interval
        self.max_retries = max_retries
        self._sleep_fn = sleep_fn
        self._monotonic_fn = monotonic_fn
        self._last_request_at: float | None = None

        self._schema_loaded = False
        self._data_source_id: str | None = None
        self._property_types: dict[str, str] = {}
        self._title_property: str = "Title"

    def _pace_request(self) -> None:
        if self._last_request_at is not None and self.min_request_interval > 0:
            elapsed = self._monotonic_fn() - self._last_request_at
            remaining = self.min_request_interval - elapsed
            if remaining > 0:
                self._sleep_fn(remaining)

    @staticmethod
    def _parse_retry_after(exc: APIResponseError, default: float) -> float:
        headers = getattr(exc, "headers", None)
        if headers:
            raw = headers.get("Retry-After") or headers.get("retry-after")
            if raw:
                try:
                    parsed = float(raw)
                    if parsed > 0:
                        return parsed
                except ValueError:
                    pass
        return default

    def _call_with_retry(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        for attempt in range(self.max_retries + 1):
            self._pace_request()
            try:
                result = fn(*args, **kwargs)
                self._last_request_at = self._monotonic_fn()
                return result
            except APIResponseError as exc:
                self._last_request_at = self._monotonic_fn()
                status = getattr(exc, "status", None)
                if status == 429 and attempt < self.max_retries:
                    delay = self._parse_retry_after(exc, default=2.0) + 0.1
                    self._sleep_fn(delay)
                    continue
                if status in _TRANSIENT_STATUS_CODES and attempt < self.max_retries:
                    self._sleep_fn(1.0 * (2**attempt))
                    continue
                raise

    def _ensure_schema(self) -> None:
        if self._schema_loaded:
            return

        db = self._call_with_retry(
            self._client.databases.retrieve,
            database_id=self.database_id,
        )

        data_sources = db.get("data_sources") if isinstance(db, dict) else None
        if (
            isinstance(data_sources, list)
            and data_sources
            and hasattr(self._client, "data_sources")
        ):
            self._data_source_id = str(data_sources[0]["id"])
            ds = self._call_with_retry(
                self._client.data_sources.retrieve,
                data_source_id=self._data_source_id,
            )
            props = ds.get("properties", {}) if isinstance(ds, dict) else {}
        else:
            self._data_source_id = None
            props = db.get("properties", {}) if isinstance(db, dict) else {}

        self._property_types = {
            name: str(meta.get("type", ""))
            for name, meta in props.items()
            if isinstance(meta, dict)
        }
        self._title_property = next(
            (name for name, prop_type in self._property_types.items() if prop_type == "title"),
            "Title",
        )
        self._schema_loaded = True

    @property
    def title_property(self) -> str:
        """Return the Notion database's title property name."""
        self._ensure_schema()
        return self._title_property

    @property
    def property_types(self) -> dict[str, str]:
        """Return a mapping of Notion property names to their Notion types."""
        self._ensure_schema()
        return dict(self._property_types)

    @property
    def data_source_id(self) -> str | None:
        """Return the resolved Notion data source ID (API 2025-09-03+) if available."""
        self._ensure_schema()
        return self._data_source_id

    def _query_pages(self, *, filter_obj: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        cursor: str | None = None

        while True:
            kwargs: dict[str, Any] = {"page_size": 100}
            if filter_obj is not None:
                kwargs["filter"] = filter_obj
            if cursor is not None:
                kwargs["start_cursor"] = cursor

            if self._data_source_id is not None:
                response = self._call_with_retry(
                    self._client.data_sources.query,
                    data_source_id=self._data_source_id,
                    **kwargs,
                )
            else:
                response = self._call_with_retry(
                    self._client.databases.query,
                    database_id=self.database_id,
                    **kwargs,
                )

            results.extend(response.get("results") or [])
            if not response.get("has_more"):
                break
            cursor = response.get("next_cursor")
            if not cursor:
                break

        return results

    def get_existing_match_ids(
        self,
        match_ids: Sequence[str] | None = None,
    ) -> set[str]:
        """Return Match IDs already present in the Notion database."""
        unique_ids: list[str] | None = None
        if match_ids is not None:
            unique_ids = list(dict.fromkeys(mid for mid in match_ids if mid))
            if not unique_ids:
                return set()

        self._ensure_schema()
        if "Match ID" not in self._property_types:
            logger.warning(
                "Property 'Match ID' not found in Notion database schema; skipping deduplication query."
            )
            return set()

        match_id_type = self._property_types["Match ID"]
        filter_key = "title" if match_id_type == "title" else "rich_text"

        pages: list[dict[str, Any]] = []
        if unique_ids is not None:
            for i in range(0, len(unique_ids), _NOTION_FILTER_OR_LIMIT):
                batch = unique_ids[i : i + _NOTION_FILTER_OR_LIMIT]
                filter_obj = {
                    "or": [
                        {"property": "Match ID", filter_key: {"equals": mid}}
                        for mid in batch
                    ]
                }
                pages.extend(self._query_pages(filter_obj=filter_obj))
        else:
            pages.extend(self._query_pages())

        existing: set[str] = set()
        for page in pages:
            props = page.get("properties") or {}
            text = _extract_plain_text(props.get("Match ID"))
            if text:
                existing.add(text)
        return existing

    def create_match_page(
        self,
        properties: dict[str, Any],
        children: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Create a match review page in Notion, chunking children beyond 100 blocks."""
        self._ensure_schema()
        if self._data_source_id is not None:
            parent: dict[str, Any] = {
                "type": "data_source_id",
                "data_source_id": self._data_source_id,
            }
        else:
            parent = {"database_id": self.database_id}

        initial_children = children[:_NOTION_BLOCK_CHUNK_SIZE]
        page = self._call_with_retry(
            self._client.pages.create,
            parent=parent,
            properties=properties,
            children=initial_children,
        )

        remaining = children[_NOTION_BLOCK_CHUNK_SIZE:]
        if remaining:
            page_id = page["id"]
            for i in range(0, len(remaining), _NOTION_BLOCK_CHUNK_SIZE):
                chunk = remaining[i : i + _NOTION_BLOCK_CHUNK_SIZE]
                self._call_with_retry(
                    self._client.blocks.children.append,
                    block_id=page_id,
                    children=chunk,
                )

        return page
