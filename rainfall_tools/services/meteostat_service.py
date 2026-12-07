"""Meteostat historical rainfall service.

This module talks to the Meteostat *bulk data* endpoints and converts the
responses into plain Python values. It is deliberately free of QGIS and Qt
imports so that it can be unit tested without a running QGIS application, and
so that it can be executed from a background thread.

API reference: https://dev.meteostat.net/

Design notes
------------
* The HTTP session is injectable so tests never touch the network.
* Transient failures (connection errors, timeouts, HTTP 5xx) are retried with
  a short backoff. Client errors (HTTP 4xx) are not retried because repeating
  the request cannot succeed. The one exception is HTTP 404 on a per-year bulk
  file, which simply means that the station has no data for that year.
* The bulk files are per station and per year. Each requested year is fetched
  separately, so a multi-year download makes several requests.
* Meteostat reports local wall-clock timestamps. They are converted to UTC
  using the station's IANA timezone so that the rest of the plugin only ever
  deals with UTC.
* Missing values stay ``None``. They are never coerced to ``0.0``.
"""

from __future__ import annotations

import csv
import datetime as _dt
import gzip
import io
import sqlite3
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import requests
from zoneinfo import ZoneInfo

from ..core.rainfall_model import ObservationInterval, RainfallError

#: Root of the Meteostat bulk data CDN.
BULK_ENDPOINT = "https://data.meteostat.net"

#: SQLite database with one row per weather station.
STATIONS_DB_URL = f"{BULK_ENDPOINT}/stations.db"

#: Station metadata JSON, one file per station.
STATION_META_URL = f"{BULK_ENDPOINT}/stations/{{station_id}}.json"

#: Per-station per-year bulk CSV, gzipped.
BULK_CSV_URL = f"{BULK_ENDPOINT}/{{kind}}/{{year}}/{{station_id}}.csv.gz"

#: Supported intervals and the bulk directory that serves them.
_KIND_BY_INTERVAL: dict[str, str] = {
    "daily": "daily",
    "hourly": "hourly",
}

#: Column holding the rainfall total, and the unit Meteostat reports.
_VARIABLE = "prcp"
_UNIT = "mm"

DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_ATTEMPTS = 3
_RETRY_BACKOFF_SECONDS = 1.5

#: Maximum number of stations returned by :func:`city_stations`.
DEFAULT_STATION_LIMIT = 200

class MeteostatError(RainfallError):
    """Raised when a Meteostat request cannot be completed."""

@dataclass(frozen=True)
class StationInfo:
    """One weather station from the Meteostat station database.

    :param station_id: Meteostat station identifier, e.g. ``"10382"``.
    :param name: English station name, or the identifier when unnamed.
    :param latitude: Latitude in WGS84 degrees.
    :param longitude: Longitude in WGS84 degrees.
    :param timezone: IANA timezone name of the station.
    """

    station_id: str
    name: str
    latitude: float
    longitude: float
    timezone: str

@dataclass
class RainfallSeries:
    """Rainfall values returned by a single Meteostat request.

    :param timestamps: Timezone-aware UTC timestamps, in response order.
    :param values: Rainfall in millimetres, ``None`` where the source reported
        no value. Always the same length as :attr:`timestamps`.
    :param interval: Interval of the series.
    :param metadata: Provenance describing the request and the response.
    """

    timestamps: list[_dt.datetime] = field(default_factory=list)
    values: list[Optional[float]] = field(default_factory=list)
    interval: ObservationInterval = ObservationInterval.DAILY
    metadata: dict[str, Any] = field(default_factory=dict)

    def __len__(self) -> int:
        return len(self.timestamps)

    @property
    def missing_count(self) -> int:
        """Number of timestamps without a rainfall value."""
        return sum(1 for value in self.values if value is None)

# -- station lookup ------------------------------------------------------

