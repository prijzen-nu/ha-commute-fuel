# Licence of the road data

`roads.bin` in this folder is not covered by the MIT licence of the code.

It contains information from [OpenStreetMap](https://www.openstreetmap.org/copyright),
© OpenStreetMap contributors, and is made available under the
[Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/). If you
publish an adapted version of this database, you must offer it under the same licence.

It was made from Geofabrik's extract of the Netherlands with `tools/build_network.py`
in this repository, which documents every change: main roads only, joined between
junctions, with the way from each fuel station to those roads. Newer stations are placed
by their postcode, with a straight line to the nearest road. Postcode locations come
from the Locatieserver of [PDOK](https://www.pdok.nl/) (Kadaster).

Found a mistake in the map? [Fix it in OpenStreetMap](https://www.openstreetmap.org/fixthemap).
