"""CLI entrypoint orchestrating the sync pipeline: fetch -> map -> deduplicate -> push."""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass
from typing import Sequence

from src.cdragon import CDragonMapper
from src.config import Config, load_config
from src.formatter import (
    extract_participant,
    format_match_blocks,
    format_match_properties,
    format_unit_line,
)
from src.notion_sync import NotionSync
from src.riot_client import RiotAPIError, RiotClient

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SyncSummary:
    """Counts summarizing a single sync invocation."""

    fetched: int
    skipped: int
    created: int
    failed: int
    dry_run: bool


def build_arg_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser for `tft-match-notes`."""
    parser = argparse.ArgumentParser(
        prog="tft-match-notes",
        description="Sync recent Teamfight Tactics matches from Riot API to Notion.",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=20,
        help="Number of recent matches to fetch (1-100, default: 20)",
    )
    parser.add_argument(
        "--start",
        type=int,
        default=0,
        help="Match history pagination offset (default: 0)",
    )
    parser.add_argument(
        "--refresh-cdragon",
        action="store_true",
        help="Force refresh CommunityDragon cache",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch and format matches without creating Notion pages",
    )
    parser.add_argument(
        "--patch",
        type=str,
        default=None,
        help="Fallback patch label when Riot game_version has no numeric patch (e.g., 19.1; overrides TFT_PATCH)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable debug logging",
    )
    return parser


def _extract_title_from_properties(
    properties: dict[str, dict[str, object]],
    title_property: str,
) -> str:
    title_obj = properties.get(title_property) or {}
    rich_text = title_obj.get("title")
    if isinstance(rich_text, list):
        return "".join(
            str((item.get("text") or {}).get("content") or "")
            for item in rich_text
            if isinstance(item, dict)
        )
    return ""


def _print_dry_run_preview(
    title: str,
    match_id: str,
    match: dict[str, object],
    puuid: str,
    mapper: CDragonMapper,
) -> None:
    participant = extract_participant(match, puuid)
    active_traits = [
        mapper.translate_trait(str(t.get("name") or ""))
        for t in (participant.get("traits") or [])
        if isinstance(t, dict) and int(t.get("tier_current") or 0) > 0
    ]
    augments = [
        mapper.translate_augment(str(aug))
        for aug in (participant.get("augments") or [])
        if aug
    ]
    board = [
        format_unit_line(unit, mapper)
        for unit in (participant.get("units") or [])
        if isinstance(unit, dict)
    ]

    print(f"[DRY RUN] Would create: {title} ({match_id})")
    print(f"  Traits:   {', '.join(active_traits) if active_traits else 'None'}")
    print(f"  Augments: {', '.join(augments) if augments else 'None'}")
    print(f"  Board:    {'; '.join(board) if board else 'None'}")


def sync_matches(
    config: Config,
    *,
    count: int = 20,
    start: int = 0,
    refresh_cdragon: bool = False,
    dry_run: bool = False,
    patch_override: str | None = None,
    riot_client: RiotClient | None = None,
    cdragon: CDragonMapper | None = None,
    notion: NotionSync | None = None,
) -> SyncSummary:
    """Run the fetch -> map -> deduplicate -> push sync pipeline."""
    mapper = cdragon or CDragonMapper(cache_path=config.cdragon_cache_path)
    mapper.load(force_refresh=refresh_cdragon)

    notion_client = notion or NotionSync(
        token=config.notion_token,
        database_id=config.notion_database_id,
    )

    owns_riot = riot_client is None
    client = riot_client or RiotClient(
        api_key=config.riot_api_key,
        region=config.riot_region,
        platform=config.riot_platform,
    )

    try:
        puuid = client.get_puuid(config.riot_game_name, config.riot_tag_line)
        match_ids = client.get_match_ids(puuid, count=count, start=start)
        if not match_ids:
            return SyncSummary(
                fetched=0,
                skipped=0,
                created=0,
                failed=0,
                dry_run=dry_run,
            )

        existing_ids = notion_client.get_existing_match_ids(match_ids)

        new_match_ids = [mid for mid in match_ids if mid not in existing_ids]
        skipped = len(match_ids) - len(new_match_ids)

        title_prop = notion_client.title_property
        prop_types = notion_client.property_types
        fallback_patch = (patch_override or "").strip() or config.tft_patch

        created = 0
        failed = 0

        for match_id in reversed(new_match_ids):
            try:
                match = client.get_match(match_id)
                properties = format_match_properties(
                    match,
                    puuid,
                    mapper,
                    title_property=title_prop,
                    property_types=prop_types,
                    fallback_patch=fallback_patch,
                )
                blocks = format_match_blocks(match, puuid, mapper)
                title = _extract_title_from_properties(properties, title_prop) or match_id

                if dry_run:
                    _print_dry_run_preview(title, match_id, match, puuid, mapper)
                else:
                    page = notion_client.create_match_page(properties, blocks)
                    page_url = page.get("url", "")
                    logger.info("Created Notion page: %s (%s) %s", title, match_id, page_url)

                created += 1
            except Exception as exc:
                failed += 1
                logger.error("Failed to process match %s: %s", match_id, exc)

        return SyncSummary(
            fetched=len(match_ids),
            skipped=skipped,
            created=created,
            failed=failed,
            dry_run=dry_run,
        )
    finally:
        if owns_riot:
            client.close()


def main(argv: Sequence[str] | None = None) -> int:
    """Run the TFT-to-Notion match sync CLI."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )

    try:
        config = load_config()
    except ValueError as exc:
        logger.error("Configuration error: %s", exc)
        return 1

    try:
        summary = sync_matches(
            config,
            count=args.count,
            start=args.start,
            refresh_cdragon=args.refresh_cdragon,
            dry_run=args.dry_run,
            patch_override=args.patch,
        )
    except (RiotAPIError, ValueError) as exc:
        logger.error("Sync failed: %s", exc)
        return 1
    except Exception as exc:
        logger.error("Unexpected sync error: %s", exc)
        return 1

    action_label = "would create" if summary.dry_run else "created"
    print(
        f"Sync complete: fetched={summary.fetched}, "
        f"skipped={summary.skipped}, "
        f"{action_label}={summary.created}, "
        f"failed={summary.failed}"
    )
    return 1 if summary.failed > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
