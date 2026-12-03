# TFT Match Notes

Automatically pull recent **Teamfight Tactics (TFT)** matches from the Riot Games API, enrich internal IDs with human-readable names and icons via CommunityDragon, and create structured match pages in a **Notion Database** for post-game review and note-taking.

## Project Structure

```text
tft-match-notes/
├── .env                    # Secret keys & config (gitignored; copy from .env.example)
├── .env.example            # Template for required environment variables
├── .gitignore              # Ignores .env, caches, virtualenvs, and data/cdragon_cache.json
├── pyproject.toml          # Project metadata, dependencies, and CLI entrypoint
├── README.md               # Setup guide, Riot API notes, and Notion DB schema
│
├── data/
│   ├── .gitkeep            # Keeps data/ tracked in git
│   └── cdragon_cache.json  # Cached CommunityDragon ID-to-name mappings (generated at runtime)
│
└── src/
    ├── __init__.py         # Package metadata
    ├── main.py             # CLI entrypoint: fetch -> map -> deduplicate -> push
    ├── config.py           # Loads & validates .env configuration
    ├── riot_client.py      # Riot API client with rate-limit handling
    ├── cdragon.py          # CommunityDragon fetcher, cache, and ID translator
    ├── formatter.py        # Converts MatchDto into Notion properties & page blocks
    └── notion_sync.py      # Queries Notion DB for existing Match IDs & creates pages
```

## Prerequisites

- **Python 3.11+**
- A **Riot Games API key** (from the [Riot Developer Portal](https://developer.riotgames.com/))
- A **Notion Internal Integration** token and a target **Notion Database** shared with that integration

## Local Setup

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
   | `RIOT_REGION` | Yes | Regional routing for `ACCOUNT-V1` & `TFT-MATCH-V1` (`americas`, `europe`, `asia`, or `sea`). |
   | `RIOT_PLATFORM` | No | Platform routing for optional rank/LP lookups via `TFT-SUMMONER-V1` & `TFT-LEAGUE-V1` (e.g., `na1`, `euw1`, `kr`, `sg2`). |
   | `NOTION_TOKEN` | Yes | Secret token for your Notion Internal Integration. |
   | `NOTION_DATABASE_ID` | Yes | ID of the Notion database to sync match pages into. |

## Riot API Notes

- **API Key Types:** Development keys expire every **24 hours**. For an ongoing personal tool, register for a **Personal API Key**, which does not expire.
- **Rate Limits:** Both Development and Personal keys share rate limits of **20 requests / 1 second** and **100 requests / 2 minutes**.
- **Data Scope & Limitations:** The post-game `TFT-MATCH-V1` endpoint returns end-of-game snapshots only—it does not include round-by-round combat logs, hex positioning, shop rolls, or unpicked augment options. Use the generated Notion page body to record those details manually.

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
| **Last Round** | Number | Round eliminated |
| **Traits** | Multi-select | Active traits |
| **Augments** | Text | Chosen augments |
| **Board** | Text | Final board units, star levels, and equipped items (from `units` via CommunityDragon) |
| **Notes** | Text | Manual post-game notes |
| **Tags** | Multi-select | Manual review tags (e.g., `bad-econ`, `contested`, `highroll`) |

### Page Body Template

Each synced match page will include:
- **Final Board Summary:** Units, star levels, and equipped items translated via CommunityDragon.
- **Post-Game Review Prompts:** Empty sections for *Game Plan*, *Augment / Pivot Decisions*, and *Mistakes & Takeaways*.

## Planned CLI Usage

Once implementation is complete, you will be able to run the sync pipeline with:

```powershell
python -m src.main
```

Or via the installed console script:

```powershell
tft-match-notes
```
