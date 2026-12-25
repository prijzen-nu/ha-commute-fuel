"""Make data/roads.bin: the Dutch main roads, with each fuel station's way onto them.

    uv run --with osmium tools/build_network.py netherlands-latest.osm.pbf

Without an extract it only adds new stations to the file that is there, by postcode.

Reads an OpenStreetMap extract (Geofabrik), the station list from Prijzen.nu, and
the location of each station's postcode from PDOK (Kadaster, open data). It keeps the
roads from motorway down to tertiary, plus the small roads between a station and those,
and joins the pieces between junctions. The result is a derived database of
OpenStreetMap under the ODbL; see data/LICENSE.md.
"""

import argparse
from array import array
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, date, datetime
from heapq import heappop, heappush
import json
from pathlib import Path
import re
import sys
import time
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).parents[1]))

import itertools

from custom_components.prijzen_commute_fuel.const import (
    CHAINS,
    FEED_URL,
    ROADS_FILE,
    SIGN_CHAINS,
)
from custom_components.prijzen_commute_fuel.feed import station_id
from custom_components.prijzen_commute_fuel.network import (
    RoadNetwork,
    distance,
)

PDOK_URL = "https://api.pdok.nl/bzk/locatieserver/search/v3_1/free"
HEADERS = {"User-Agent": "ha-commute-fuel build script"}

# Average driving speeds in km/h where OpenStreetMap has no limit.
MAIN_SPEEDS = {
    "motorway": 100,
    "motorway_link": 60,
    "trunk": 80,
    "trunk_link": 50,
    "primary": 70,
    "primary_link": 50,
    "secondary": 60,
    "secondary_link": 45,
    "tertiary": 50,
    "tertiary_link": 40,
}
SMALL_SPEEDS = {
    "unclassified": 45,
    "residential": 30,
    "living_street": 15,
    "service": 15,
}
SPEEDS = MAIN_SPEEDS | SMALL_SPEEDS
# Traffic lights, junctions and corners keep people under the limit off the motorway.
FLOW = 0.8
CITY_FLOW = 0.65
CLOSED = {"no", "private", "agricultural", "forestry", "delivery"}
# A fuel station in OpenStreetMap this close to the postcode is the one we look for.
MATCH_METRES = 500
# Without an exact postcode: a pump of the chain may be this far from its neighbours.
ROUGH_METRES = 2500
# Car ferries: their speed, and the wait before one leaves in seconds.
FERRY_SPEED = 12 / 3.6
FERRY_WAIT = 300
QUAY_SPEED = 30 / 3.6
# A station placed by its postcode is at most this far from a road.
POSTCODE_METRES = 600
# Small roads this close to a station are read.
LOCAL_METRES = 1500
# Pieces of road are joined up to this length, so there is always a node near home.
MAX_PIECE = 500

type Place = tuple[float, float]
# To node, metres, seconds.
type Graph = dict[int, dict[int, tuple[float, float]]]
type Ferry = list[tuple[int, Place]]


def get_json(url: str) -> Any:
    """Read JSON from a URL."""
    with urlopen(Request(url, headers=HEADERS), timeout=60) as response:
        return json.load(response)


def find_postcode(postcode: str) -> list[float] | None:
    """Return the location of a postcode, or of one that starts with these digits."""
    query = {"q": postcode, "fq": "type:postcode", "rows": 1}
    query["fl"] = "centroide_ll,postcode"
    docs = get_json(f"{PDOK_URL}?{urlencode(query)}")["response"]["docs"]
    time.sleep(0.1)
    if not docs or not docs[0].get("postcode", "").startswith(postcode):
        return None
    lon, lat = re.findall(r"[\d.]+", docs[0]["centroide_ll"])
    return [float(lat), float(lon)]