def city_stations(
    country_code: str,
    admin1_code: str = "",
    limit: int = DEFAULT_STATION_LIMIT,
    *,
    session: Optional[requests.Session] = None,
    timeout: float = DEFAULT_TIMEOUT,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    cancel_check: Optional[Callable[[], bool]] = None,
    cache_dir: Optional[Path] = None,
) -> list[StationInfo]:
    """Return the stations of one country, optionally one admin1 region.

    The station database is a single SQLite file. It is downloaded once and
    cached on disk, so the first call is slow and later calls are local.

    :param country_code: ISO 3166-1 alpha-2 country code, e.g. ``"ID"``.
    :param admin1_code: GeoNames admin1 code of the selected city's region,
        e.g. ``"04"``. Empty means every station of the country. When the
        region has no stations, the whole country is returned instead,
        because GeoNames and Meteostat do not always use the same region
        codes.
    :param limit: Maximum number of stations to return.
    :raises MeteostatError: on invalid input, HTTP errors or a malformed
        station database.
    """
    code = str(country_code).strip().upper()
    if len(code) != 2 or not code.isalpha():
        raise MeteostatError(
            f"Invalid country code {country_code!r}; expected two letters"
        )
    if limit < 1:
        raise MeteostatError("Station limit must be at least 1")
    region = str(admin1_code or "").strip()

    database = _station_database(
        session=session,
        timeout=timeout,
        max_attempts=max_attempts,
        cancel_check=cancel_check,
        cache_dir=cache_dir,
    )

    query = (
        "SELECT s.id, n.name, s.latitude, s.longitude, s.timezone "
        "FROM stations AS s "
        "LEFT JOIN names AS n ON n.station = s.id AND n.language = 'en' "
        "WHERE s.country = ?"
    )
    try:
        connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
        try:
            rows = _fetch_station_rows(connection, query, code, region)
        finally:
            connection.close()
    except sqlite3.Error as exc:
        raise MeteostatError(
            f"Could not read the Meteostat station database: {exc}"
        ) from exc

    stations: list[StationInfo] = []
    for station_id, name, lat, lon, timezone in rows:
        if lat is None or lon is None:
            continue
        stations.append(
            StationInfo(
                station_id=str(station_id),
                name=str(name).strip() or str(station_id),
                latitude=float(lat),
                longitude=float(lon),
                timezone=str(timezone or "UTC"),
            )
        )
    stations.sort(key=lambda station: (station.name.casefold(), station.station_id))
    return stations[:limit]

def _fetch_station_rows(
    connection: sqlite3.Connection,
    query: str,
    code: str,
    region: str,
) -> list[tuple]:
    """Return station rows of the region, or of the whole country.

    GeoNames admin1 codes and Meteostat region codes do not always match,
    so an empty region result falls back to every station of the country.
    """
    if region:
        rows = connection.execute(query + " AND s.region = ?", (code, region)).fetchall()
        if rows:
            return rows
    return connection.execute(query, (code,)).fetchall()

def _station_database(
    *,
    session: Optional[requests.Session],
    timeout: float,
    max_attempts: int,
    cancel_check: Optional[Callable[[], bool]],
    cache_dir: Optional[Path],
) -> Path:
    """Return the path of the cached station database, downloading if needed."""
    directory = Path(cache_dir) if cache_dir else Path(tempfile.gettempdir())
    destination = directory / "meteostat_stations.db"
    if destination.exists() and destination.stat().st_size > 0:
        return destination

    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise MeteostatError(f"Cannot create folder {directory}: {exc}") from exc

    owns_session = session is None
    http = session or requests.Session()
    attempts = max(1, int(max_attempts))
    last_error = "unknown error"
    payload = b""
    try:
        for attempt in range(1, attempts + 1):
            if cancel_check is not None and cancel_check():
                raise MeteostatError("Download cancelled")
            try:
                response = http.get(
                    STATIONS_DB_URL,
                    timeout=(timeout, timeout * 4),
                    stream=True,
                )
                response.raise_for_status()
                chunks: list[bytes] = []
                for chunk in response.iter_content(chunk_size=1 << 20):
                    if cancel_check is not None and cancel_check():
                        raise MeteostatError("Download cancelled")
                    if chunk:
                        chunks.append(chunk)
                payload = b"".join(chunks)
                break
            except requests.RequestException as exc:
                last_error = f"network error: {exc}"
                if attempt < attempts:
                    _sleep_before_retry(attempt, cancel_check)
                    continue
                raise MeteostatError(
                    f"Could not download the Meteostat station database "
                    f"after {attempts} attempts ({last_error})"
                ) from exc
    finally:
        if owns_session:
            http.close()

    if not payload:
        raise MeteostatError("Meteostat returned an empty station database")

    temporary = destination.with_suffix(".part")
    try:
        temporary.write_bytes(payload)
        temporary.replace(destination)
    except OSError as exc:
        raise MeteostatError(
            f"Could not save the station database to {destination}: {exc}"
        ) from exc
    return destination

