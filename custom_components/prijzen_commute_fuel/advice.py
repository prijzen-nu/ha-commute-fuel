"""Which station is the best choice, counting the fuel the detour takes."""

from collections.abc import Mapping
from dataclasses import dataclass

from .const import (
    DETOUR_SECONDS_PER_KM,
    ON_ROUTE_METRES,
    ON_ROUTE_SECONDS,
    PRICE_MARGIN,
)
from .feed import StationPrice
from .network import Detour


@dataclass(frozen=True, slots=True)
class Option:
    """A station within the chosen detour."""

    station: StationPrice
    detour: Detour
    # The fill-up plus the fuel burnt on the detour, in euros.
    cost: float

    @property
    def on_route(self) -> bool:
        """Whether the station is as good as on the route."""
        return (
            self.detour.metres <= ON_ROUTE_METRES
            and self.detour.seconds <= ON_ROUTE_SECONDS
        )


@dataclass(frozen=True, slots=True)
class Advice:
    """The options, best first, and what the best one saves in euros."""

    options: list[Option]
    # Against the cheapest station on the route; None when there is none.
    saving_on_route: float | None
    # Against the national average price; None when it is unknown.
    saving_average: float | None

    @property
    def best(self) -> Option | None:
        """The station to go to."""
        return self.options[0] if self.options else None


def advise(
    prices: Mapping[str, StationPrice],
    detours: Mapping[str, Detour],
    average: float | None,
    max_detour_km: float,
    litres: float,
    consumption: float,
) -> Advice:
    """Rank the stations within the detour by what a fill-up really costs."""
    options = []
    for station_id, detour in detours.items():
        price = prices.get(station_id)
        if (
            price is None
            or detour.metres > max_detour_km * 1000
            or detour.seconds > max_detour_km * DETOUR_SECONDS_PER_KM
        ):
            continue
        burnt = detour.metres / 1000 * consumption / 100
        options.append(Option(price, detour, (litres + burnt) * price.price))
    options.sort(key=lambda option: (option.cost, option.detour.metres))
    if not options:
        return Advice([], None, None)
    # Of the stations that cost about the same, the one with the smallest detour.
    limit = options[0].cost + litres * PRICE_MARGIN + 1e-9
    best = min(
        (option for option in options if option.cost <= limit),
        key=lambda option: (option.detour.metres, option.cost),
    )
    options.remove(best)
    options.insert(0, best)
    cost = best.cost
    on_route = min(
        (option for option in options if option.on_route),
        key=lambda option: option.cost,
        default=None,
    )
    if best.on_route:
        on_route = best
    return Advice(
        options,
        None if on_route is None else on_route.cost - cost,
        None if average is None else litres * average - cost,
    )
