"""Unit tests for `src.cdragon`."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from src.cdragon import CDragonMapper, humanize_internal_id, parse_cdragon_payload


def _sample_cdragon_payload() -> dict:
    return {
        "items": [
            {
                "apiName": "TFT_Item_GuinsoosRageblade",
                "name": "Guinsoo's Rageblade",
                "icon": "ASSETS/Maps/Particles/TFT/Item_Icons/Standard/Guinsoos_Rageblade.tex",
            },
            {
                "apiName": "TFT13_Augment_SniperCrest",
                "name": "Sniper Crest",
                "icon": "ASSETS/Maps/Particles/TFT/Item_Icons/Augments/SniperCrest.tex",
            },
        ],
        "setData": [
            {
                "number": 12,
                "champions": [{"apiName": "TFT12_Ahri", "name": "Ahri"}],
                "traits": [{"apiName": "TFT12_Arcana", "name": "Arcana"}],
                "augments": ["TFT13_Augment_SniperCrest"],
            },
            {
                "number": 13,
                "champions": [{"apiName": "TFT13_Jinx", "name": "Jinx"}],
                "traits": [{"apiName": "TFT13_Sniper", "name": "Sniper"}],
                "augments": [
                    {"apiName": "TFT13_Augment_Custom", "name": "Custom Augment"},
                ],
            },
        ],
    }


def test_parse_cdragon_payload_extracts_all_categories() -> None:
    parsed = parse_cdragon_payload(_sample_cdragon_payload())

    assert parsed["champions"]["TFT13_Jinx"] == "Jinx"
    assert parsed["traits"]["TFT13_Sniper"] == "Sniper"
    assert parsed["items"]["TFT_Item_GuinsoosRageblade"] == "Guinsoo's Rageblade"
    assert parsed["augments"]["TFT13_Augment_SniperCrest"] == "Sniper Crest"
    assert parsed["augments"]["TFT13_Augment_Custom"] == "Custom Augment"


def test_humanize_internal_id_formats_unmapped_ids() -> None:
    assert humanize_internal_id("TFT_Item_GuinsoosRageblade") == "Guinsoos Rageblade"
    assert humanize_internal_id("Set8_Brawler") == "Brawler"
    assert humanize_internal_id("TFT9_Augment_CyberneticImplants1") == "Cybernetic Implants 1"
    assert humanize_internal_id("DA_19_Elderwood") == "Elderwood"
    assert humanize_internal_id("DA_FocusedFire") == "Focused Fire"
    assert humanize_internal_id("DA_19_Item_TestItem") == "Test Item"
    assert humanize_internal_id("DarkFlight") == "Dark Flight"


def test_humanize_internal_id_strips_set19_postfix() -> None:
    assert humanize_internal_id("DA_Pyke19") == "Pyke"
    assert humanize_internal_id("DA_Pyke_19") == "Pyke"
    assert humanize_internal_id("DA_Renegade19") == "Renegade"
    assert humanize_internal_id("DA_DemonVision19") == "Demon Vision"
    assert humanize_internal_id("DA_DrMundo19_UniqueTrait") == "Dr Mundo Unique Trait"
    assert humanize_internal_id("DA_Manager19_Emblem") == "Manager Emblem"
    assert humanize_internal_id("DA_19_Ahri") == "Ahri"
    assert humanize_internal_id("DA_Test190Trait") == "Test 190Trait"
    assert humanize_internal_id("DA_Test219Trait") == "Test 219Trait"
    assert humanize_internal_id("19") == "19"


def test_mapper_strips_set19_postfix_from_traits_and_units(tmp_path: Path) -> None:
    mapper = CDragonMapper(cache_path=tmp_path / "unused.json")
    mapper._apply_mappings(
        {
            "champions": {"DA_Vayne19": "Vayne 19"},
            "traits": {"DA_Juggernaut19": "Juggernaut 19"},
            "items": {},
            "augments": {},
        }
    )

    assert mapper.translate_champion("DA_Vayne19") == "Vayne"
    assert mapper.translate_champion("DA_Pyke19") == "Pyke"
    assert mapper.translate_trait("DA_Juggernaut19") == "Juggernaut"
    assert mapper.translate_trait("DA_Renegade19") == "Renegade"
    assert mapper.translate_trait("DA_DrMundo19_UniqueTrait") == "Dr Mundo Unique Trait"


def test_mapper_fetches_caches_and_reuses_fresh_cache(tmp_path: Path) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_sample_cdragon_payload())

    now = 1_000_000.0
    cache_file = tmp_path / "data" / "cdragon_cache.json"
    http_client = httpx.Client(transport=httpx.MockTransport(handler))

    mapper = CDragonMapper(
        cache_path=cache_file,
        ttl_seconds=3600,
        client=http_client,
        time_fn=lambda: now,
    )
    mapper.load()

    assert calls == 1
    assert cache_file.exists()
    assert mapper.translate_champion("tft13_jinx") == "Jinx"
    assert mapper.translate_trait("TFT13_Sniper") == "Sniper"
    assert mapper.translate_item("TFT_Item_GuinsoosRageblade") == "Guinsoo's Rageblade"
    assert mapper.translate_augment("TFT13_Augment_SniperCrest") == "Sniper Crest"
    assert mapper.translate_champion("TFT13_UnknownHero") == "Unknown Hero"

    # Second load within TTL should not hit network
    now += 100.0
    mapper2 = CDragonMapper(
        cache_path=cache_file,
        ttl_seconds=3600,
        client=http_client,
        time_fn=lambda: now,
    )
    mapper2.load()
    assert calls == 1
    assert mapper2.translate_champion("TFT13_Jinx") == "Jinx"

    # Force refresh hits network again
    mapper2.load(force_refresh=True)
    assert calls == 2


def test_mapper_falls_back_to_stale_cache_on_network_error(tmp_path: Path) -> None:
    cache_file = tmp_path / "cdragon_cache.json"
    cache_file.write_text(
        json.dumps(
            {
                "fetched_at": 100.0,
                "champions": {"TFT13_Jinx": "Jinx"},
                "traits": {},
                "items": {},
                "augments": {},
            }
        ),
        encoding="utf-8",
    )

    def failing_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="Server Error")

    mapper = CDragonMapper(
        cache_path=cache_file,
        ttl_seconds=60,
        client=httpx.Client(transport=httpx.MockTransport(failing_handler)),
        time_fn=lambda: 1000.0,
    )
    mapper.load()
    assert mapper.translate_champion("TFT13_Jinx") == "Jinx"


def test_mapper_raises_when_no_cache_and_fetch_fails(tmp_path: Path) -> None:
    def failing_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    mapper = CDragonMapper(
        cache_path=tmp_path / "missing.json",
        client=httpx.Client(transport=httpx.MockTransport(failing_handler)),
    )
    with pytest.raises(httpx.HTTPStatusError):
        mapper.load()
