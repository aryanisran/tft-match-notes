"""Unit tests for `src.config`."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.config import DEFAULT_CDRAGON_CACHE_PATH, load_config


def _valid_env() -> dict[str, str]:
    return {
        "RIOT_API_KEY": "RGAPI-test-key",
        "RIOT_GAME_NAME": "TestPlayer",
        "RIOT_TAG_LINE": "NA1",
        "RIOT_REGION": "AMERICAS",
        "RIOT_PLATFORM": "NA1",
        "NOTION_TOKEN": "ntn_test_token",
        "NOTION_DATABASE_ID": "db-1234",
    }


def test_load_config_valid_normalizes_fields() -> None:
    cfg = load_config(environ=_valid_env())

    assert cfg.riot_api_key == "RGAPI-test-key"
    assert cfg.riot_game_name == "TestPlayer"
    assert cfg.riot_tag_line == "NA1"
    assert cfg.riot_region == "americas"
    assert cfg.riot_platform == "na1"
    assert cfg.notion_token == "ntn_test_token"
    assert cfg.notion_database_id == "db-1234"
    assert cfg.cdragon_cache_path == DEFAULT_CDRAGON_CACHE_PATH
    assert cfg.tft_patch is None


def test_load_config_optional_platform_and_custom_cache_path() -> None:
    env = _valid_env()
    env["RIOT_PLATFORM"] = "   "
    env["CDRAGON_CACHE_PATH"] = "custom/cache.json"
    env["TFT_PATCH"] = " 19.1 "

    cfg = load_config(environ=env)

    assert cfg.riot_platform is None
    assert cfg.cdragon_cache_path == Path("custom/cache.json")
    assert cfg.tft_patch == "19.1"


def test_load_config_missing_required_vars_lists_all_missing() -> None:
    env = {"RIOT_REGION": "sea"}

    with pytest.raises(ValueError) as exc_info:
        load_config(environ=env)

    msg = str(exc_info.value)
    for key in (
        "RIOT_API_KEY",
        "RIOT_GAME_NAME",
        "RIOT_TAG_LINE",
        "NOTION_TOKEN",
        "NOTION_DATABASE_ID",
    ):
        assert key in msg


def test_load_config_invalid_region_raises() -> None:
    env = _valid_env()
    env["RIOT_REGION"] = "mars"

    with pytest.raises(ValueError, match="RIOT_REGION"):
        load_config(environ=env)


def test_load_config_reads_dotenv_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "RIOT_API_KEY=key-from-file",
                "RIOT_GAME_NAME=FileUser",
                "RIOT_TAG_LINE=SG2",
                "RIOT_REGION=SEA",
                "NOTION_TOKEN=tok-from-file",
                "NOTION_DATABASE_ID=db-from-file",
            ]
        ),
        encoding="utf-8",
    )

    cfg = load_config(env_path=env_file, environ={})
    assert cfg.riot_game_name == "FileUser"
    assert cfg.riot_region == "sea"
    assert cfg.riot_platform is None
