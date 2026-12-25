"""Which station is the best choice, counting the fuel the detour takes."""

from collections.abc import Mapping
from dataclasses import dataclass

from .const import ON_ROUTE_METRES, ON_ROUTE_SECONDS, PRICE_MARGIN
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
    # Against the station you would use without a detour.
    saving_detour: float | None
    # Against the national average price; None when it is unknown.
    saving_average: float | None
    # That station: the cheapest on the route, or else the least out of the way.
    usual: Option | None = None
    # When there are no options: the closest station past the maximum distance.
    nearest: tuple[StationPrice, Detour] | None = None

    @property
    def best(self) -> Option | None:
        """The station to go to."""
        return self.options[0] if self.options else None


def advise(
    prices: Mapping[str, StationPrice],
    detours: Mapping[str, Detour],
    average: float | None,
    *,
    max_detour_km: float,
    max_minutes: float,
    min_saving: float,
    litres: float,
    consumption: float,
) -> Advice:
    """Rank the stations by what a fill-up really costs, and pick one.

    A detour has to stay within the maximum distance and time, and save at least the
    minimum. Otherwise the advice is the station that is least out of the way.
    """
    known = [(prices[key], detour) for key, detour in detours.items() if key in prices]
    options = [
        Option(
            price,
            detour,
            (litres + detour.metres / 1000 * consumption / 100) * price.price,
        )
        for price, detour in known
        if detour.metres <= max_detour_km * 1000
    ]
    if not options:
        nearest = min(known, key=lambda pair: pair[1].metres, default=None)
        return Advice([], None, None, nearest=nearest)
    in_time = [o for o in options if o.detour.seconds <= max_minutes * 60]
    if in_time:
        options = in_time
    options.sort(key=lambda option: (option.cost, option.detour.metres))
    # Where you would go without a detour.
    if on_route := [option for option in options if option.on_route]:
        usual = on_route[0]
    else:
        usual = min(options, key=lambda option: (option.detour.seconds, option.cost))
    worth_it = [usual]
    if in_time:
        limit = usual.cost - min_saving + 1e-9
        worth_it += [o for o in options if o is not usual and o.cost <= limit]
    # Of the stations that cost about the same, the one with the smallest detour.
    limit = min(o.cost for o in worth_it) + litres * PRICE_MARGIN + 1e-9
    best = min(
        (option for option in worth_it if option.cost <= limit),
        key=lambda option: (option.detour.metres, option.cost),
    )
    options.remove(best)
    options.insert(0, best)
    return Advice(
        options,
        usual.cost - best.cost,
        None if average is None else litres * average - best.cost,
        usual,
    )
