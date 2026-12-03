"""Unit tests for `src.riot_client`."""

from __future__ import annotations

import httpx
import pytest

from src.riot_client import RiotAPIError, RiotClient


def _make_client(
    handler,
    *,
    region: str = "sea",
    platform: str | None = "sg2",
    max_retries: int = 3,
    min_request_interval: float = 0.0,
    sleeps: list[float] | None = None,
) -> RiotClient:
    transport = httpx.MockTransport(handler)
    http_client = httpx.Client(transport=transport)
    return RiotClient(
        api_key="RGAPI-secret",
        region=region,
        platform=platform,
        client=http_client,
        max_retries=max_retries,
        min_request_interval=min_request_interval,
        sleep_fn=(sleeps.append if sleeps is not None else lambda _: None),
    )


def test_get_puuid_encodes_riot_id_and_sends_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"puuid": "puuid-abc", "gameName": "A B", "tagLine": "SG2"})

    client = _make_client(handler, region="asia")
    puuid = client.get_puuid("A B", "SG2")

    assert puuid == "puuid-abc"
    assert len(seen) == 1
    assert seen[0].headers["X-Riot-Token"] == "RGAPI-secret"
    assert str(seen[0].url) == "https://asia.api.riotgames.com/riot/account/v1/accounts/by-riot-id/A%20B/SG2"


def test_get_puuid_routes_sea_region_to_asia() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"puuid": "puuid-sea"})

    client = _make_client(handler, region="sea")
    assert client.get_puuid("Player", "SG2") == "puuid-sea"
    assert str(seen[0].url) == "https://asia.api.riotgames.com/riot/account/v1/accounts/by-riot-id/Player/SG2"


def test_get_match_ids_validates_bounds_and_passes_params() -> None:
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return httpx.Response(200, json=["SG2_100", "SG2_99"])

    client = _make_client(handler)
    ids = client.get_match_ids("puuid-1", count=5, start=10, start_time=1000, end_time=2000)

    assert ids == ["SG2_100", "SG2_99"]
    assert "start=10" in seen_urls[0]
    assert "count=5" in seen_urls[0]
    assert "startTime=1000" in seen_urls[0]
    assert "endTime=2000" in seen_urls[0]

    with pytest.raises(ValueError, match="count"):
        client.get_match_ids("puuid-1", count=101)
    with pytest.raises(ValueError, match="start"):
        client.get_match_ids("puuid-1", start=-1)


def test_retry_on_429_respects_retry_after_header() -> None:
    calls = 0
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "1.5"})
        return httpx.Response(200, json={"metadata": {"match_id": "SG2_1"}})

    client = _make_client(handler, sleeps=sleeps)
    match = client.get_match("SG2_1")

    assert match["metadata"]["match_id"] == "SG2_1"
    assert calls == 2
    assert sleeps == [pytest.approx(1.6)]


def test_retry_on_5xx_then_succeeds() -> None:
    calls = 0
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            return httpx.Response(503, text="unavailable")
        return httpx.Response(200, json=["SG2_1"])

    client = _make_client(handler, sleeps=sleeps)
    ids = client.get_match_ids("puuid-1", count=1)

    assert ids == ["SG2_1"]
    assert sleeps == [1.0, 2.0]


def test_auth_error_403_raises_immediately_without_retry() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(403, text="Forbidden")

    client = _make_client(handler)
    with pytest.raises(RiotAPIError) as exc_info:
        client.get_puuid("Name", "Tag")

    assert exc_info.value.status_code == 403
    assert "RIOT_API_KEY" in str(exc_info.value)
    assert calls == 1


def test_get_ranked_entries_uses_platform_routing() -> None:
    urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        if "/summoners/by-puuid/" in str(request.url):
            return httpx.Response(200, json={"id": "sum-123"})
        return httpx.Response(200, json=[{"tier": "DIAMOND", "rank": "IV", "leaguePoints": 42}])

    client = _make_client(handler, platform="sg2")
    entries = client.get_ranked_entries("puuid-1")

    assert entries[0]["tier"] == "DIAMOND"
    assert urls[0].startswith("https://sg2.api.riotgames.com/tft/summoner/v1/summoners/by-puuid/")
    assert urls[1].endswith("/tft/league/v1/entries/by-summoner/sum-123")


def test_get_ranked_entries_requires_platform() -> None:
    client = _make_client(lambda req: httpx.Response(200, json={}), platform=None)
    with pytest.raises(ValueError, match="RIOT_PLATFORM"):
        client.get_ranked_entries("puuid-1")