# -- bulk download -------------------------------------------------------

def fetch_meteostat_rainfall(
    station_id: str,
    start_date: _dt.date,
    end_date: _dt.date,
    interval: str = "daily",
    *,
    session: Optional[requests.Session] = None,
    timeout: float = DEFAULT_TIMEOUT,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> RainfallSeries:
    """Download historical rainfall for one Meteostat station.

    The station metadata JSON supplies the coordinates and the timezone used
    to convert the local bulk timestamps to UTC. Each year of the requested
    period is fetched as one gzipped CSV; years without data are skipped.

    :param station_id: Meteostat station identifier, e.g. ``"10382"``.
    :param start_date: First day of the requested period (inclusive).
    :param end_date: Last day of the requested period (inclusive).
    :param interval: ``"daily"`` or ``"hourly"``.
    :returns: A :class:`RainfallSeries` with UTC timestamps.
    :raises MeteostatError: on invalid input, HTTP errors, malformed
        responses, or when no data at all is available for the period.
    """
    station = str(station_id).strip()
    if not station:
        raise MeteostatError("Station identifier must not be empty")
    interval_key = str(interval).strip().lower()
    if interval_key not in _KIND_BY_INTERVAL:
        raise MeteostatError(
            f"Unsupported interval {interval!r}; expected 'daily' or 'hourly'"
        )
    if end_date < start_date:
        raise MeteostatError("End date must not be earlier than start date")

    meta = _fetch_station_meta(
        station,
        session=session,
        timeout=timeout,
        max_attempts=max_attempts,
        cancel_check=cancel_check,
    )
    timezone_name = str(meta.get("timezone") or "UTC")
    try:
        zone = ZoneInfo(timezone_name)
    except Exception as exc:  # noqa: BLE001 - bad tz name in the source data
        raise MeteostatError(
            f"Station {station} has an unknown timezone {timezone_name!r}"
        ) from exc

    kind = _KIND_BY_INTERVAL[interval_key]
    timestamps: list[_dt.datetime] = []
    values: list[Optional[float]] = []
    years = range(start_date.year, end_date.year + 1)
    for index, year in enumerate(years):
        if cancel_check is not None and cancel_check():
            raise MeteostatError("Download cancelled")
        rows = _fetch_bulk_year(
            station,
            year,
            kind,
            session=session,
            timeout=timeout,
            max_attempts=max_attempts,
            cancel_check=cancel_check,
        )
        for row in rows:
            moment = _row_to_utc(row, zone)
            if moment is None:
                continue
            if not _within_range(moment, start_date, end_date, zone):
                continue
            timestamps.append(moment)
            values.append(_coerce_value(row.get(_VARIABLE)))
        del rows

    if not timestamps:
        raise MeteostatError(
            f"Meteostat has no {interval_key} data for station {station} "
            f"between {start_date.isoformat()} and {end_date.isoformat()}"
        )

    metadata: dict[str, Any] = {
        "source": "meteostat",
        "api_endpoint": BULK_ENDPOINT,
        "station_id": station,
        "station_name": _station_display_name(meta, station),
        "interval": interval_key,
        "variable": _VARIABLE,
        "unit": _UNIT,
        "timezone": timezone_name,
        "latitude": meta.get("latitude"),
        "longitude": meta.get("longitude"),
        "elevation_m": meta.get("elevation"),
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "downloaded_at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
    }

    return RainfallSeries(
        timestamps=timestamps,
        values=values,
        interval=ObservationInterval.from_value(interval_key),
        metadata=metadata,
    )

def _fetch_station_meta(
    station_id: str,
    *,
    session: Optional[requests.Session],
    timeout: float,
    max_attempts: int,
    cancel_check: Optional[Callable[[], bool]],
) -> dict[str, Any]:
    """Fetch and flatten one station's metadata JSON.

    The JSON nests the interesting fields (``name.en``, ``location.latitude``,
    ``location.longitude``, ``location.elevation``); they are flattened into a
    single dictionary for the rest of the module.

    :raises MeteostatError: when the request fails or the payload is malformed.
    """
    url = STATION_META_URL.format(station_id=station_id)
    payload = _request_json_with_retries(
        url,
        session=session,
        timeout=timeout,
        max_attempts=max_attempts,
        cancel_check=cancel_check,
    )
    if not isinstance(payload, dict):
        raise MeteostatError(
            f"Meteostat returned an unexpected response for station {station_id}"
        )

    location = payload.get("location")
    if not isinstance(location, dict):
        raise MeteostatError(
            f"Meteostat station {station_id} has no location"
        )
    names = payload.get("name")
    name_en = ""
    if isinstance(names, dict):
        candidate = names.get("en")
        if isinstance(candidate, str):
            name_en = candidate.strip()

    return {
        "id": payload.get("id", station_id),
        "name_en": name_en,
        "country": payload.get("country"),
        "region": payload.get("region"),
        "latitude": location.get("latitude"),
        "longitude": location.get("longitude"),
        "elevation": location.get("elevation"),
        "timezone": payload.get("timezone"),
    }

def _fetch_bulk_year(
    station_id: str,
    year: int,
    kind: str,
    *,
    session: Optional[requests.Session],
    timeout: float,
    max_attempts: int,
    cancel_check: Optional[Callable[[], bool]],
) -> list[dict[str, str]]:
    """Fetch and parse one year of bulk CSV rows for a station.

    HTTP 404 means the station has no data for that year and is not an error.
    Rows outside the requested period are still returned; the caller filters
    them so that a year file can straddle the requested boundaries.

    :raises MeteostatError: on permanent failures.
    """
    url = BULK_CSV_URL.format(kind=kind, year=year, station_id=station_id)
    owns_session = session is None
    http = session or requests.Session()
    attempts = max(1, int(max_attempts))
    last_error = "unknown error"

    try:
        for attempt in range(1, attempts + 1):
            if cancel_check is not None and cancel_check():
                raise MeteostatError("Download cancelled")
            try:
                response = http.get(url, timeout=timeout)
            except requests.RequestException as exc:
                last_error = f"network error: {exc}"
                if attempt < attempts:
                    _sleep_before_retry(attempt, cancel_check)
                    continue
                raise MeteostatError(
                    f"Could not reach Meteostat after {attempts} attempts "
                    f"({last_error})"
                ) from exc

            if response.status_code == 404:
                return []
            if response.status_code == 200:
                return _parse_bulk_csv(response.content)
            if response.status_code >= 500:
                last_error = f"HTTP {response.status_code}"
                if attempt < attempts:
                    _sleep_before_retry(attempt, cancel_check)
                    continue
                raise MeteostatError(
                    f"Meteostat is unavailable (HTTP {response.status_code}) "
                    f"after {attempts} attempts"
                )
            raise MeteostatError(
                f"Meteostat rejected the request for station {station_id} "
                f"with HTTP {response.status_code}"
            )
    finally:
        if owns_session:
            http.close()

    raise MeteostatError(f"Meteostat request failed: {last_error}")

def _parse_bulk_csv(content: bytes) -> list[dict[str, str]]:
    """Decompress and parse one bulk CSV payload into row dictionaries.

    :raises MeteostatError: when the payload is not a valid gzip CSV.
    """
    try:
        text = gzip.decompress(content).decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise MeteostatError(
            "Meteostat returned a bulk file that is not valid gzip CSV"
        ) from exc
    reader = csv.DictReader(io.StringIO(text))
    return [row for row in reader if row.get("year")]

def _row_to_utc(row: dict[str, str], zone: ZoneInfo) -> Optional[_dt.datetime]:
    """Convert one bulk row's local wall-clock time into timezone-aware UTC.

    :returns: ``None`` when the row has no readable date.
    """
    try:
        moment = _dt.datetime(
            int(row["year"]),
            int(row["month"]),
            int(row["day"]),
            int(row.get("hour") or 0),
        )
    except (KeyError, TypeError, ValueError):
        return None
    try:
        return moment.replace(tzinfo=zone).astimezone(_dt.timezone.utc)
    except Exception:  # noqa: BLE001 - DST gaps in the source data
        return moment.replace(tzinfo=_dt.timezone.utc)

def _within_range(
    moment: _dt.datetime,
    start_date: _dt.date,
    end_date: _dt.date,
    zone: ZoneInfo,
) -> bool:
    """Check a UTC timestamp against the inclusive local-date range."""
    local_date = moment.astimezone(zone).date()
    return start_date <= local_date <= end_date

def _station_display_name(meta: dict[str, Any], station_id: str) -> str:
    """Return the English station name, falling back to the identifier."""
    name = str(meta.get("name_en") or "").strip()
    return name or station_id

def _request_json_with_retries(
    url: str,
    *,
    session: Optional[requests.Session],
    timeout: float,
    max_attempts: int,
    cancel_check: Optional[Callable[[], bool]],
) -> Any:
    """GET a JSON document, retrying transient failures.

    :raises MeteostatError: when the request fails permanently.
    """
    owns_session = session is None
    http = session or requests.Session()
    attempts = max(1, int(max_attempts))
    last_error = "unknown error"

    try:
        for attempt in range(1, attempts + 1):
            if cancel_check is not None and cancel_check():
                raise MeteostatError("Download cancelled")
            try:
                response = http.get(url, timeout=timeout)
            except requests.RequestException as exc:
                last_error = f"network error: {exc}"
                if attempt < attempts:
                    _sleep_before_retry(attempt, cancel_check)
                    continue
                raise MeteostatError(
                    f"Could not reach Meteostat after {attempts} attempts "
                    f"({last_error})"
                ) from exc

            if response.status_code == 200:
                try:
                    return response.json()
                except ValueError as exc:
                    raise MeteostatError(
                        "Meteostat returned a response that is not valid JSON"
                    ) from exc
            if response.status_code >= 500:
                last_error = f"HTTP {response.status_code}"
                if attempt < attempts:
                    _sleep_before_retry(attempt, cancel_check)
                    continue
                raise MeteostatError(
                    f"Meteostat is unavailable (HTTP {response.status_code}) "
                    f"after {attempts} attempts"
                )
            raise MeteostatError(
                f"Meteostat rejected the request with HTTP {response.status_code}"
            )
    finally:
        if owns_session:
            http.close()

    raise MeteostatError(f"Meteostat request failed: {last_error}")

def _sleep_before_retry(
    attempt: int, cancel_check: Optional[Callable[[], bool]]
) -> None:
    """Wait before the next attempt, in small slices so cancel stays responsive."""
    remaining = _RETRY_BACKOFF_SECONDS * attempt
    while remaining > 0:
        if cancel_check is not None and cancel_check():
            raise MeteostatError("Download cancelled")
        slice_seconds = min(0.25, remaining)
        time.sleep(slice_seconds)
        remaining -= slice_seconds

def _coerce_value(raw_value: object) -> Optional[float]:
    """Convert one source value into millimetres, or ``None`` when missing."""
    if raw_value is None:
        return None
    if isinstance(raw_value, bool):
        return None
    if isinstance(raw_value, (int, float)):
        number = float(raw_value)
    elif isinstance(raw_value, str):
        text = raw_value.strip()
        if not text:
            return None
        try:
            number = float(text)
        except ValueError:
            return None
    else:
        return None
    if number != number:  # NaN
        return None
    return max(0.0, number)
