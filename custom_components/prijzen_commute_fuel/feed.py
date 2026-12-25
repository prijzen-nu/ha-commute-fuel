"""Pump prices from Prijzen.nu.

The request is the same for everybody: it holds no location, fuel or other choice.
"""

import asyncio
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

from .const import CHAINS, FEED_URL, MAX_PRICE_AGE, ONE_PAGE_CHAINS, SIGN_CHAINS

_CACHE_TIME = timedelta(minutes=30)
_HEADERS = {"User-Agent": "PrijzenCommuteFuel (Home Assistant)"}


class FeedError(Exception):
    """The prices could not be read."""


@dataclass(frozen=True, slots=True)
class StationPrice:
    """The price of one fuel at one station."""

    station_id: str
    name: str
    chain: str
    place: str | None
    postcode: str | None
    price: float
    date: date | None


@dataclass(frozen=True, slots=True)
class Prices:
    """The prices of all fuels."""

    stations: dict[str, dict[str, StationPrice]]
    national_average: dict[str, float]


def station_id(item: dict[str, Any]) -> str:
    """Return what a station is known by: its page, which is also the link to it."""
    url: str = item["url"]
    if item["providerId"] in ONE_PAGE_CHAINS:
        return f"{url}#{(item.get('postcode') or '').replace(' ', '')}"
    return url


def _date(value: Any) -> date | None:
    try:
        return date.fromisoformat(value[:10])
    except TypeError, ValueError:
        return None


def parse(payload: Any, today: date) -> Prices:
    """Read the feed; items that don't look right are skipped."""
    try:
        items = payload["items"]
        fetched = {
            source["id"]: _date(source.get("fetchedAt"))
            for source in payload["sources"]
        }
    except (KeyError, TypeError) as err:
        raise FeedError("unexpected answer") from err
    stations: dict[str, dict[str, StationPrice]] = {}
    average: dict[str, float] = {}
    for item in items:
        try:
            fuel, price = item["fuel"], float(item["perLitre"])
            kind, chain, key = item["kind"], item["providerId"], station_id(item)
        except KeyError, TypeError, ValueError:
            continue
        if not 0.3 < price < 5:
            continue
        if kind == "gemiddelde":
            average[fuel] = price
            continue
        if kind != "pompprijs" or chain not in CHAINS or item.get("country"):
            continue
        # A station without a date of its own was read when its chain was.
        day = _date(item.get("date")) or fetched.get(chain)
        if day is not None and today - day > MAX_PRICE_AGE:
            continue
        name, provider = item.get("station") or "", item.get("provider") or chain
        if chain not in SIGN_CHAINS and provider.lower() not in name.lower():
            name = f"{provider} {name}".strip()
        by_station = stations.setdefault(fuel, {})
        known = by_station.get(key)
        if known is None or price < known.price:
            by_station[key] = StationPrice(
                key, name, provider, item.get("place"), item.get("postcode"), price, day
            )
    if not stations:
        raise FeedError("no pump prices in the answer")
    return Prices(stations, average)


class PriceFeed:
    """Reads the feed, once for all commutes together."""

    def __init__(self, session: ClientSession) -> None:
        """Initialize the feed."""
        self._session = session
        self._lock = asyncio.Lock()
        self._prices: Prices | None = None
        self._read_at: datetime | None = None

    async def async_get(self, now: datetime) -> Prices:
        """Return the prices, from memory when they were just read."""
        async with self._lock:
            if self._prices and self._read_at and now - self._read_at < _CACHE_TIME:
                return self._prices
            try:
                async with self._session.get(
                    FEED_URL, headers=_HEADERS, timeout=ClientTimeout(total=30)
                ) as response:
                    response.raise_for_status()
                    payload = await response.json()
            except (ClientError, TimeoutError, ValueError) as err:
                raise FeedError(str(err) or type(err).__name__) from err
            self._prices = parse(payload, now.date())
            self._read_at = now
            return self._prices
