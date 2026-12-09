"""Convert enriched Riot MatchDto payloads into Notion database properties and review page blocks."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Mapping

from src.cdragon import CDragonMapper

logger = logging.getLogger(__name__)

_NOTION_RICH_TEXT_LIMIT = 2000
_NOTION_SELECT_NAME_LIMIT = 100

_PATCH_RELEASES_RE = re.compile(r"<Releases/(\d+\.\d+)>")
_PATCH_VERSION_RE = re.compile(r"Version\s+(\d+\.\d+)")
_PATCH_FALLBACK_RE = re.compile(r"(\d+\.\d+)")
_SET_CORE_NAME_RE = re.compile(r"TFTSet(\d+)", re.IGNORECASE)


def parse_patch(
    game_version: str | None,
    *,
    tft_set_number: int | str | None = None,
    tft_set_core_name: str | None = None,
    fallback_patch: str | None = None,
) -> str:
    """Extract a clean `X.Y` patch string from Riot's `info.game_version`.

    Falls back to ``fallback_patch`` (if provided), then ``Set <N>`` derived from
    ``tft_set_number`` / ``tft_set_core_name``, and finally ``"Unknown"`` when
    ``game_version`` is empty or lacks a numeric patch (e.g., ``"TFT Unreal Version ?.?.?.?"``).
    """
    if game_version and game_version.strip():
        text = game_version.strip()
        for pattern in (_PATCH_RELEASES_RE, _PATCH_VERSION_RE, _PATCH_FALLBACK_RE):
            match = pattern.search(text)
            if match:
                return match.group(1)

    if fallback_patch and fallback_patch.strip():
        cleaned = sanitize_select_option(fallback_patch)
        if cleaned:
            return cleaned

    set_num: int | None = None
    if tft_set_number is not None and str(tft_set_number).strip().isdigit():
        parsed_num = int(str(tft_set_number).strip())
        if parsed_num > 0:
            set_num = parsed_num
    elif tft_set_core_name:
        core_match = _SET_CORE_NAME_RE.search(tft_set_core_name)
        if core_match:
            set_num = int(core_match.group(1))

    if set_num is not None:
        return f"Set {set_num}"

    return "Unknown"


def sanitize_select_option(value: str) -> str:
    """Sanitize a Notion select or multi-select option name (no commas, <= 100 chars)."""
    cleaned = value.replace(",", "").strip()
    return cleaned[:_NOTION_SELECT_NAME_LIMIT].strip()


def build_rich_text(text: str) -> list[dict[str, Any]]:
    """Build Notion rich_text objects, chunking strings over Notion's 2000-char limit."""
    if not text:
        return []
    return [
        {"type": "text", "text": {"content": text[i : i + _NOTION_RICH_TEXT_LIMIT]}}
        for i in range(0, len(text), _NOTION_RICH_TEXT_LIMIT)
    ]


def extract_participant(match: dict[str, Any], puuid: str) -> dict[str, Any]:
    """Return the `ParticipantDto` matching ``puuid`` from a Riot MatchDto payload."""
    info = match.get("info") or {}
    participants = info.get("participants") or []
    for participant in participants:
        if isinstance(participant, dict) and participant.get("puuid") == puuid:
            return participant
    match_id = (match.get("metadata") or {}).get("match_id", "<unknown>")
    raise ValueError(f"PUUID {puuid!r} not found in participants of match {match_id}")


def format_duration(seconds: float | int | None) -> str:
    """Format survival duration in seconds as `MM:SS`."""
    if seconds is None:
        return "N/A"
    total_seconds = max(0, int(round(float(seconds))))
    minutes, rem = divmod(total_seconds, 60)
    return f"{minutes}:{rem:02d}"


