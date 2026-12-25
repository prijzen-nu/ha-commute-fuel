"""Look up a Dutch address at PDOK, the government's open address service."""

import re
from typing import Any
import unicodedata

from aiohttp import ClientError, ClientSession, ClientTimeout

PDOK_URL = "https://api.pdok.nl/bzk/locatieserver/search/v3_1/free"
FIELDS = "straatnaam,huisnummer,postcode,woonplaatsnaam,centroide_ll"
# Official names that hardly anyone types.
EVERYDAY_NAMES = {"s gravenhage": "den haag", "s hertogenbosch": "den bosch"}


class AddressError(Exception):
    """PDOK gave no usable answer."""


def _plain(text: str) -> str:
    """Return lower case words without accents or punctuation."""
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _is_match(typed: str, found: dict[str, Any]) -> bool:
    """Whether this is the address that was typed.

    PDOK answers with the closest address it has, also for a street that doesn't exist.
    """
    postcode = re.search(r"\b(\d{4}) ?([a-z]{2})\b", typed)
    if postcode and "".join(postcode.groups()).upper() == found.get("postcode"):
        typed = typed.replace(postcode.group(), " ", 1)
    else:
        town = _plain(found["woonplaatsnaam"])
        names = (town, EVERYDAY_NAMES.get(town, town))
        if _plain(found["straatnaam"]) not in typed or not any(
            re.search(rf"\b{name}\b", typed) for name in names
        ):
            return False
    return re.search(rf"\b{found['huisnummer']}(?!\d)", typed) is not None


async def async_find_address(
    session: ClientSession, address: str
) -> tuple[float, float] | None:
    """Return the latitude and longitude of an address, or None if it isn't there."""
    try:
        async with session.get(
            PDOK_URL,
            params={"q": address, "fq": "type:adres", "rows": 10, "fl": FIELDS},
            timeout=ClientTimeout(total=15),
        ) as response:
            response.raise_for_status()
            answer = await response.json()
        typed = _plain(address)
        for found in answer["response"]["docs"]:
            if _is_match(typed, found):
                lon, lat = re.findall(r"[\d.]+", found["centroide_ll"])
                return float(lat), float(lon)
    except (ClientError, TimeoutError, KeyError, TypeError, ValueError) as err:
        # Without the cause: its text can hold the address.
        raise AddressError(type(err).__name__) from None
    return None
