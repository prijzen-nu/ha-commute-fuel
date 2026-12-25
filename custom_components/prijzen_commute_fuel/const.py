"""Constants for Prijzen.nu Commute Fuel."""

from datetime import timedelta
from pathlib import Path

DOMAIN = "prijzen_commute_fuel"

CONF_HOME = "home"
CONF_WORK = "work"
CONF_FUEL = "fuel"
CONF_MAX_DETOUR = "max_detour"
CONF_LITRES = "litres"
CONF_CONSUMPTION = "consumption"
CONF_RETURN_TRIP = "return_trip"

FUELS = ["euro95", "diesel", "lpg", "sp98"]

DEFAULT_MAX_DETOUR = 5.0
DEFAULT_LITRES = 40
DEFAULT_CONSUMPTION = 6.5

FEED_URL = "https://www.prijzen.nu/api/deals/fuel"
SITE_URL = "https://www.prijzen.nu/brandstofprijzen"
ATTRIBUTION = "Prices: Prijzen.nu. National average: CBS (CC BY 4.0). Road data © OpenStreetMap contributors (ODbL)"

# The chains whose pump prices are used. To add one: put its Prijzen.nu source id
# here and rebuild the road data, so its stations get a place on the map.
CHAINS = frozenset({"argos", "haan", "tango", "tinq"})

# Prijzen.nu refreshes its prices once a day.
UPDATE_INTERVAL = timedelta(hours=4)
# A price older than this is left out.
MAX_PRICE_AGE = timedelta(days=14)
# Up to this many metres extra, a station counts as being on the route.
ON_ROUTE_METRES = 500
ON_ROUTE_SECONDS = 120
# A detour may take this many seconds per kilometre you are willing to drive extra
# (20 km/h): a way that is hardly longer but much slower is a detour as well.
DETOUR_SECONDS_PER_KM = 180
# Prices are read once a day and most move by about a cent in between, so a smaller
# difference per litre is no reason to detour.
PRICE_MARGIN = 0.01

DATA_DIR = Path(__file__).parent / "data"
ROADS_FILE = DATA_DIR / "roads.bin"