def format_last_round(last_round: int | None) -> str:
    """Convert Riot's 1-based `last_round` index into `Stage-Round` (Stage 1: 1-3, others: X-7)."""
    if last_round is None:
        return "N/A"
    round_index = int(last_round)
    if round_index <= 0:
        return "N/A"
    if round_index <= 3:
        return f"1-{round_index}"
    offset = round_index - 4
    stage = 2 + (offset // 7)
    round_in_stage = 1 + (offset % 7)
    return f"{stage}-{round_in_stage}"


def format_unit_line(unit: dict[str, Any], mapper: CDragonMapper) -> str:
    """Format a single `UnitDto` into a readable line with star level and items."""
    champ_name = mapper.translate_champion(str(unit.get("character_id", "")))
    tier = int(unit.get("tier") or 1)
    raw_items = unit.get("itemNames") or []
    item_names = [mapper.translate_item(str(item_id)) for item_id in raw_items if item_id]
    if item_names:
        return f"{champ_name} {tier}★ [{', '.join(item_names)}]"
    return f"{champ_name} {tier}★"


def format_match_title(match_id: str, placement: int, active_traits: list[str]) -> str:
    """Build a concise match page title using placement and top active traits."""
    if active_traits:
        return f"#{placement} — {' / '.join(active_traits[:2])}"
    return f"#{placement} — Match {match_id}"


def _sorted_active_traits(
    participant: dict[str, Any],
    mapper: CDragonMapper,
) -> list[tuple[str, int]]:
    raw_traits = participant.get("traits") or []
    active = [
        trait
        for trait in raw_traits
        if isinstance(trait, dict) and int(trait.get("tier_current") or 0) > 0
    ]
    active.sort(
        key=lambda t: (
            -int(t.get("style") or 0),
            -int(t.get("tier_current") or 0),
            -int(t.get("num_units") or 0),
            str(t.get("name") or ""),
        )
    )

    seen: set[str] = set()
    result: list[tuple[str, int]] = []
    for trait in active:
        name = mapper.translate_trait(str(trait.get("name") or ""))
        if not name or name in seen:
            continue
        seen.add(name)
        result.append((name, int(trait.get("num_units") or 0)))
    return result


def _sorted_units(participant: dict[str, Any]) -> list[dict[str, Any]]:
    raw_units = [u for u in (participant.get("units") or []) if isinstance(u, dict)]
    raw_units.sort(
        key=lambda u: (
            -int(u.get("tier") or 0),
            -int(u.get("rarity") or 0),
            -len(u.get("itemNames") or []),
            str(u.get("character_id") or ""),
        )
    )
    return raw_units


def _format_iso_datetime(game_datetime_ms: int | float | None) -> str | None:
    if game_datetime_ms is None:
        return None
    dt = datetime.fromtimestamp(float(game_datetime_ms) / 1000.0, tz=timezone.utc)
    return dt.isoformat()


def format_match_properties(
    match: dict[str, Any],
    puuid: str,
    mapper: CDragonMapper,
    *,
    title_property: str = "Title",
    property_types: Mapping[str, str] | None = None,
    fallback_patch: str | None = None,
) -> dict[str, Any]:
    """Convert a Riot MatchDto payload into Notion page properties."""
    metadata = match.get("metadata") or {}
    info = match.get("info") or {}
    match_id = str(metadata.get("match_id") or "")
    participant = extract_participant(match, puuid)

    placement = int(participant.get("placement") or 0)
    level = int(participant.get("level") or 0)
    last_round = int(participant.get("last_round") or 0)
    last_round_text = format_last_round(last_round)
    patch = parse_patch(
        info.get("game_version"),
        tft_set_number=info.get("tft_set_number"),
        tft_set_core_name=info.get("tft_set_core_name"),
        fallback_patch=fallback_patch,
    )
    iso_date = _format_iso_datetime(info.get("game_datetime"))

    active_traits_with_counts = _sorted_active_traits(participant, mapper)
    active_trait_names = [name for name, _ in active_traits_with_counts]

    raw_augments = participant.get("augments") or []
    augment_names = [mapper.translate_augment(str(aug)) for aug in raw_augments if aug]

    sorted_units = _sorted_units(participant)
    board_lines = [format_unit_line(unit, mapper) for unit in sorted_units]
    board_text = "\n".join(board_lines)

    title = format_match_title(match_id, placement, active_trait_names)

    def _prop_type(name: str, default: str) -> str:
        if property_types is None:
            return default
        return property_types.get(name, default)

    properties: dict[str, Any] = {
        title_property: {"title": build_rich_text(title)},
        "Match ID": {"rich_text": build_rich_text(match_id)},
        "Placement": {"number": placement},
        "Level": {"number": level},
    }

    if iso_date is not None:
        properties["Date"] = {"date": {"start": iso_date}}

    if _prop_type("Patch", "select") == "rich_text":
        properties["Patch"] = {"rich_text": build_rich_text(patch)}
    else:
        properties["Patch"] = {"select": {"name": sanitize_select_option(patch) or "Unknown"}}

    last_round_type = _prop_type("Last Round", "rich_text")
    if last_round_type == "number":
        logger.warning(
            "Notion 'Last Round' property is type 'number'; writing raw round %d instead of %r. "
            "Change the Notion column to Text or Select to display Stage-Round.",
            last_round,
            last_round_text,
        )
        properties["Last Round"] = {"number": last_round}
    elif last_round_type == "select":
        properties["Last Round"] = {
            "select": {"name": sanitize_select_option(last_round_text) or "N/A"}
        }
    else:
        properties["Last Round"] = {"rich_text": build_rich_text(last_round_text)}

    if _prop_type("Traits", "multi_select") == "rich_text":
        properties["Traits"] = {"rich_text": build_rich_text(", ".join(active_trait_names))}
    else:
        properties["Traits"] = {
            "multi_select": [
                {"name": opt}
                for t in active_trait_names
                if (opt := sanitize_select_option(t))
            ]
        }

    if _prop_type("Augments", "rich_text") == "multi_select":
        properties["Augments"] = {
            "multi_select": [
                {"name": opt}
                for a in augment_names
                if (opt := sanitize_select_option(a))
            ]
        }
    else:
        properties["Augments"] = {"rich_text": build_rich_text(", ".join(augment_names))}

    properties["Board"] = {"rich_text": build_rich_text(board_text)}

    if property_types is not None:
        filtered: dict[str, Any] = {}
        for key, value in properties.items():
            if key in property_types:
                filtered[key] = value
            else:
                logger.warning(
                    "Skipping property %r because it is missing from the Notion database schema",
                    key,
                )
        return filtered

    return properties


def _heading_block(level: int, text: str) -> dict[str, Any]:
    key = f"heading_{level}"
    return {
        "object": "block",
        "type": key,
        key: {"rich_text": build_rich_text(text)},
    }


def _bullet_block(text: str) -> dict[str, Any]:
    return {
        "object": "block",
        "type": "bulleted_list_item",
        "bulleted_list_item": {"rich_text": build_rich_text(text)},
    }


def _paragraph_block(text: str = "") -> dict[str, Any]:
    return {
        "object": "block",
        "type": "paragraph",
        "paragraph": {"rich_text": build_rich_text(text)},
    }


def format_match_blocks(
    match: dict[str, Any],
    puuid: str,
    mapper: CDragonMapper,
) -> list[dict[str, Any]]:
    """Build Notion page body blocks with match summary, final board, and review prompts."""
    participant = extract_participant(match, puuid)

    placement = int(participant.get("placement") or 0)
    level = int(participant.get("level") or 0)
    last_round_display = format_last_round(participant.get("last_round"))
    duration = format_duration(participant.get("time_eliminated"))
    gold_left = participant.get("gold_left")
    players_eliminated = participant.get("players_eliminated")
    total_damage = participant.get("total_damage_to_players")

    active_traits = _sorted_active_traits(participant, mapper)
    raw_augments = participant.get("augments") or []
    augment_names = [mapper.translate_augment(str(aug)) for aug in raw_augments if aug]
    sorted_units = _sorted_units(participant)

    blocks: list[dict[str, Any]] = [
        _heading_block(2, "Match Summary"),
        _bullet_block(
            f"Placement: #{placement} | Level: {level} | Last Round: {last_round_display} | Duration: {duration}"
        ),
        _bullet_block(
            f"Gold Left: {gold_left if gold_left is not None else 'N/A'} | "
            f"Players Eliminated: {players_eliminated if players_eliminated is not None else 'N/A'} | "
            f"Damage to Players: {total_damage if total_damage is not None else 'N/A'}"
        ),
    ]

    if active_traits:
        traits_str = ", ".join(f"{count} {name}" for name, count in active_traits)
        blocks.append(_bullet_block(f"Active Traits: {traits_str}"))

    if augment_names:
        blocks.append(_bullet_block(f"Augments: {', '.join(augment_names)}"))

    blocks.append(_heading_block(2, "Final Board"))
    if sorted_units:
        for unit in sorted_units:
            blocks.append(_bullet_block(format_unit_line(unit, mapper)))
    else:
        blocks.append(_paragraph_block("No units recorded."))

    blocks.extend(
        [
            _heading_block(2, "Post-Game Review"),
            _heading_block(3, "Game Plan"),
            _paragraph_block(""),
            _heading_block(3, "Augment / Pivot Decisions"),
            _paragraph_block(""),
            _heading_block(3, "Mistakes & Takeaways"),
            _paragraph_block(""),
        ]
    )

    return blocks