def read_stations(cache: Path) -> dict[str, dict[str, Any]]:
    """Return the chains' stations with their postcode's location."""
    known = json.loads(cache.read_text()) if cache.exists() else {}
    stations = {}
    for item in get_json(FEED_URL)["items"]:
        if (
            item["kind"] == "pompprijs"
            and item["providerId"] in CHAINS
            and not item.get("country")
            and item.get("postcode")
        ):
            stations[station_id(item)] = {
                # What the pump may be called on the map: the chain, or the
                # brand on the sign that its name starts with ("BP Barendrecht").
                "brands": sorted(
                    {item["providerId"], (item["station"] or "").split(" ")[0].lower()}
                    - {""}
                    if item["providerId"] in SIGN_CHAINS
                    else {item["providerId"]}
                ),
                "words": (item["station"] or "").lower().split(),
                "postcode": item["postcode"].replace(" ", "").upper(),
            }
    for station in stations.values():
        postcode = station["postcode"]
        for query in (postcode, postcode[:4]):
            if query not in known:
                known[query] = find_postcode(query)
                cache.write_text(json.dumps(known))
            station["place"] = known[query]
            station["rough"] = query != postcode
            if station["place"]:
                break
    missing = [url for url, station in stations.items() if not station["place"]]
    for url in missing:
        print("no location for", url, stations.pop(url)["postcode"])
    return stations


def speed(tags: Any, highway: str) -> float:
    """Return a realistic speed in metres per second."""
    limit = re.match(r"\d+$", tags.get("maxspeed", ""))
    kmh = SPEEDS[highway]
    if limit:
        kmh = min(int(limit[0]), 100)
    if not highway.startswith("motorway") or highway.endswith("_link"):
        kmh *= CITY_FLOW if kmh <= 50 else FLOW
    return max(kmh, 5) / 3.6


def directions(tags: Any, highway: str) -> tuple[bool, bool]:
    """Return whether a road may be driven forward and backward."""
    oneway = tags.get("oneway", "")
    if oneway == "-1":
        return False, True
    if oneway in ("yes", "true", "1"):
        return True, False
    if oneway != "no" and (
        highway == "motorway" or tags.get("junction") in ("roundabout", "circular")
    ):
        return True, False
    return True, True


def closed(tags: Any) -> bool:
    """Return whether cars are kept out."""
    for key in ("motorcar", "motor_vehicle", "vehicle", "access"):
        if key in tags:
            return tags[key] in CLOSED
    return False


class LocalArea:
    """Quickly tells whether a place is near one of the stations."""

    def __init__(self, places: Iterable[Place]) -> None:
        """Put the stations in cells of about a kilometre."""
        self.cells: dict[tuple[int, int], list[Place]] = defaultdict(list)
        for lat, lon in places:
            for y in range(-2, 3):
                for x in range(-2, 3):
                    self.cells[int(lat * 100) + y, int(lon * 60) + x].append((lat, lon))

    def near(self, lat: float, lon: float) -> bool:
        """Return whether a station is within LOCAL_METRES."""
        cell = self.cells.get((int(lat * 100), int(lon * 60)), ())
        return any(distance(lat, lon, *place) < LOCAL_METRES for place in cell)


def read_pumps(source: Path) -> tuple[list[tuple[Place, str]], list[Ferry]]:
    """Return the fuel stations with their names, and the car ferries."""
    import osmium

    pumps: list[tuple[Place, str]] = []
    ferries: list[Ferry] = []
    wanted = osmium.filter.TagFilter(("amenity", "fuel"), ("route", "ferry"))
    for thing in osmium.FileProcessor(str(source)).with_locations().with_filter(wanted):
        tags = thing.tags
        if thing.is_node():
            nodes = [(thing.id, (thing.lat, thing.lon))]
        elif thing.is_way():
            nodes = road_nodes(thing)
        else:
            continue
        if tags.get("amenity") == "fuel" and nodes:
            label = " ".join(tags.get(key, "") for key in ("brand", "name", "operator"))
            middle = (
                sum(place[0] for _, place in nodes) / len(nodes),
                sum(place[1] for _, place in nodes) / len(nodes),
            )
            pumps.append((middle, label.lower()))
        elif tags.get("motorcar", tags.get("motor_vehicle")) == "yes" and nodes:
            ferries.append(nodes)
    return pumps, ferries


def road_nodes(way: Any) -> Ferry:
    """Return a way's nodes with their places."""
    return [
        (n.ref, (n.location.lat, n.location.lon))
        for n in way.nodes
        if n.location.valid()
    ]


