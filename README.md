<div align="center">

# TFT Match Notes

**Automatically pull recent Teamfight Tactics (TFT) matches from the Riot Games API, enrich internal IDs via CommunityDragon, and create structured match pages in Notion.**

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow?style=flat-square)](LICENSE)

<img width="952" height="771" alt="image" src="https://github.com/user-attachments/assets/b8d7ea0a-4ce9-4fd3-b7df-1ff81a3055c2" />



</div>

---

## Overview

Automatically pull recent **Teamfight Tactics (TFT)** matches from the Riot Games API, enrich internal IDs with human-readable names via CommunityDragon, and create structured match pages in a **Notion Database** for post-game review and note-taking.

---

## Getting Started

### Prerequisites

- **Python 3.11+**
- A **Riot Games API key** (from the [Riot Developer Portal](https://developer.riotgames.com/))
- A **Notion Internal Integration** token and a target **Notion Database** shared with that integration

### Local Setup

1. **Create and activate a virtual environment:**

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   *(On macOS/Linux: `source .venv/bin/activate`)*

2. **Install the project in editable mode:**

   ```powershell
   pip install -e .
   ```

   To also install `pytest` for running the test suite:

   ```powershell
   pip install -e ".[dev]"
   ```

3. **Configure environment variables:**

   Copy `.env.example` to `.env` and fill in your credentials:

   ```powershell
   Copy-Item .env.example .env
   ```

   | Variable | Required | Description |
   | :--- | :--- | :--- |
   | `RIOT_API_KEY` | Yes | Riot Games API key sent via the `X-Riot-Token` header. |
   | `RIOT_GAME_NAME` | Yes | Your Riot ID game name (before the `#`). |
   | `RIOT_TAG_LINE` | Yes | Your Riot ID tag line (after the `#`, without `#`). |
   | `RIOT_REGION` | Yes | Regional routing for `TFT-MATCH-V1` (`americas`, `europe`, `asia`, or `sea`; `sea` automatically routes `ACCOUNT-V1` lookups through `asia`). |
   | `RIOT_PLATFORM` | No | Platform routing for optional rank/LP lookups via `TFT-SUMMONER-V1` & `TFT-LEAGUE-V1` (e.g., `na1`, `euw1`, `kr`, `sg2`). |
   | `NOTION_TOKEN` | Yes | Secret token for your Notion Internal Integration. |
   | `NOTION_DATABASE_ID` | Yes | ID of the Notion database to sync match pages into. |
   | `CDRAGON_CACHE_PATH` | No | Custom path for the CommunityDragon cache JSON (default: `data/cdragon_cache.json`). |
   | `TFT_PATCH` | No | Fallback `Patch` label when Riot's `game_version` has no numeric patch (e.g., `19.1`); overridden by `--patch`. |

---

## Notion Setup

1. Create an Internal Integration at [notion.so/my-integrations](https://www.notion.so/my-integrations) and copy the integration secret into `NOTION_TOKEN`.
2. Create a new Notion Database with the schema below (or add these properties to an existing database).
3. Open the database in Notion → click `•••` (top right) → **Connections** → add your integration.
4. Copy the database ID from the database URL into `NOTION_DATABASE_ID`.

### Recommended Notion Database Schema

| Property Name | Notion Type | Source / Purpose |
| :--- | :--- | :--- |
| **Title** (or `Game`) | Title | e.g., `#2 — Sniper / Warden` or `Match NA1_12345` |
| **Match ID** | Text | Unique Riot match ID (used for deduplication) |
| **Date** | Date | Match timestamp (`info.game_datetime`) |
| **Placement** | Number | 1–8 |
| **Patch** | Select | Game version (`info.game_version`) |
| **Level** | Number | Final Tactician level |
| **Last Round** | Text | Stage and round eliminated (e.g., `6-4`) |
| **Traits** | Multi-select | Active traits |
| **Augments** | Text | Chosen augments |
| **Board** | Text | Final board units, star levels, and equipped items (from `units` via CommunityDragon) |
| **Notes** | Text | Manual post-game notes |
| **Tags** | Multi-select | Manual review tags (e.g., `bad-econ`, `contested`, `highroll`) |

> **Schema flexibility:** `NotionSync` automatically resolves Notion API `2025-09-03` data source IDs, detects your database's `title` property name (whether `Title`, `Game`, etc.), adapts to column types (e.g., `Augments` as Text or Multi-select), and safely skips any property not present in your database.

### Page Body Template

Each synced match page includes:
- **Match Summary:** Placement, level, last round, duration, gold left, eliminations, total damage to players, active traits with counts, and augments.
- **Final Board:** Units sorted by star tier and rarity with equipped items translated via CommunityDragon.
- **Post-Game Review:** Empty sections for *Game Plan*, *Augment / Pivot Decisions*, and *Mistakes & Takeaways*.

---

## Riot API Notes

- **API Key Types:** Development keys expire every **24 hours**. For an ongoing personal tool, register for a **Personal API Key**, which does not expire.
- **Rate Limits:** Both Development and Personal keys share rate limits of **20 requests / 1 second** and **100 requests / 2 minutes**.
- **Data Scope & Limitations:** The post-game `TFT-MATCH-V1` endpoint returns end-of-game snapshots only—it does not include round-by-round combat logs, hex positioning, shop rolls, or unpicked augment options. Use the generated Notion page body to record those details manually.

---

## Usage

Run the sync pipeline with:

```powershell
python -m src.main
```

Or via the installed console script:

```powershell
tft-match-notes
```

### CLI Options

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--count N` | `20` | Number of recent matches to fetch (`1`–`100`). |
| `--start N` | `0` | Match history pagination offset. |
| `--dry-run` | `false` | Fetch, deduplicate, and print match previews without creating Notion pages. |
| `--patch VALUE` | `none` | Fallback `Patch` label when Riot's `game_version` has no numeric patch (e.g., `19.1`; overrides `TFT_PATCH`, falls back to `Set <N>` if unset). |
| `--refresh-cdragon` | `false` | Force refresh the local `data/cdragon_cache.json` cache (7-day TTL by default). |
| `-v`, `--verbose` | `false` | Enable debug logging. |

### Examples

Preview the 3 most recent unsynced matches without writing to Notion:

```powershell
python -m src.main --dry-run --count 3
```

Sync your 5 most recent matches (skipping any `Match ID` already in Notion):

```powershell
python -m src.main --count 5
```

Force-refresh CommunityDragon mappings after a new TFT patch/set:

```powershell
python -m src.main --refresh-cdragon --count 10
```

---

## Running Tests

After installing dev dependencies (`pip install -e ".[dev]"`), run the offline unit test suite:

```powershell
pytest -v
```

---

## Project Structure

```text
tft-match-notes/
├── .env                    # Secret keys & config (gitignored; copy from .env.example)
├── .env.example            # Template for required environment variables
├── .gitignore              # Ignores .env, caches, virtualenvs, and data/cdragon_cache.json
├── LICENSE                 # MIT License
├── pyproject.toml          # Project metadata, dependencies, and CLI entrypoint
├── README.md               # Setup guide, Riot API notes, and Notion DB schema
│
├── data/
│   ├── .gitkeep            # Keeps data/ tracked in git
│   └── cdragon_cache.json  # Cached CommunityDragon ID-to-name mappings (generated at runtime)
│
├── src/
│   ├── __init__.py         # Package metadata
│   ├── main.py             # CLI entrypoint: fetch -> map -> deduplicate -> push
│   ├── config.py           # Loads & validates .env configuration
│   ├── riot_client.py      # Riot API client with rate-limit handling
│   ├── cdragon.py          # CommunityDragon fetcher, cache, and ID translator
│   ├── formatter.py        # Converts MatchDto into Notion properties & page blocks
│   └── notion_sync.py      # Queries Notion DB for existing Match IDs & creates pages
│
└── tests/
    ├── test_cdragon.py     # CommunityDragon parser, caching, and ID fallback tests
    ├── test_config.py      # Environment validation and normalization tests
    ├── test_formatter.py   # Notion property and page block formatting tests
    ├── test_main.py        # Sync orchestration, deduplication, and dry-run tests
    ├── test_notion_sync.py # Notion v3 data source & legacy DB query/create tests
    └── test_riot_client.py # Riot routing, pacing, and retry handling tests
```

---

## License

This project is licensed under the [MIT License](LICENSE).

---

## Legal

> TFT Match Notes isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games, and all associated properties are trademarks or registered trademarks of Riot Games, Inc.
