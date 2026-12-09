"""Unit tests for `src.main`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.cdragon import CDragonMapper
from src.config import Config
from src.main import sync_matches


class _FakeRiotClient:
    def __init__(self, match_ids: list[str], matches: dict[str, dict[str, Any]]) -> None:
        self.match_ids = match_ids
        self.matches = matches
        self.fetched_matches: list[str] = []

    def get_puuid(self, game_name: str, tag_line: str) -> str:
        return "my-puuid"

    def get_match_ids(self, puuid: str, *, count: int = 20, start: int = 0) -> list[str]:
        return self.match_ids[:count]

    def get_match(self, match_id: str) -> dict[str, Any]:
        self.fetched_matches.append(match_id)
        if match_id not in self.matches:
            raise RuntimeError(f"Error fetching {match_id}")
        return self.matches[match_id]


class _FakeNotionSync:
    def __init__(self, existing: set[str]) -> None:
        self.existing = existing
        self.title_property = "Title"
        self.property_types = {
            "Title": "title",
            "Match ID": "rich_text",
            "Date": "date",
            "Placement": "number",
            "Patch": "select",
            "Level": "number",
            "Last Round": "rich_text",
            "Traits": "multi_select",
            "Augments": "rich_text",
            "Board": "rich_text",
        }
        self.created_pages: list[str] = []
        self.created_properties: list[dict[str, Any]] = []
        self.existing_calls: list[list[str] | None] = []

    def get_existing_match_ids(self, match_ids: list[str] | None = None) -> set[str]:
        self.existing_calls.append(match_ids)
        return set(self.existing)

    def create_match_page(self, properties: dict[str, Any], children: list[dict[str, Any]]) -> dict[str, Any]:
        match_id = properties["Match ID"]["rich_text"][0]["text"]["content"]
        self.created_pages.append(match_id)
        self.created_properties.append(properties)
        return {"id": f"page-{match_id}", "url": f"https://notion.so/{match_id}"}


def _make_config(tmp_path: Path) -> Config:
    return Config(
        riot_api_key="RGAPI-test",
        riot_game_name="Player",
        riot_tag_line="SG2",
        riot_region="sea",
        riot_platform="sg2",
        notion_token="ntn_test",
        notion_database_id="db-1",
        cdragon_cache_path=tmp_path / "cache.json",
    )


def _make_match(match_id: str, placement: int) -> dict[str, Any]:
    return {
        "metadata": {"match_id": match_id},
        "info": {
            "game_datetime": 1733270400000,
            "game_version": "Version 14.23",
            "participants": [
                {
                    "puuid": "my-puuid",
                    "placement": placement,
                    "level": 8,
                    "last_round": 32,
                    "augments": ["TFT13_Augment_1"],
                    "traits": [{"name": "TFT13_Sniper", "num_units": 2, "style": 1, "tier_current": 1}],
                    "units": [{"character_id": "TFT13_Jinx", "tier": 2, "rarity": 4, "itemNames": []}],
                }
            ],
        },
    }


def _make_mapper(tmp_path: Path) -> CDragonMapper:
    mapper = CDragonMapper(cache_path=tmp_path / "cache.json")
    mapper._apply_mappings(
        {
            "champions": {"TFT13_Jinx": "Jinx"},
            "traits": {"TFT13_Sniper": "Sniper"},
            "items": {},
            "augments": {"TFT13_Augment_1": "Test Augment"},
        }
    )
    mapper._write_cache(
        {
            "champions": mapper.champions,
            "traits": mapper.traits,
            "items": mapper.items,
            "augments": mapper.augments,
        }
    )
    return mapper


def test_sync_matches_skips_existing_and_pushes_oldest_first(tmp_path: Path) -> None:
    riot = _FakeRiotClient(
        match_ids=["SG2_3", "SG2_2", "SG2_1"],
        matches={
            "SG2_3": _make_match("SG2_3", 1),
            "SG2_2": _make_match("SG2_2", 4),
            "SG2_1": _make_match("SG2_1", 2),
        },
    )
    notion = _FakeNotionSync(existing={"SG2_2"})
    mapper = _make_mapper(tmp_path)

    summary = sync_matches(
        _make_config(tmp_path),
        count=3,
        riot_client=riot,  # type: ignore[arg-type]
        cdragon=mapper,
        notion=notion,  # type: ignore[arg-type]
    )

    assert summary.fetched == 3
    assert summary.skipped == 1
    assert summary.created == 2
    assert summary.failed == 0
    assert riot.fetched_matches == ["SG2_1", "SG2_3"]
    assert notion.created_pages == ["SG2_1", "SG2_3"]


def test_sync_matches_dry_run_does_not_create_pages(tmp_path: Path, capsys) -> None:
    riot = _FakeRiotClient(
        match_ids=["SG2_2", "SG2_1"],
        matches={"SG2_2": _make_match("SG2_2", 3), "SG2_1": _make_match("SG2_1", 1)},
    )
    notion = _FakeNotionSync(existing=set())
    mapper = _make_mapper(tmp_path)

    summary = sync_matches(
        _make_config(tmp_path),
        count=2,
        dry_run=True,
        riot_client=riot,  # type: ignore[arg-type]
        cdragon=mapper,
        notion=notion,  # type: ignore[arg-type]
    )

    captured = capsys.readouterr().out
    assert summary.created == 2
    assert summary.dry_run is True
    assert notion.created_pages == []
    assert "[DRY RUN] Would create: #1 — Sniper (SG2_1)" in captured


def test_sync_matches_continues_on_per_match_failure(tmp_path: Path) -> None:
    riot = _FakeRiotClient(
        match_ids=["SG2_2", "SG2_bad"],
        matches={"SG2_2": _make_match("SG2_2", 2)},
    )
    notion = _FakeNotionSync(existing=set())
    mapper = _make_mapper(tmp_path)

    summary = sync_matches(
        _make_config(tmp_path),
        count=2,
        riot_client=riot,  # type: ignore[arg-type]
        cdragon=mapper,
        notion=notion,  # type: ignore[arg-type]
    )

    assert summary.fetched == 2
    assert summary.created == 1
    assert summary.failed == 1
    assert notion.created_pages == ["SG2_2"]


def test_sync_matches_empty_match_ids_returns_early(tmp_path: Path) -> None:
    riot = _FakeRiotClient(match_ids=[], matches={})
    notion = _FakeNotionSync(existing=set())
    mapper = _make_mapper(tmp_path)

    summary = sync_matches(
        _make_config(tmp_path),
        count=20,
        riot_client=riot,  # type: ignore[arg-type]
        cdragon=mapper,
        notion=notion,  # type: ignore[arg-type]
    )

    assert summary.fetched == 0
    assert summary.skipped == 0
    assert summary.created == 0
    assert summary.failed == 0
    assert summary.dry_run is False
    assert notion.existing_calls == []
    assert riot.fetched_matches == []


def test_sync_matches_patch_fallback_precedence(tmp_path: Path) -> None:
    mapper = _make_mapper(tmp_path)

    unreal_match = _make_match("SG2_unreal", 1)
    unreal_match["info"]["game_version"] = "TFT Unreal Version ?.?.?.?"
    unreal_match["info"]["tft_set_number"] = 19

    legacy_match = _make_match("SG2_legacy", 2)
    legacy_match["info"]["game_version"] = "Version 16.8"

    # 1. No TFT_PATCH and no patch_override -> "Set 19"
    notion_default = _FakeNotionSync(existing=set())
    sync_matches(
        _make_config(tmp_path),
        count=1,
        riot_client=_FakeRiotClient(["SG2_unreal"], {"SG2_unreal": unreal_match}),  # type: ignore[arg-type]
        cdragon=mapper,
        notion=notion_default,  # type: ignore[arg-type]
    )
    assert notion_default.created_properties[0]["Patch"]["select"]["name"] == "Set 19"

    # 2. config.tft_patch set -> "19.1"
    cfg_with_patch = Config(
        riot_api_key="RGAPI-test",
        riot_game_name="Player",
        riot_tag_line="SG2",
        riot_region="sea",
        riot_platform="sg2",
        notion_token="ntn_test",
        notion_database_id="db-1",
        cdragon_cache_path=tmp_path / "cache.json",
        tft_patch="19.1",
    )
    notion_env = _FakeNotionSync(existing=set())
    sync_matches(
        cfg_with_patch,
        count=1,
        riot_client=_FakeRiotClient(["SG2_unreal"], {"SG2_unreal": unreal_match}),  # type: ignore[arg-type]
        cdragon=mapper,
        notion=notion_env,  # type: ignore[arg-type]
    )
    assert notion_env.created_properties[0]["Patch"]["select"]["name"] == "19.1"

    # 3. patch_override overrides config.tft_patch -> "19.1b"
    notion_cli = _FakeNotionSync(existing=set())
    sync_matches(
        cfg_with_patch,
        count=1,
        patch_override="19.1b",
        riot_client=_FakeRiotClient(["SG2_unreal"], {"SG2_unreal": unreal_match}),  # type: ignore[arg-type]
        cdragon=mapper,
        notion=notion_cli,  # type: ignore[arg-type]
    )
    assert notion_cli.created_properties[0]["Patch"]["select"]["name"] == "19.1b"

    # 4. Real numeric game_version takes precedence over patch_override -> "16.8"
    notion_legacy = _FakeNotionSync(existing=set())
    sync_matches(
        cfg_with_patch,
        count=1,
        patch_override="19.1",
        riot_client=_FakeRiotClient(["SG2_legacy"], {"SG2_legacy": legacy_match}),  # type: ignore[arg-type]
        cdragon=mapper,
        notion=notion_legacy,  # type: ignore[arg-type]
    )
    assert notion_legacy.created_properties[0]["Patch"]["select"]["name"] == "16.8"