def read_roads(
    source: Path, area: LocalArea
) -> tuple[Graph, Graph, dict[int, Place], set[int]]:
    """Return main roads, small roads, node places and off-motorway nodes."""
    import osmium

    main: Graph = defaultdict(dict)
    small: Graph = defaultdict(dict)
    places: dict[int, Place] = {}
    quiet: set[int] = set()
    wanted = osmium.filter.TagFilter(*(("highway", kind) for kind in SPEEDS))
    for way in osmium.FileProcessor(str(source)).with_locations().with_filter(wanted):
        tags = way.tags
        if not way.is_way() or closed(tags):
            continue
        highway = tags["highway"]
        nodes = road_nodes(way)
        is_main = highway in MAIN_SPEEDS
        if not is_main and not any(area.near(*place) for _, place in nodes):
            continue
        graph = main if is_main else small
        forward, backward = directions(tags, highway)
        pace = speed(tags, highway)
        for (a, place_a), (b, place_b) in itertools.pairwise(nodes):
            metres = distance(*place_a, *place_b)
            step = (metres, metres / pace)
            places[a], places[b] = place_a, place_b
            if forward and a != b:
                graph[a][b] = min(graph[a].get(b, step), step, key=lambda s: s[1])
            if backward and a != b:
                graph[b][a] = min(graph[b].get(a, step), step, key=lambda s: s[1])
        if not highway.startswith(("motorway", "trunk")):
            quiet.update(node for node, _ in nodes)
    return main, small, places, quiet


def reversed_graph(graph: Graph) -> Graph:
    """Return the graph with every edge turned around."""
    result: Graph = defaultdict(dict)
    for a, edges in graph.items():
        for b, step in edges.items():
            result[b][a] = step
    return result


def largest_component(graph: Graph) -> set[int]:
    """Return the largest set of nodes that can all reach each other."""

    def reach(start: int, edges: Graph) -> set[int]:
        seen, stack = {start}, [start]
        while stack:
            for other in edges.get(stack.pop(), ()):
                if other not in seen:
                    seen.add(other)
                    stack.append(other)
        return seen

    back = reversed_graph(graph)
    best: set[int] = set()
    left = set(graph)
    while len(left) > len(best):
        start = next(iter(left))
        component = reach(start, graph) & reach(start, back)
        left -= component
        if len(component) > len(best):
            best = component
    return best


def paths_to_main(
    start: int, small: Graph, main: set[int]
) -> list[list[tuple[int, int, tuple[float, float]]]]:
    """Return the fastest path from a station to each main road junction around it."""
    done: set[int] = set()
    came: dict[int, tuple[int, tuple[float, float]]] = {}
    best = {start: 0.0}
    queue = [(0.0, start)]
    paths = []
    while queue:
        seconds, node = heappop(queue)
        if node in done:
            continue
        done.add(node)
        if node in main:
            path, at = [], node
            while at != start:
                before, step = came[at]
                path.append((before, at, step))
                at = before
            paths.append(path)
            # From here on the main road graph takes over.
            continue
        for other, step in small.get(node, {}).items():
            reached = seconds + step[1]
            if reached < best.get(other, float("inf")):
                best[other] = reached
                came[other] = (node, step)
                heappush(queue, (reached, other))
    return paths


def locate(
    station: dict[str, Any], pumps: list[tuple[Place, str]]
) -> tuple[Place, bool]:
    """Return a station's place: the pump on the map, or else its postcode."""
    place = station["place"]
    reach = ROUGH_METRES if station.get("rough") else MATCH_METRES
    near = []
    for pump, label in pumps:
        metres = distance(*place, *pump)
        if metres <= reach and any(brand in label for brand in station["brands"]):
            # Two pumps can share a postcode, on either side of a motorway.
            same = sum(word in label for word in set(station["words"]))
            near.append((-same, metres, pump))
    if near:
        return min(near)[2], True
    return tuple(place), False


def connect(
    node: int, small: Graph, small_back: Graph, main: set[int]
) -> list[tuple[int, int, tuple[float, float]]] | None:
    """Return the edges from a place to the main roads and back; None without both."""
    away = paths_to_main(node, small, main)
    towards = paths_to_main(node, small_back, main)
    if not away or not towards:
        return None
    return [edge for path in away for edge in path] + [
        (a, b, step) for path in towards for b, a, step in path
    ]


