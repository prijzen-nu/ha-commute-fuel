"""The Dutch main road network, and the detour to every fuel station on a commute.

Plain Python without Home Assistant imports: tools/build_network.py writes the file
that is read here. All routing happens on this machine; no address leaves it.
"""

from array import array
from dataclasses import dataclass
import gzip
from heapq import heappop, heappush
import json
from math import cos, hypot, radians
from pathlib import Path
import struct
import sys

MAGIC = b"PCFROAD1"
METRES_PER_DEGREE = 111_320
# Home and work can be this far from a main road.
MAX_SNAP_METRES = 5_000
# From the door to the first main road: a bit longer than the crow flies, at 30 km/h.
ACCESS_FACTOR = 1.3
ACCESS_SPEED = 30 / 3.6
# How much longer than the direct trip a detour may take before it is not looked at.
MAX_EXTRA_SECONDS = 2_700


class OutsideNetworkError(Exception):
    """A location is not near a road in the network."""


class NoRouteError(Exception):
    """There is no route between the two locations."""


@dataclass(frozen=True, slots=True)
class Detour:
    """What a stop at a station adds to the commute."""

    metres: int
    seconds: int
    # True when this is on the way back from work.
    returning: bool
    latitude: float
    longitude: float


def distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return the distance in metres (flat earth, fine at this scale)."""
    x = (lon2 - lon1) * cos(radians((lat1 + lat2) / 2))
    return hypot(x, lat2 - lat1) * METRES_PER_DEGREE


def _pack(values: array) -> bytes:
    if sys.byteorder == "big":
        values = array(values.typecode, values)
        values.byteswap()
    return values.tobytes()


def _unpack(data: bytes) -> array:
    values = array("i")
    values.frombytes(data)
    if sys.byteorder == "big":
        values.byteswap()
    return values


class RoadNetwork:
    """A directed road graph with fuel stations on some of its nodes."""

    def __init__(
        self,
        lats: array,
        lons: array,
        snappable: array,
        edges: tuple[array, array, array, array],
        meta: dict,
    ) -> None:
        """Initialize from node arrays (1e-5 degrees) and from/to/metres/deciseconds."""
        self.lats = lats
        self.lons = lons
        # 1 for nodes a trip may start or end at: not those on a motorway.
        self.snappable = snappable
        self.edges = edges
        self.meta = meta
        self.stations: dict[str, dict] = meta["stations"]
        self.version: str = meta["version"]
        self._out: tuple[array, array] | None = None
        self._in: tuple[array, array] | None = None

    @classmethod
    def load(cls, path: Path) -> RoadNetwork:
        """Read the network from its file."""
        raw = gzip.decompress(path.read_bytes())
        if raw[:8] != MAGIC:
            raise ValueError(f"{path} is not a road network")
        meta_size, nodes, edges = struct.unpack("<III", raw[8:20])
        offset = 20 + meta_size
        meta = json.loads(raw[20:offset])
        columns = []
        for count in (nodes, nodes, nodes, edges, edges, edges, edges):
            columns.append(_unpack(raw[offset : offset + 4 * count]))
            offset += 4 * count
        return cls(columns[0], columns[1], columns[2], tuple(columns[3:]), meta)

    def save(self, path: Path) -> None:
        """Write the network to its file."""
        meta = json.dumps(self.meta, ensure_ascii=False, sort_keys=True).encode()
        header = struct.pack("<III", len(meta), len(self.lats), len(self.edges[0]))
        columns = (self.lats, self.lons, self.snappable, *self.edges)
        body = b"".join(_pack(column) for column in columns)
        path.write_bytes(
            gzip.compress(MAGIC + header + meta + body, compresslevel=9, mtime=0)
        )

    def _adjacency(self, reverse: bool) -> tuple[array, array]:
        """Return the edges leaving (or, reversed, entering) each node."""
        cached = self._in if reverse else self._out
        if cached is not None:
            return cached
        origin = self.edges[1 if reverse else 0]
        starts = array("i", bytes(4 * (len(self.lats) + 1)))
        for node in origin:
            starts[node + 1] += 1
        for node in range(len(self.lats)):
            starts[node + 1] += starts[node]
        position = array("i", starts)
        order = array("i", bytes(4 * len(origin)))
        for edge, node in enumerate(origin):
            order[position[node]] = edge
            position[node] += 1
        result = (starts, order)
        if reverse:
            self._in = result
        else:
            self._out = result
        return result

    def snap(self, lat: float, lon: float) -> dict[int, tuple[float, float]]:
        """Return the nodes near a location with the (seconds, metres) to reach them."""
        window = MAX_SNAP_METRES / METRES_PER_DEGREE * 1e5
        south, north = lat * 1e5 - window, lat * 1e5 + window
        window /= cos(radians(lat))
        west, east = lon * 1e5 - window, lon * 1e5 + window
        near = []
        for node, node_lat in enumerate(self.lats):
            if (
                south <= node_lat <= north
                and west <= self.lons[node] <= east
                and self.snappable[node]
            ):
                metres = distance(lat, lon, node_lat / 1e5, self.lons[node] / 1e5)
                if metres <= MAX_SNAP_METRES:
                    near.append((metres, node))
        if not near:
            raise OutsideNetworkError
        near.sort()
        limit = near[0][0] + 500
        return {
            node: (metres * ACCESS_FACTOR / ACCESS_SPEED, metres * ACCESS_FACTOR)
            for metres, node in near[:12]
            if metres <= limit
        }

    def _search(
        self,
        sources: dict[int, tuple[float, float]],
        reverse: bool,
        max_seconds: float,
        targets: dict[int, tuple[float, float]] | None = None,
    ) -> tuple[dict[int, tuple[float, float]], tuple[float, float] | None]:
        """Dijkstra on time; returns (seconds, metres) per node, and to the targets.

        With targets it goes on until MAX_EXTRA_SECONDS past the best one.
        """
        starts, order = self._adjacency(reverse)
        ends = self.edges[0 if reverse else 1]
        lengths, times = self.edges[2], self.edges[3]
        done: dict[int, tuple[float, float]] = {}
        best: dict[int, float] = {}
        arrival: tuple[float, float] | None = None
        queue: list[tuple[float, float, int]] = []
        for node, (seconds, metres) in sources.items():
            best[node] = seconds
            heappush(queue, (seconds, metres, node))
        while queue:
            seconds, metres, node = heappop(queue)
            if seconds > max_seconds:
                break
            if node in done:
                continue
            done[node] = (seconds, metres)
            if targets and node in targets:
                end_seconds, end_metres = targets[node]
                total = (seconds + end_seconds, metres + end_metres)
                if arrival is None or total < arrival:
                    arrival = total
                    max_seconds = min(max_seconds, total[0] + MAX_EXTRA_SECONDS)
            for index in range(starts[node], starts[node + 1]):
                edge = order[index]
                other = ends[edge]
                if other in done:
                    continue
                reached = seconds + times[edge] / 10
                if reached < best.get(other, float("inf")):
                    best[other] = reached
                    heappush(queue, (reached, metres + lengths[edge], other))
        return done, arrival

    def commute(
        self,
        home: tuple[float, float],
        work: tuple[float, float],
        return_trip: bool,
    ) -> tuple[dict[str, Detour], int, int]:
        """Return each reachable station's smallest detour, and the trip's metres and seconds."""
        ends = (self.snap(*home), self.snap(*work))
        detours: dict[str, Detour] = {}
        trip: tuple[float, float] | None = None
        for returning in (False, True) if return_trip else (False,):
            start, finish = reversed(ends) if returning else ends
            there, direct = self._search(start, False, float("inf"), finish)
            if direct is None:
                raise NoRouteError
            trip = trip or direct
            onward, _ = self._search(finish, True, direct[0] + MAX_EXTRA_SECONDS)
            for station, info in self.stations.items():
                node = info["node"]
                if node not in there or node not in onward:
                    continue
                seconds = there[node][0] + onward[node][0] - direct[0]
                if seconds > MAX_EXTRA_SECONDS:
                    continue
                # The fastest way past a station can be slower but shorter.
                metres = max(0, there[node][1] + onward[node][1] - direct[1])
                known = detours.get(station)
                if known is None or (seconds, metres) < (known.seconds, known.metres):
                    detours[station] = Detour(
                        round(metres),
                        max(0, round(seconds)),
                        returning,
                        info["lat"],
                        info["lon"],
                    )
        assert trip is not None
        return detours, round(trip[1]), round(trip[0])
