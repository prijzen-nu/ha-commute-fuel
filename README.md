# Prijzen.nu Commute Fuel

A Home Assistant integration for the Netherlands that finds the cheapest place to fill
up **on your way to work**. Put home and work on the map, choose your fuel and how far
you want to detour, and see which station is the best choice and what the detour saves.

Prices come from [Prijzen.nu](https://www.prijzen.nu/brandstofprijzen).
Setup is done by clicking: no YAML, no account and no API key.

> **Early version.** This is new and has had little use on real commutes yet. If the station
> or the detour looks wrong for a route you know, please
> [tell us](https://github.com/prijzen-nu/ha-commute-fuel/issues), but leave out your
> address.

*[Nederlands](#nederlands) staat onderaan.*

## What you get

Each commute is a device with five sensors:

| Sensor | Shows |
| --- | --- |
| Best station | The station where a fill-up costs least, counting the fuel for the detour. Its attributes hold the place, price date, direction (to work or to home), coordinates for a map card, a link, and up to four alternatives. |
| Best station price | Its price per litre |
| Detour | The extra kilometres |
| Detour saving | What it saves on one fill-up compared with the cheapest station on your route (at most 500 m extra). When there is none, it compares with the station that is least out of the way. Its attributes name that station. |
| Saving compared with national average | The same, compared with the average pump price from Statistics Netherlands (CBS) |

Both savings already have the fuel burnt on the detour taken off.

You choose how far a detour may go (5 km), how long it may take (5 minutes) and what it has
to save on a fill-up (€1). A cheaper station that doesn't meet all three isn't advised; then
you see the station that is least out of the way.

## Which stations

The stations with a price on Prijzen.nu, more than 1,100: **Tango**, **TinQ**, **Argos**,
**Fieten Olie**, **De Haan** and **Van Staveren** (which also run some bp, Esso and Shell
stations), **SuperTank** and **Fuel Up**. Most other chains do not publish a price per
station, so a cheaper station of another chain can be missing.

About 1 in 7 of these stations sells **LPG**, so allow a larger detour for it. When no
station has your fuel within the maximum detour, the sensors are empty and a message under
Settings > Repairs names the closest one.

Prices are read a few times a day, and most move by about a cent from day to day. The
station's attributes show the date of its price. A difference under 1 cent per litre is
never a reason to send you on a detour, and the price at the pump counts.

## Your privacy

Home and work stay in Home Assistant. The route is worked out on your own machine, with
a road map that is part of this integration.

| Goes to | What | When |
| --- | --- | --- |
| Prijzen.nu | A request for the general price list, the same for every user. No location, route or fuel. As with any website, it sees your IP address. | Every 4 hours |
| [PDOK](https://www.pdok.nl), the address service of the Dutch government | An address, if you type one below the map. Only its place on the map is kept. | Once, when you set up or change the commute |

There is no routing service, no analytics, and nothing about you is stored outside Home
Assistant. The map you drag the pins on is Home Assistant's own. It loads map images of the
area you look at from Home Assistant's map provider, like every map card does, and an
address you type in the search box on the map goes to OpenStreetMap. Drag the pins and no
address is sent at all. The links to station pages only open when you click them.

Diagnostics leave out your locations and the stations near them.

## Installation

1. In the Marketplace of Home Assistant (HACS before 2026.11), add
   `https://github.com/prijzen-nu/ha-commute-fuel` as a custom repository of the type
   *Integration*, and download it.
2. Restart Home Assistant.
3. Go to **Settings > Devices & services > Add integration** and choose
   **Prijzen.nu Commute Fuel**.
4. Drag the pins to home and work, and choose your fuel and maximum detour.

To move home or work later, choose **Reconfigure** in the menu of the commute. The gear
changes the fuel, detour, litres and consumption. Add the integration again for a second
commute.

## How the detour is calculated

The integration compares the fastest route from home to work with the fastest route that
passes the station, and does the same for the way back. Car ferries are included. It uses roads down to the
Dutch *tertiary* class plus each station's own access roads. It does not know about
traffic, roadworks or forbidden turns, so your navigation can show a slightly different
distance.

New stations appear after an update of the integration, because their place on the road
map is part of it.

## Development

```bash
uv venv --python 3.14 .venv
uv pip install -p .venv pytest-homeassistant-custom-component osmium ruff
uv pip install -p .venv habluetooth -c .venv/lib/python3.14/site-packages/homeassistant/package_constraints.txt
.venv/bin/python -m pytest
```

To refresh the road map and the stations, download the Netherlands from
[Geofabrik](https://download.geofabrik.de/europe/netherlands.html) (1.4 GB) and run:

```bash
.venv/bin/python tools/build_network.py netherlands-latest.osm.pbf
```

Without a file name it only adds new stations to the existing road map, placed by their
postcode. That is a little less exact, and leaves out new stations along motorways.

## Licence

The code is under the [MIT licence](LICENSE). The road map is © OpenStreetMap
contributors, under the [ODbL](custom_components/prijzen_commute_fuel/data/LICENSE.md).

---

## Nederlands

Deze integratie voor Home Assistant zoekt het voordeligste tankstation **op je route naar
het werk**. Zet thuis en werk op de kaart, kies je brandstof en hoe ver je wilt omrijden,
en je ziet welk tankstation de beste keuze is en wat de omweg oplevert.

- **Instellen door te klikken:** geen YAML, geen account, geen API-sleutel.
- **Eerlijk gerekend:** de brandstof voor de omweg gaat van de besparing af.
- **Privé:** thuis en werk blijven in Home Assistant. De route wordt op je eigen apparaat
  berekend. Prijzen.nu krijgt alleen de vraag om de algemene prijslijst, voor iedereen
  hetzelfde. Typ je een adres onder de kaart, dan wordt dat opgezocht bij PDOK, de
  adressendienst van de overheid. Het zoekveld op de kaart zelf gebruikt OpenStreetMap.
  Sleep je de spelden, dan gaat er geen adres weg.
- **Tankstations:** Tango, TinQ, Argos, Fieten Olie, De Haan en Van Staveren (ook enkele
  stations van bp, Esso en Shell), SuperTank en Fuel Up, samen ruim 1100. De meeste andere ketens
  publiceren geen prijs per station. De prijzen worden een paar keer per dag gelezen; de prijs
  aan de pomp geldt.
- **Alleen een omweg die loont:** je kiest hoe ver (5 km) en hoe lang (5 minuten) je wilt
  omrijden en wat dat minstens moet schelen (€ 1). Anders zie je het tankstation dat het minst
  om is.
- **LPG:** ongeveer 1 op de 7 tankstations verkoopt het, dus sta een grotere omweg toe. Is er
  niets binnen je maximale omweg, dan noemt een melding bij Reparaties het dichtstbijzijnde.

Dit is een vroege versie, die nog weinig op echte routes is gebruikt. Klopt er iets niet?
[Meld het hier](https://github.com/prijzen-nu/ha-commute-fuel/issues), zonder je adres.

De prijzen komen van [Prijzen.nu](https://www.prijzen.nu/brandstofprijzen).