def add_ferries(
    ferries: list[Ferry], main: Graph, small: Graph, places: dict[int, Place]
) -> None:
    """Put the car ferries, and the roads to their quays, among the main roads."""
    small_back = reversed_graph(small)
    roads = set(main)
    for ferry in ferries:
        steps = [
            (a, b, distance(*place_a, *place_b))
            for (a, place_a), (b, place_b) in itertools.pairwise(ferry)
        ]
        total = sum(metres for _, _, metres in steps)
        if not total:
            continue
        pace = total / (total / FERRY_SPEED + FERRY_WAIT)
        places.update(ferry)
        for a, b, metres in steps:
            main[a][b] = main[b][a] = (metres, metres / pace)
        for node in (ferry[0][0], ferry[-1][0]):
            away = paths_to_main(node, small, roads)
            towards = paths_to_main(node, small_back, roads)
            # The lanes to a boat aren't always on the map in both directions: then
            # the main roads around the quay lead straight to it.
            if not away or not towards:
                around = sorted(
                    (distance(*places[node], *places[road]), road)
                    for road in roads
                    if abs(places[node][0] - places[road][0]) < 0.02
                )[:200]
                for metres, road in around:
                    step = (metres * 1.3, metres * 1.3 / QUAY_SPEED)
                    if metres <= LOCAL_METRES and not away:
                        main[node][road] = step
                    if metres <= LOCAL_METRES and not towards:
                        main[road][node] = step
            for a, b, step in itertools.chain.from_iterable(away):
                main[a][b] = step
            for b, a, step in itertools.chain.from_iterable(towards):
                main[a][b] = step


def join_pieces(graph: Graph, keep: set[int]) -> Graph:
    """Drop the nodes that only bend a road, keeping one at least every MAX_PIECE."""
    back = reversed_graph(graph)
    for node in list(graph):
        if node in keep:
            continue
        before, after = back.get(node, {}), graph.get(node, {})
        around = set(before) | set(after)
        if len(around) != 2:
            continue
        a, b = around
        two_way = len(before) == 2 and len(after) == 2
        one_way = len(before) == 1 and len(after) == 1 and set(before) != set(after)
        if not (two_way or one_way):
            continue
        pairs = [(a, b), (b, a)] if two_way else [(next(iter(before)), *after)]
        joined = {
            (x, y): (before[x][0] + after[y][0], before[x][1] + after[y][1])
            for x, y in pairs
        }
        if any(step[0] > MAX_PIECE for step in joined.values()):
            continue
        # Two different roads between the same junctions: leave this one alone.
        if any(y in graph[x] for x, y in joined):
            continue
        for x in before:
            del graph[x][node]
        for y in after:
            del back[y][node]
        graph.pop(node, None)
        back.pop(node, None)
        for (x, y), step in joined.items():
            graph[x][y] = step
            back[y][x] = step
    return graph


def build(source: Path, stations: dict[str, dict[str, Any]], day: str) -> RoadNetwork:
    """Make the network from an extract and the stations."""
    pumps, ferries = read_pumps(source)
    exact = 0
    for url, station in list(stations.items()):
        station["place"], matched = locate(station, pumps)
        exact += matched
        if station.get("rough") and not matched:
            print("no location for", url)
            del stations[url]
    area = LocalArea(
        [station["place"] for station in stations.values()]
        + [ferry[end][1] for ferry in ferries for end in (0, -1)]
    )
    main, small, places, quiet = read_roads(source, area)
    print(f"{len(main)} main road nodes, {len(small)} small road nodes near stations")

    add_ferries(ferries, main, small, places)
    connected = largest_component(main)
    graph: Graph = defaultdict(dict)
    for a in connected:
        graph[a] = {b: step for b, step in main[a].items() if b in connected}
    # What is left, such as the slip roads of a motorway services, leads to stations.
    for a, edges in main.items():
        for b, step in edges.items():
            if a not in connected or b not in connected:
                small[a][b] = step
    small_back = reversed_graph(small)

    # Every node with a small road, by cell, to find the one at the pump.
    cells: dict[tuple[int, int], list[int]] = defaultdict(list)
    for node in set(small) | set(small_back):
        lat, lon = places[node]
        cells[int(lat * 200), int(lon * 120)].append(node)

    info: dict[str, dict[str, Any]] = {}
    for url, station in stations.items():
        place = station["place"]
        y, x = int(place[0] * 200), int(place[1] * 120)
        near = sorted(
            (distance(*place, *places[node]), node)
            for dy in (-1, 0, 1)
            for dx in (-1, 0, 1)
            for node in cells.get((y + dy, x + dx), ())
        )
        # The nearest node can be on a closed-off bit; try some more.
        for metres, node in near[:40]:
            if metres > 400:
                continue
            edges = connect(node, small, small_back, connected)
            if edges is not None:
                break
        else:
            print("not connected:", url)
            continue
        for a, b, step in edges:
            graph[a][b] = step
        info[url] = {
            "osm": node,
            "lat": round(place[0], 5),
            "lon": round(place[1], 5),
        }
    print(f"{len(info)} stations on the map, {exact} at their own pump")

    graph = join_pieces(graph, {station["osm"] for station in info.values()})
    nodes = sorted(
        set(graph) | {b for edges in graph.values() for b in edges},
        # Neighbours together: that packs better.
        key=lambda n: (int(places[n][0] * 50), places[n][1], n),
    )
    index = {node: i for i, node in enumerate(nodes)}
    columns = tuple(array("i") for _ in range(4))
    for a in nodes:
        for b, (metres, seconds) in graph.get(a, {}).items():
            row = (index[a], index[b], round(metres), max(1, round(seconds * 10)))
            for column, value in zip(columns, row, strict=True):
                column.append(value)
    for station in info.values():
        station["node"] = index[station.pop("osm")]
    print(f"{len(nodes)} nodes and {len(columns[0])} edges")
    return RoadNetwork(
        array("i", [round(places[n][0] * 1e5) for n in nodes]),
        array("i", [round(places[n][1] * 1e5) for n in nodes]),
        array("i", [int(n in quiet) for n in nodes]),
        columns,
        {
            "version": day,
            "source": "© OpenStreetMap contributors, ODbL 1.0",
            "stations": info,
        },
    )


