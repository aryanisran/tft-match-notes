"""Riot Games API client for ACCOUNT-V1, TFT-MATCH-V1, and optional rank/LP endpoints with rate-limit handling."""

from __future__ import annotations

import time
from typing import Any, Callable
from urllib.parse import quote

import httpx

_TRANSIENT_STATUS_CODES = frozenset({500, 502, 503, 504})


class RiotAPIError(Exception):
    """Raised when the Riot Games API returns an error or transport fails."""

    def __init__(self, status_code: int | None, message: str) -> None:
        self.status_code = status_code
        self.message = message
        prefix = f"HTTP {status_code}: " if status_code is not None else ""
        super().__init__(f"{prefix}{message}")


class RiotClient:
    """HTTP client for Riot Games TFT and Account APIs with pacing and retries."""

    def __init__(
        self,
        api_key: str,
        region: str,
        platform: str | None = None,
        *,
        client: httpx.Client | None = None,
        max_retries: int = 3,
        min_request_interval: float = 0.06,
        sleep_fn: Callable[[float], None] = time.sleep,
        monotonic_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.api_key = api_key
        self.region = region.lower()
        self.platform = platform.lower() if platform else None
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=20.0)
        self.max_retries = max_retries
        self.min_request_interval = min_request_interval
        self._sleep_fn = sleep_fn
        self._monotonic_fn = monotonic_fn
        self._last_request_at: float | None = None

    def __enter__(self) -> RiotClient:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying HTTP client if created by this instance."""
        if self._owns_client:
            self._client.close()

    def _pace_request(self) -> None:
        if self._last_request_at is not None and self.min_request_interval > 0:
            elapsed = self._monotonic_fn() - self._last_request_at
            remaining = self.min_request_interval - elapsed
            if remaining > 0:
                self._sleep_fn(remaining)

    @staticmethod
    def _parse_retry_after(header_value: str | None, default: float = 2.0) -> float:
        if not header_value:
            return default
        try:
            parsed = float(header_value)
            return parsed if parsed > 0 else default
        except ValueError:
            return default

    def _request_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> Any:
        headers = {"X-Riot-Token": self.api_key}

        for attempt in range(self.max_retries + 1):
            self._pace_request()
            try:
                response = self._client.get(url, params=params, headers=headers)
            except httpx.TransportError as exc:
                self._last_request_at = self._monotonic_fn()
                if attempt >= self.max_retries:
                    raise RiotAPIError(
                        None, f"Riot API transport error for {url}: {exc}"
                    ) from exc
                self._sleep_fn(1.0 * (2**attempt))
                continue

            self._last_request_at = self._monotonic_fn()
            status = response.status_code

            if 200 <= status < 300:
                return response.json()

            if status == 429:
                if attempt >= self.max_retries:
                    raise RiotAPIError(
                        429, f"Riot API rate limit exceeded after retries: {url}"
                    )
                delay = self._parse_retry_after(response.headers.get("Retry-After")) + 0.1
                self._sleep_fn(delay)
                continue

            if status in _TRANSIENT_STATUS_CODES:
                if attempt >= self.max_retries:
                    raise RiotAPIError(
                        status,
                        f"Riot API transient error ({status}) after retries: {url}",
                    )
                self._sleep_fn(1.0 * (2**attempt))
                continue

            if status in (401, 403):
                raise RiotAPIError(
                    status,
                    "Riot API authentication failed (check if RIOT_API_KEY is valid or expired).",
                )

            if status == 404:
                raise RiotAPIError(404, f"Riot API resource not found: {url}")

            raise RiotAPIError(status, response.text or f"Unexpected error from {url}")

        raise RiotAPIError(None, f"Riot API request exhausted retries: {url}")

    def get_puuid(self, game_name: str, tag_line: str) -> str:
        """Resolve a Riot ID (gameName#tagLine) to its encrypted PUUID."""
        # ACCOUNT-V1 only supports americas, asia, and europe (SEA accounts use asia).
        account_region = "asia" if self.region == "sea" else self.region
        encoded_name = quote(game_name, safe="")
        encoded_tag = quote(tag_line, safe="")
        url = (
            f"https://{account_region}.api.riotgames.com"
            f"/riot/account/v1/accounts/by-riot-id/{encoded_name}/{encoded_tag}"
        )
        data = self._request_json(url)
        puuid = data.get("puuid")
        if not puuid:
            raise RiotAPIError(None, f"Missing 'puuid' in ACCOUNT-V1 response for {game_name}#{tag_line}")
        return str(puuid)

    def get_match_ids(
        self,
        puuid: str,
        *,
        count: int = 20,
        start: int = 0,
        start_time: int | None = None,
        end_time: int | None = None,
    ) -> list[str]:
        """Fetch recent TFT match IDs for a PUUID."""
        if not 1 <= count <= 100:
            raise ValueError(f"count must be between 1 and 100 (got {count})")
        if start < 0:
            raise ValueError(f"start must be >= 0 (got {start})")

        encoded_puuid = quote(puuid, safe="")
        url = (
            f"https://{self.region}.api.riotgames.com"
            f"/tft/match/v1/matches/by-puuid/{encoded_puuid}/ids"
        )
        params: dict[str, Any] = {"start": start, "count": count}
        if start_time is not None:
            params["startTime"] = start_time
        if end_time is not None:
            params["endTime"] = end_time

        data = self._request_json(url, params=params)
        return [str(mid) for mid in data]

    def get_match(self, match_id: str) -> dict[str, Any]:
        """Fetch the full MatchDto payload for a given TFT match ID."""
        encoded_match = quote(match_id, safe="")
        url = (
            f"https://{self.region}.api.riotgames.com"
            f"/tft/match/v1/matches/{encoded_match}"
        )
        data = self._request_json(url)
        if not isinstance(data, dict):
            raise RiotAPIError(None, f"Unexpected non-object response for match {match_id}")
        return data

    def get_ranked_entries(self, puuid: str) -> list[dict[str, Any]]:
        """Fetch optional TFT ranked league entries for a PUUID using platform routing."""
        if not self.platform:
            raise ValueError("RIOT_PLATFORM must be configured to fetch ranked entries")

        encoded_puuid = quote(puuid, safe="")
        summoner_url = (
            f"https://{self.platform}.api.riotgames.com"
            f"/tft/summoner/v1/summoners/by-puuid/{encoded_puuid}"
        )
        summoner = self._request_json(summoner_url)
        summoner_id = summoner.get("id") if isinstance(summoner, dict) else None

        if summoner_id:
            league_url = (
                f"https://{self.platform}.api.riotgames.com"
                f"/tft/league/v1/entries/by-summoner/{quote(str(summoner_id), safe='')}"
            )
        else:
            league_url = (
                f"https://{self.platform}.api.riotgames.com"
                f"/tft/league/v1/by-puuid/{encoded_puuid}"
            )

        data = self._request_json(league_url)
        return list(data) if isinstance(data, list) else []
