"""Open-Meteo historical archive service.

This module talks to the Open-Meteo *archive* API and converts the response into
plain Python values. It is deliberately free of QGIS and Qt imports so that it can
be unit tested without a running QGIS application, and so that it can be executed
from a background thread.

API reference: https://open-meteo.com/en/docs/historical-weather-api

Design notes
------------
* The HTTP session is injectable so tests never touch the network.
* Transient failures (connection errors, timeouts, HTTP 5xx) are retried with a
  short backoff. Client errors (HTTP 4xx) are not retried because repeating the
  request cannot succeed.
* Open-Meteo returns timestamps in the requested timezone. They are converted to
  UTC using the ``utc_offset_seconds`` field of the response so that the rest of
  the plugin only ever deals with UTC.
* Missing values stay ``None``. They are never coerced to ``0.0``.
"""

from __future__ import annotations

import datetime as _dt
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import requests

from ..core.rainfall_model import ObservationInterval, RainfallError

#: Open-Meteo historical archive endpoint.
ARCHIVE_ENDPOINT = "https://archive-api.open-meteo.com/v1/archive"

#: Supported historical model keys and their human readable labels.
SUPPORTED_MODELS: dict[str, str] = {
    "era5": "ERA5 (0.25°, from 1940)",
    "era5_land": "ERA5-Land (0.1°, from 1950)",
}

#: Variable requested for each interval, and the unit Open-Meteo reports.
_VARIABLE_BY_INTERVAL: dict[str, tuple[str, str]] = {
    "daily": ("precipitation_sum", "mm"),
    "hourly": ("precipitation", "mm"),
    "monthly": ("precipitation_sum", "mm"),
}

#: Open-Meteo has no native monthly endpoint, so a monthly request is served by
#: asking for daily values and aggregating them here.
_REQUEST_KEY_BY_INTERVAL: dict[str, str] = {
    "daily": "daily",
    "hourly": "hourly",
    "monthly": "daily",
}

#: How a monthly value is derived from the daily values of that month.
MONTHLY_AGGREGATION = "maximum daily rainfall"

DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_ATTEMPTS = 3
_RETRY_BACKOFF_SECONDS = 1.5


class OpenMeteoError(RainfallError):
    """Raised when an Open-Meteo request cannot be completed."""


