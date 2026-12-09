"""Load and validate environment configuration from `.env`."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from dotenv import dotenv_values, load_dotenv

VALID_REGIONS = frozenset({"americas", "europe", "asia", "sea"})
DEFAULT_CDRAGON_CACHE_PATH = Path("data/cdragon_cache.json")

_REQUIRED_KEYS = (
    "RIOT_API_KEY",
    "RIOT_GAME_NAME",
    "RIOT_TAG_LINE",
    "RIOT_REGION",
    "NOTION_TOKEN",
    "NOTION_DATABASE_ID",
)


@dataclass(frozen=True)
class Config:
    """Validated runtime configuration for TFT Match Notes."""

    riot_api_key: str
    riot_game_name: str
    riot_tag_line: str
    riot_region: str
    riot_platform: str | None
    notion_token: str
    notion_database_id: str
    cdragon_cache_path: Path = DEFAULT_CDRAGON_CACHE_PATH
    tft_patch: str | None = None


def load_config(
    env_path: Path | str | None = None,
    *,
    environ: Mapping[str, str] | None = None,
) -> Config:
    """Load and validate configuration from environment variables and optional `.env` file.

    Args:
        env_path: Optional path to a `.env` file. When omitted and ``environ`` is not
            supplied, searches for a `.env` file via ``python-dotenv``.
        environ: Optional environment mapping (primarily for isolated testing).

    Raises:
        ValueError: If any required variables are missing/empty or ``RIOT_REGION`` is invalid.
    """
    if environ is not None:
        env: dict[str, str] = {}
        if env_path is not None:
            for key, value in dotenv_values(env_path).items():
                if value is not None:
                    env[key] = value
        env.update(environ)
    else:
        load_dotenv(dotenv_path=env_path, override=False)
        env = dict(os.environ)

    values: dict[str, str] = {}
    missing: list[str] = []
    for key in _REQUIRED_KEYS:
        raw = env.get(key, "").strip()
        if not raw:
            missing.append(key)
        else:
            values[key] = raw

    if missing:
        raise ValueError(
            f"Missing required environment variable(s): {', '.join(missing)}"
        )

    region = values["RIOT_REGION"].lower()
    if region not in VALID_REGIONS:
        valid_list = ", ".join(sorted(VALID_REGIONS))
        raise ValueError(
            f"Invalid RIOT_REGION {values['RIOT_REGION']!r}; expected one of: {valid_list}"
        )

    platform_raw = env.get("RIOT_PLATFORM", "").strip().lower()
    platform = platform_raw or None

    cache_raw = env.get("CDRAGON_CACHE_PATH", "").strip()
    cache_path = Path(cache_raw) if cache_raw else DEFAULT_CDRAGON_CACHE_PATH

    tft_patch_raw = env.get("TFT_PATCH", "").strip()
    tft_patch = tft_patch_raw or None

    return Config(
        riot_api_key=values["RIOT_API_KEY"],
        riot_game_name=values["RIOT_GAME_NAME"],
        riot_tag_line=values["RIOT_TAG_LINE"],
        riot_region=region,
        riot_platform=platform,
        notion_token=values["NOTION_TOKEN"],
        notion_database_id=values["NOTION_DATABASE_ID"],
        cdragon_cache_path=cache_path,
        tft_patch=tft_patch,
    )
