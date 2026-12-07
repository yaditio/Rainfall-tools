"""Offline city catalog from GeoNames (https://www.geonames.org/), CC BY 4.0.

Unmodified dumps: https://download.geonames.org/export/dump/
License: https://creativecommons.org/licenses/by/4.0/
"""

from dataclasses import dataclass
from functools import lru_cache
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile

_DATA = Path(__file__).parent


@dataclass(frozen=True)
class City:
    id: str
    name: str
    country_code: str
    region: str
    latitude: float
    longitude: float
    timezone: str
    admin1_code: str = ""


@dataclass(frozen=True)
class CityCatalog:
    countries: tuple[tuple[str, str], ...]
    _cities: dict[str, tuple[City, ...]]

    def cities(self, country_code: str) -> tuple[City, ...]:
        return self._cities.get(country_code.upper(), ())


def _rows(filename):
    with (_DATA / filename).open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip() and not line.startswith("#"):
                yield line.rstrip("\r\n").split("\t")


@lru_cache(maxsize=1)
def load_city_catalog() -> CityCatalog:
    """Return (country code, name) pairs and cities indexed by country code."""
    countries = {row[0]: row[4] for row in _rows("countryInfo.txt")}
    regions = {row[0]: row[1] for filename in ("admin1CodesASCII.txt", "admin2Codes.txt")
               for row in _rows(filename)}
    cities: dict[str, list[City]] = {}
    with ZipFile(_DATA / "cities500.zip") as archive:
        with TextIOWrapper(archive.open("cities500.txt"), encoding="utf-8") as stream:
            for line in stream:
                row = line.rstrip("\r\n").split("\t")
                country = row[8]
                admin1 = f"{country}.{row[10]}"
                admin2 = f"{admin1}.{row[11]}"
                region = ", ".join(dict.fromkeys(regions[key] for key in (admin2, admin1) if key in regions))
                city = City(row[0], row[1], country, region, float(row[4]), float(row[5]), row[17], row[10])
                cities.setdefault(country, []).append(city)
    return CityCatalog(
        tuple(sorted(((code, countries.get(code, code)) for code in cities), key=lambda pair: pair[1].casefold())),
        {code: tuple(sorted(entries, key=lambda city: (city.name.casefold(), city.region.casefold(), city.id)))
         for code, entries in cities.items()},
    )