@dataclass
class RainfallSeries:
    """Rainfall values returned by a single Open-Meteo request.

    :param timestamps: Timezone-aware UTC timestamps, in response order.
    :param values: Rainfall in millimetres, ``None`` where the API reported no
        value. Always the same length as :attr:`timestamps`.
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


def fetch_archive_rainfall(
    latitude: float,
    longitude: float,
    start_date: _dt.date,
    end_date: _dt.date,
    model: str = "era5",
    interval: str = "daily",
    timezone: str = "Asia/Jakarta",
    *,
    session: Optional[requests.Session] = None,
    timeout: float = DEFAULT_TIMEOUT,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> RainfallSeries:
    """Download historical rainfall for one location from Open-Meteo.

    :param latitude: Latitude in WGS84 degrees.
    :param longitude: Longitude in WGS84 degrees.
    :param start_date: First day of the requested period (inclusive).
    :param end_date: Last day of the requested period (inclusive).
    :param model: ``"era5"`` or ``"era5_land"``.
    :param interval: ``"daily"``, ``"hourly"`` or ``"monthly"``. Monthly values
        are the maximum daily rainfall of each calendar month, aggregated from
        daily data because Open-Meteo has no native monthly endpoint.
    :param timezone: IANA timezone name used to align the returned timestamps.
    :param session: Optional pre-configured :class:`requests.Session`.
    :param timeout: Per-attempt timeout in seconds.
    :param max_attempts: Total number of attempts for transient failures.
    :param cancel_check: Optional callable returning ``True`` when the caller
        wants to abort. Checked between attempts.
    :returns: A :class:`RainfallSeries` with UTC timestamps.
    :raises OpenMeteoError: on invalid input, HTTP errors, malformed responses,
        or when every attempt fails.
    """
    interval_key = str(interval).strip().lower()
    if interval_key not in _VARIABLE_BY_INTERVAL:
        raise OpenMeteoError(
            f"Unsupported interval {interval!r}; expected 'daily', 'hourly' or "
            f"'monthly'"
        )
    model_key = str(model).strip().lower()
    if model_key not in SUPPORTED_MODELS:
        raise OpenMeteoError(
            f"Unsupported model {model!r}; expected one of "
            f"{', '.join(sorted(SUPPORTED_MODELS))}"
        )
    if end_date < start_date:
        raise OpenMeteoError("End date must not be earlier than start date")

    variable, unit = _VARIABLE_BY_INTERVAL[interval_key]
    request_key = _REQUEST_KEY_BY_INTERVAL[interval_key]
    params: dict[str, Any] = {
        "latitude": float(latitude),
        "longitude": float(longitude),
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "timezone": timezone,
        "models": model_key,
        request_key: variable,
    }

    payload = _request_with_retries(
        params,
        session=session,
        timeout=timeout,
        max_attempts=max_attempts,
        cancel_check=cancel_check,
    )

    timestamps, values = _parse_payload(payload, request_key, variable)
    offset_seconds = int(payload.get("utc_offset_seconds") or 0)

    if interval_key == "monthly":
        # Aggregate on the local wall-clock dates so that month boundaries match
        # the requested timezone, then convert the result to UTC.
        timestamps, values = _aggregate_monthly(timestamps, values)

    timestamps = [_to_utc(moment, offset_seconds) for moment in timestamps]

    metadata: dict[str, Any] = {
        "source": "open-meteo",
        "api_endpoint": ARCHIVE_ENDPOINT,
        "model": model_key,
        "model_label": SUPPORTED_MODELS[model_key],
        "interval": interval_key,
        "variable": variable,
        "unit": unit,
        "requested_interval": request_key,
        "monthly_aggregation": MONTHLY_AGGREGATION if interval_key == "monthly" else None,
        "requested_latitude": float(latitude),
        "requested_longitude": float(longitude),
        "response_latitude": payload.get("latitude"),
        "response_longitude": payload.get("longitude"),
        "elevation_m": payload.get("elevation"),
        "timezone": payload.get("timezone", timezone),
        "timezone_abbreviation": payload.get("timezone_abbreviation"),
        "utc_offset_seconds": offset_seconds,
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


# -- internals ------------------------------------------------------------


def _aggregate_monthly(
    timestamps: list[_dt.datetime], values: list[Optional[float]]
) -> tuple[list[_dt.datetime], list[Optional[float]]]:
    """Collapse a daily series into one value per calendar month.

    The monthly value is the maximum daily rainfall of that month, which is the
    design-storm figure rather than the monthly total. Days without a value are
    skipped; a month where every day is missing stays ``None``.

    Timestamps are expected to be local wall-clock values, and the returned
    timestamps are naive local values on the first day of each month, so that
    month boundaries follow the requested timezone rather than UTC.

    :returns: Timestamps at the first day of each month, and the monthly values.
    """
    order: list[tuple[int, int]] = []
    maxima: dict[tuple[int, int], Optional[float]] = {}
    for moment, value in zip(timestamps, values):
        key = (moment.year, moment.month)
        if key not in maxima:
            order.append(key)
            maxima[key] = None
        if value is None:
            continue
        current = maxima[key]
        maxima[key] = value if current is None else max(current, value)

    months = [_dt.datetime(year, month, 1) for year, month in order]
    return months, [maxima[key] for key in order]


def _request_with_retries(
    params: dict[str, Any],
    *,
    session: Optional[requests.Session],
    timeout: float,
    max_attempts: int,
    cancel_check: Optional[Callable[[], bool]],
) -> dict[str, Any]:
    """Perform the HTTP GET, retrying transient failures.

    :raises OpenMeteoError: when the request fails permanently.
    """
    owns_session = session is None
    http = session or requests.Session()
    attempts = max(1, int(max_attempts))
    last_error = "unknown error"

    try:
        for attempt in range(1, attempts + 1):
            if cancel_check is not None and cancel_check():
                raise OpenMeteoError("Download cancelled")

            try:
                response = http.get(ARCHIVE_ENDPOINT, params=params, timeout=timeout)
            except requests.RequestException as exc:
                last_error = f"network error: {exc}"
                if attempt < attempts:
                    _sleep_before_retry(attempt, cancel_check)
                    continue
                raise OpenMeteoError(
                    f"Could not reach Open-Meteo after {attempts} attempts "
                    f"({last_error})"
                ) from exc

            if response.status_code == 200:
                try:
                    payload = response.json()
                except ValueError as exc:
                    raise OpenMeteoError(
                        "Open-Meteo returned a response that is not valid JSON"
                    ) from exc
                if not isinstance(payload, dict):
                    raise OpenMeteoError(
                        "Open-Meteo returned an unexpected response structure"
                    )
                if payload.get("error"):
                    raise OpenMeteoError(_reason_from(payload, response))
                return payload

            if response.status_code >= 500:
                last_error = f"HTTP {response.status_code}"
                if attempt < attempts:
                    _sleep_before_retry(attempt, cancel_check)
                    continue
                raise OpenMeteoError(
                    f"Open-Meteo is unavailable (HTTP {response.status_code}) "
                    f"after {attempts} attempts"
                )

            # 4xx: repeating the request cannot help.
            raise OpenMeteoError(_reason_from(_safe_json(response), response))
    finally:
        if owns_session:
            http.close()

    raise OpenMeteoError(f"Open-Meteo request failed: {last_error}")


def _sleep_before_retry(
    attempt: int, cancel_check: Optional[Callable[[], bool]]
) -> None:
    """Wait before the next attempt, in small slices so cancel stays responsive."""
    remaining = _RETRY_BACKOFF_SECONDS * attempt
    while remaining > 0:
        if cancel_check is not None and cancel_check():
            raise OpenMeteoError("Download cancelled")
        slice_seconds = min(0.25, remaining)
        time.sleep(slice_seconds)
        remaining -= slice_seconds


def _safe_json(response: requests.Response) -> dict[str, Any]:
    """Return the JSON body of a response, or an empty dict when unparsable."""
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _reason_from(payload: dict[str, Any], response: requests.Response) -> str:
    """Build a useful error message from an Open-Meteo error response."""
    reason = payload.get("reason") or payload.get("error")
    if isinstance(reason, str) and reason.strip():
        return f"Open-Meteo rejected the request: {reason.strip()}"
    return (
        f"Open-Meteo rejected the request with HTTP {response.status_code} "
        f"and no explanation"
    )


def _parse_payload(
    payload: dict[str, Any], interval_key: str, variable: str
) -> tuple[list[_dt.datetime], list[Optional[float]]]:
    """Extract timestamps and rainfall values from a successful response.

    :raises OpenMeteoError: when the expected block is missing or malformed.
    """
    block = payload.get(interval_key)
    if not isinstance(block, dict):
        raise OpenMeteoError(
            f"Open-Meteo response has no {interval_key!r} block; the requested "
            f"model may not cover this period"
        )

    raw_times = block.get("time")
    raw_values = block.get(variable)
    if not isinstance(raw_times, list) or not raw_times:
        raise OpenMeteoError(
            f"Open-Meteo returned no {interval_key} timestamps for this period"
        )
    if not isinstance(raw_values, list):
        raise OpenMeteoError(
            f"Open-Meteo response has no {variable!r} values"
        )
    if len(raw_times) != len(raw_values):
        raise OpenMeteoError(
            f"Open-Meteo returned {len(raw_times)} timestamps but "
            f"{len(raw_values)} values"
        )

    timestamps: list[_dt.datetime] = []
    values: list[Optional[float]] = []
    for raw_time, raw_value in zip(raw_times, raw_values):
        try:
            timestamps.append(_dt.datetime.fromisoformat(str(raw_time)))
        except ValueError as exc:
            raise OpenMeteoError(
                f"Open-Meteo returned an unreadable timestamp: {raw_time!r}"
            ) from exc
        values.append(_coerce_value(raw_value))
    return timestamps, values


def _coerce_value(raw_value: object) -> Optional[float]:
    """Convert one API value into millimetres, or ``None`` when missing."""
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


def _to_utc(moment: _dt.datetime, offset_seconds: int) -> _dt.datetime:
    """Convert a local wall-clock timestamp into timezone-aware UTC."""
    if moment.tzinfo is not None:
        return moment.astimezone(_dt.timezone.utc)
    return (moment - _dt.timedelta(seconds=offset_seconds)).replace(
        tzinfo=_dt.timezone.utc
    )
