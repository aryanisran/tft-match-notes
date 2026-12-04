"""CommunityDragon static data fetcher, local JSON cache (`data/cdragon_cache.json`), and ID-to-name translator."""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Callable

import httpx

logger = logging.getLogger(__name__)

CDRAGON_TFT_URL = "https://raw.communitydragon.org/latest/cdragon/tft/en_us.json"
DEFAULT_CACHE_TTL_SECONDS = 7 * 24 * 60 * 60

_PREFIX_RE = re.compile(
    r"^(?:TFT\d*_|Set\d+_|DA_(?:\d+_)?)(?:Item_|Augment_|Trait_)?|^(?:Item_|Augment_|Trait_)",
    re.IGNORECASE,
)

_SET19_POSTFIX_RE = re.compile(r"(?:[\s_]|(?<=[a-zA-Z]))19(?=$|[\s_]|[A-Z])")


def _strip_set19_postfix(text: str) -> str:
    """Remove Set 19 numeric postfix tokens (e.g., `Pyke19`, `Renegade 19`, `DrMundo19_UniqueTrait`)."""
    stripped = _SET19_POSTFIX_RE.sub("", text)
    stripped = re.sub(r"\s+", " ", stripped).strip()
    return stripped or text


def humanize_internal_id(raw_id: str) -> str:
    """Convert an internal Riot/CDragon ID into a readable fallback name."""
    cleaned = raw_id.strip()
    if not cleaned:
        return raw_id

    stripped = _PREFIX_RE.sub("", cleaned)
    if stripped:
        cleaned = stripped

    cleaned = _strip_set19_postfix(cleaned)

    cleaned = cleaned.replace("_", " ")
    cleaned = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", cleaned)
    cleaned = re.sub(r"([a-z])([A-Z])", r"\1 \2", cleaned)
    cleaned = re.sub(r"([a-zA-Z])(\d)", r"\1 \2", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or raw_id


def _is_augment_entry(entry: dict[str, Any]) -> bool:
    api_name = str(entry.get("apiName", "")).lower()
    icon = str(entry.get("icon", "")).lower()
    return "augment" in api_name or "augment" in icon


def _extract_named_entries(entries: Any, target: dict[str, str]) -> None:
    if not isinstance(entries, list):
        return
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        api_name = entry.get("apiName")
        name = entry.get("name")
        if isinstance(api_name, str) and api_name and isinstance(name, str) and name:
            target[api_name] = name


def parse_cdragon_payload(raw: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Extract normalized ID-to-name mappings from CommunityDragon TFT JSON."""
    champions: dict[str, str] = {}
    traits: dict[str, str] = {}
    items: dict[str, str] = {}
    augments: dict[str, str] = {}

    top_items = raw.get("items")
    if isinstance(top_items, list):
        for entry in top_items:
            if not isinstance(entry, dict):
                continue
            api_name = entry.get("apiName")
            name = entry.get("name")
            if not (isinstance(api_name, str) and api_name and isinstance(name, str) and name):
                continue
            items[api_name] = name
            if _is_augment_entry(entry):
                augments[api_name] = name

    set_entries: list[dict[str, Any]] = []
    set_data = raw.get("setData")
    if isinstance(set_data, list):
        set_entries.extend(s for s in set_data if isinstance(s, dict))

    sets_dict = raw.get("sets")
    if isinstance(sets_dict, dict):
        for key, value in sets_dict.items():
            if isinstance(value, dict):
                entry = dict(value)
                if "number" not in entry:
                    try:
                        entry["number"] = int(key)
                    except (TypeError, ValueError):
                        entry["number"] = 0
                set_entries.append(entry)

    def _set_sort_key(item: dict[str, Any]) -> int:
        num = item.get("number", 0)
        return num if isinstance(num, int) else 0

    for set_obj in sorted(set_entries, key=_set_sort_key):
        _extract_named_entries(set_obj.get("champions"), champions)
        _extract_named_entries(set_obj.get("traits"), traits)
        _extract_named_entries(set_obj.get("items"), items)

        set_augments = set_obj.get("augments")
        if isinstance(set_augments, list):
            for aug in set_augments:
                if isinstance(aug, dict):
                    _extract_named_entries([aug], augments)
                elif isinstance(aug, str) and aug:
                    resolved = items.get(aug) or augments.get(aug)
                    if resolved:
                        augments[aug] = resolved

    return {
        "champions": champions,
        "traits": traits,
        "items": items,
        "augments": augments,
    }


class CDragonMapper:
    """Fetches, caches, and translates CommunityDragon TFT internal IDs."""

    def __init__(
        self,
        cache_path: Path = Path("data/cdragon_cache.json"),
        *,
        ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
        url: str = CDRAGON_TFT_URL,
        client: httpx.Client | None = None,
        time_fn: Callable[[], float] = time.time,
    ) -> None:
        self.cache_path = Path(cache_path)
        self.ttl_seconds = ttl_seconds
        self.url = url
        self._client = client
        self._time_fn = time_fn

        self.champions: dict[str, str] = {}
        self.traits: dict[str, str] = {}
        self.items: dict[str, str] = {}
        self.augments: dict[str, str] = {}

        self._champions_lower: dict[str, str] = {}
        self._traits_lower: dict[str, str] = {}
        self._items_lower: dict[str, str] = {}
        self._augments_lower: dict[str, str] = {}

    def _apply_mappings(self, mappings: dict[str, dict[str, str]]) -> None:
        self.champions = dict(mappings.get("champions", {}))
        self.traits = dict(mappings.get("traits", {}))
        self.items = dict(mappings.get("items", {}))
        self.augments = dict(mappings.get("augments", {}))

        self._champions_lower = {k.lower(): v for k, v in self.champions.items()}
        self._traits_lower = {k.lower(): v for k, v in self.traits.items()}
        self._items_lower = {k.lower(): v for k, v in self.items.items()}
        self._augments_lower = {k.lower(): v for k, v in self.augments.items()}

    def _read_cache(self) -> dict[str, Any] | None:
        if not self.cache_path.exists():
            return None
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed to read CommunityDragon cache at %s: %s", self.cache_path, exc)
            return None

        if not isinstance(data, dict):
            return None
        fetched_at = data.get("fetched_at")
        if not isinstance(fetched_at, (int, float)):
            return None
        for section in ("champions", "traits", "items", "augments"):
            if not isinstance(data.get(section), dict):
                return None
        return data

    def _write_cache(self, mappings: dict[str, dict[str, str]]) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "fetched_at": self._time_fn(),
            "source_url": self.url,
            "champions": mappings["champions"],
            "traits": mappings["traits"],
            "items": mappings["items"],
            "augments": mappings["augments"],
        }
        self.cache_path.write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )

    def _fetch_remote(self) -> dict[str, dict[str, str]]:
        if self._client is not None:
            response = self._client.get(self.url, timeout=60.0)
            response.raise_for_status()
            return parse_cdragon_payload(response.json())

        with httpx.Client(timeout=60.0, follow_redirects=True) as client:
            response = client.get(self.url)
            response.raise_for_status()
            return parse_cdragon_payload(response.json())

    def load(self, *, force_refresh: bool = False) -> None:
        """Load CommunityDragon mappings from fresh cache or remote endpoint."""
        cached = self._read_cache()
        if cached is not None and not force_refresh:
            age = self._time_fn() - float(cached["fetched_at"])
            if age < self.ttl_seconds:
                self._apply_mappings(cached)
                logger.debug("Loaded CommunityDragon mappings from cache (%s)", self.cache_path)
                return

        try:
            mappings = self._fetch_remote()
        except Exception as exc:
            if cached is not None:
                logger.warning(
                    "Failed to refresh CommunityDragon data (%s); using stale cache at %s",
                    exc,
                    self.cache_path,
                )
                self._apply_mappings(cached)
                return
            raise

        self._write_cache(mappings)
        self._apply_mappings(mappings)
        logger.info(
            "Cached CommunityDragon data (%d champions, %d traits, %d items, %d augments)",
            len(self.champions),
            len(self.traits),
            len(self.items),
            len(self.augments),
        )

    def translate_champion(self, character_id: str) -> str:
        """Translate an internal champion ID (e.g., `TFT13_Jinx`) to its display name."""
        if not character_id:
            return character_id
        resolved = (
            self.champions.get(character_id)
            or self._champions_lower.get(character_id.lower())
            or humanize_internal_id(character_id)
        )
        return _strip_set19_postfix(resolved)

    def translate_trait(self, trait_id: str) -> str:
        """Translate an internal trait ID (e.g., `TFT13_Sniper`) to its display name."""
        if not trait_id:
            return trait_id
        resolved = (
            self.traits.get(trait_id)
            or self._traits_lower.get(trait_id.lower())
            or humanize_internal_id(trait_id)
        )
        return _strip_set19_postfix(resolved)

    def translate_item(self, item_id: str) -> str:
        """Translate an internal item ID (e.g., `TFT_Item_GuinsoosRageblade`) to its display name."""
        if not item_id:
            return item_id
        return (
            self.items.get(item_id)
            or self._items_lower.get(item_id.lower())
            or humanize_internal_id(item_id)
        )

    def translate_augment(self, augment_id: str) -> str:
        """Translate an internal augment ID to its display name."""
        if not augment_id:
            return augment_id
        return (
            self.augments.get(augment_id)
            or self._augments_lower.get(augment_id.lower())
            or self.items.get(augment_id)
            or self._items_lower.get(augment_id.lower())
            or humanize_internal_id(augment_id)
        )