def add_stations(network: RoadNetwork, stations: dict[str, dict[str, Any]]) -> None:
    """Put new stations on an existing network by their postcode.

    Less exact than a build, but it needs no extract: against stations whose place
    is known, the detour differs 0.14 km (median). Stations along a motorway wait
    for a build, as their postcode doesn't tell which side they are on.
    """
    taken = {station["node"] for station in network.stations.values()}
    cells: dict[tuple[int, int], list[int]] = defaultdict(list)
    spots = [
        (lat / 1e5, lon / 1e5)
        for lat, lon in zip(network.lats, network.lons, strict=True)
    ]
    for node, (lat, lon) in enumerate(spots):
        if node not in taken:
            cells[int(lat * 100), int(lon * 60)].append(node)
    added = 0
    for url, station in stations.items():
        if url in network.stations:
            continue
        if station["rough"]:
            print("no exact postcode:", url)
            continue
        place = station["place"]
        y, x = int(place[0] * 100), int(place[1] * 60)
        near = sorted(
            (distance(*place, *spots[node]), node)
            for dy in (-1, 0, 1)
            for dx in (-1, 0, 1)
            for node in cells.get((y + dy, x + dx), ())
        )
        quiet = [
            (metres, node)
            for metres, node in near
            if network.snappable[node] and metres <= POSTCODE_METRES
        ][:3]
        if not quiet or not network.snappable[near[0][1]]:
            print("along a motorway, or no road near:", url)
            continue
        new = len(network.lats)
        network.lats.append(round(place[0] * 1e5))
        network.lons.append(round(place[1] * 1e5))
        network.snappable.append(0)
        for metres, node in quiet:
            length = metres * 1.3
            for a, b in ((new, node), (node, new)):
                row = (a, b, round(length), max(1, round(length / QUAY_SPEED * 10)))
                for column, value in zip(network.edges, row, strict=True):
                    column.append(value)
        network.stations[url] = {
            "node": new,
            "lat": round(place[0], 5),
            "lon": round(place[1], 5),
            "by_postcode": True,
        }
        added += 1
    print(f"{added} stations added, {len(network.stations)} in total")


def main() -> None:
    """Run the build."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "extract", type=Path, nargs="?", help="leave out to only add new stations"
    )
    parser.add_argument("--output", type=Path, default=ROADS_FILE)
    parser.add_argument("--cache", type=Path, default=Path(".build/postcodes.json"))
    args = parser.parse_args()
    args.cache.parent.mkdir(parents=True, exist_ok=True)
    stations = read_stations(args.cache)
    print(f"{len(stations)} stations with a location")
    if args.extract is None:
        network = RoadNetwork.load(args.output)
        add_stations(network, stations)
        network.save(args.output)
        return
    day = date.fromtimestamp(args.extract.stat().st_mtime).isoformat()
    started = datetime.now(UTC)
    build(args.extract, stations, day).save(args.output)
    print(f"{args.output}: {args.output.stat().st_size / 1e6:.1f} MB")
    print("took", datetime.now(UTC) - started)


if __name__ == "__main__":
    main()
