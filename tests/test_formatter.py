"""Unit tests for `src.formatter`."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.cdragon import CDragonMapper
from src.formatter import (
    build_rich_text,
    extract_participant,
    format_last_round,
    format_match_blocks,
    format_match_properties,
    parse_patch,
    sanitize_select_option,
)


def _make_mapper(tmp_path: Path) -> CDragonMapper:
    mapper = CDragonMapper(cache_path=tmp_path / "unused.json")
    mapper._apply_mappings(
        {
            "champions": {
                "TFT13_Jinx": "Jinx",
                "TFT13_Illaoi": "Illaoi",
            },
            "traits": {
                "TFT13_Sniper": "Sniper",
                "TFT13_Sentinel": "Sentinel",
                "TFT13_Inactive": "Inactive",
            },
            "items": {
                "TFT_Item_GuinsoosRageblade": "Guinsoo's Rageblade",
                "TFT_Item_WarmogsArmor": "Warmog's Armor",
            },
            "augments": {
                "TFT13_Augment_SniperCrest": "Sniper Crest",
                "TFT13_Augment_Econ": "Rich Get Richer",
            },
        }
    )
    return mapper


def _sample_match() -> dict:
    return {
        "metadata": {"match_id": "SG2_123456"},
        "info": {
            "game_datetime": 1733270400000,  # 2024-12-04T00:00:00+00:00
            "game_version": "Linux Version 14.23.636.9826 (Nov 18 2024/15:08:52) [PUBLIC] <Releases/14.23>",
            "participants": [
                {
                    "puuid": "other-puuid",
                    "placement": 8,
                },
                {
                    "puuid": "my-puuid",
                    "placement": 2,
                    "level": 9,
                    "last_round": 35,
                    "time_eliminated": 1985.4,
                    "gold_left": 14,
                    "players_eliminated": 3,
                    "total_damage_to_players": 142,
                    "augments": [
                        "TFT13_Augment_SniperCrest",
                        "TFT13_Augment_Econ",
                    ],
                    "traits": [
                        {"name": "TFT13_Inactive", "num_units": 1, "style": 0, "tier_current": 0},
                        {"name": "TFT13_Sentinel", "num_units": 2, "style": 1, "tier_current": 1},
                        {"name": "TFT13_Sniper", "num_units": 4, "style": 3, "tier_current": 2},
                    ],
                    "units": [
                        {
                            "character_id": "TFT13_Illaoi",
                            "tier": 2,
                            "rarity": 3,
                            "itemNames": ["TFT_Item_WarmogsArmor"],
                        },
                        {
                            "character_id": "TFT13_Jinx",
                            "tier": 2,
                            "rarity": 4,
                            "itemNames": ["TFT_Item_GuinsoosRageblade"],
                        },
                    ],
                },
            ],
        },
    }


def test_parse_patch_and_helpers() -> None:
    assert parse_patch("Version 14.23.1 <Releases/14.23>") == "14.23"
    assert parse_patch("Version 15.2.1") == "15.2"
    assert parse_patch("") == "Unknown"
    assert sanitize_select_option("  A, B, C  ") == "A B C"
    assert len(build_rich_text("x" * 4500)) == 3
    assert build_rich_text("") == []


def test_parse_patch_unreal_placeholder_and_fallbacks() -> None:
    assert parse_patch("TFT Unreal Version ?.?.?.?", tft_set_number=19) == "Set 19"
    assert parse_patch("TFT Unreal Version ?.?.?.?", tft_set_core_name="TFTSet19") == "Set 19"
    assert (
        parse_patch(
            "TFT Unreal Version ?.?.?.?",
            tft_set_number=19,
            fallback_patch="19.1",
        )
        == "19.1"
    )
    assert (
        parse_patch(
            "TFT Unreal Version 19.2.0",
            tft_set_number=19,
            fallback_patch="19.1",
        )
        == "19.2"
    )
    assert parse_patch("TFT Unreal Version ?.?.?.?") == "Unknown"


def test_format_last_round() -> None:
    assert format_last_round(None) == "N/A"
    assert format_last_round(0) == "N/A"
    assert format_last_round(-1) == "N/A"
    assert format_last_round(1) == "1-1"
    assert format_last_round(3) == "1-3"
    assert format_last_round(4) == "2-1"
    assert format_last_round(10) == "2-7"
    assert format_last_round(11) == "3-1"
    assert format_last_round(17) == "3-7"
    assert format_last_round(18) == "4-1"
    assert format_last_round(31) == "5-7"
    assert format_last_round(32) == "6-1"
    assert format_last_round(35) == "6-4"
    assert format_last_round(38) == "6-7"
    assert format_last_round(39) == "7-1"


def test_extract_participant_raises_when_missing() -> None:
    with pytest.raises(ValueError, match="missing-puuid"):
        extract_participant(_sample_match(), "missing-puuid")


def test_format_match_properties_maps_schema_and_filters_unknown(tmp_path: Path) -> None:
    mapper = _make_mapper(tmp_path)
    schema_types = {
        "Game": "title",
        "Match ID": "rich_text",
        "Date": "date",
        "Placement": "number",
        "Patch": "select",
        "Level": "number",
        "Last Round": "rich_text",
        "Traits": "multi_select",
        "Augments": "rich_text",
        "Board": "rich_text",
        "Notes": "rich_text",
        "Tags": "multi_select",
    }

    props = format_match_properties(
        _sample_match(),
        "my-puuid",
        mapper,
        title_property="Game",
        property_types=schema_types,
    )

    assert props["Game"]["title"][0]["text"]["content"] == "#2 — Sniper / Sentinel"
    assert props["Match ID"]["rich_text"][0]["text"]["content"] == "SG2_123456"
    assert props["Date"]["date"]["start"] == "2024-12-04T00:00:00+00:00"
    assert props["Placement"]["number"] == 2
    assert props["Patch"]["select"]["name"] == "14.23"
    assert props["Level"]["number"] == 9
    assert props["Last Round"]["rich_text"][0]["text"]["content"] == "6-4"
    assert [t["name"] for t in props["Traits"]["multi_select"]] == ["Sniper", "Sentinel"]
    assert props["Augments"]["rich_text"][0]["text"]["content"] == "Sniper Crest, Rich Get Richer"
    assert props["Board"]["rich_text"][0]["text"]["content"] == (
        "Jinx 2★ [Guinsoo's Rageblade]\nIllaoi 2★ [Warmog's Armor]"
    )
    assert "Notes" not in props
    assert "Tags" not in props


def test_format_match_properties_last_round_property_types(tmp_path: Path) -> None:
    mapper = _make_mapper(tmp_path)
    match = _sample_match()

    default_props = format_match_properties(match, "my-puuid", mapper)
    assert default_props["Last Round"]["rich_text"][0]["text"]["content"] == "6-4"

    select_props = format_match_properties(
        match,
        "my-puuid",
        mapper,
        property_types={"Last Round": "select"},
    )
    assert select_props["Last Round"]["select"]["name"] == "6-4"

    number_props = format_match_properties(
        match,
        "my-puuid",
        mapper,
        property_types={"Last Round": "number"},
    )
    assert number_props["Last Round"]["number"] == 35


def test_format_match_blocks_includes_summary_board_and_review_prompts(tmp_path: Path) -> None:
    mapper = _make_mapper(tmp_path)
    blocks = format_match_blocks(_sample_match(), "my-puuid", mapper)

    texts = []
    for block in blocks:
        btype = block["type"]
        texts.append("".join(rt["text"]["content"] for rt in block[btype]["rich_text"]))

    assert "Match Summary" in texts
    assert "Final Board" in texts
    assert "Post-Game Review" in texts
    assert "Game Plan" in texts
    assert "Augment / Pivot Decisions" in texts
    assert "Mistakes & Takeaways" in texts
    assert any("Last Round: 6-4" in t for t in texts)
    assert any("Active Traits: 4 Sniper, 2 Sentinel" in t for t in texts)
    assert any("Jinx 2★ [Guinsoo's Rageblade]" in t for t in texts)


def test_format_match_strips_set19_postfix_from_traits_and_units(tmp_path: Path) -> None:
    mapper = _make_mapper(tmp_path)
    match = {
        "metadata": {"match_id": "SG2_191919"},
        "info": {
            "game_datetime": 1733270400000,
            "game_version": "Version 15.19",
            "participants": [
                {
                    "puuid": "my-puuid",
                    "placement": 1,
                    "level": 9,
                    "last_round": 37,
                    "time_eliminated": 2220.0,
                    "gold_left": 1,
                    "players_eliminated": 2,
                    "total_damage_to_players": 100,
                    "augments": [],
                    "traits": [
                        {"name": "DA_Renegade19", "num_units": 4, "style": 3, "tier_current": 2},
                        {"name": "DA_Juggernaut19", "num_units": 4, "style": 3, "tier_current": 2},
                        {
                            "name": "DA_DrMundo19_UniqueTrait",
                            "num_units": 1,
                            "style": 3,
                            "tier_current": 1,
                        },
                    ],
                    "units": [
                        {
                            "character_id": "DA_Pyke19",
                            "tier": 2,
                            "rarity": 2,
                            "itemNames": ["TFT_Item_WarmogsArmor"],
                        }
                    ],
                }
            ],
        },
    }

    props = format_match_properties(match, "my-puuid", mapper, title_property="Game")
    blocks = format_match_blocks(match, "my-puuid", mapper)
    texts = [
        "".join(rt["text"]["content"] for rt in block[block["type"]]["rich_text"])
        for block in blocks
    ]

    assert props["Game"]["title"][0]["text"]["content"] == "#1 — Juggernaut / Renegade"
    assert [t["name"] for t in props["Traits"]["multi_select"]] == [
        "Juggernaut",
        "Renegade",
        "Dr Mundo Unique Trait",
    ]
    assert props["Board"]["rich_text"][0]["text"]["content"] == "Pyke 2★ [Warmog's Armor]"
    assert any(
        "Active Traits: 4 Juggernaut, 4 Renegade, 1 Dr Mundo Unique Trait" in t for t in texts
    )
    assert any("Pyke 2★ [Warmog's Armor]" in t for t in texts)


def test_format_match_properties_patch_fallback_for_unreal_placeholder(tmp_path: Path) -> None:
    mapper = _make_mapper(tmp_path)
    match = _sample_match()
    match["info"]["game_version"] = "TFT Unreal Version ?.?.?.?"
    match["info"]["tft_set_number"] = 19
    match["info"]["tft_set_core_name"] = "TFTSet19"

    default_props = format_match_properties(match, "my-puuid", mapper)
    assert default_props["Patch"]["select"]["name"] == "Set 19"

    overridden_props = format_match_properties(
        match,
        "my-puuid",
        mapper,
        fallback_patch="19.1",
    )
    assert overridden_props["Patch"]["select"]["name"] == "19.1"
