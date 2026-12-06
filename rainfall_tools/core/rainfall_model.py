"""Shared rainfall data model.

This module defines the canonical in-memory representation of rainfall data used
by every part of the plugin. It is deliberately free of any QGIS or Qt imports so
that it can be unit tested without a running QGIS application.

Design notes
------------
* A :class:`Station` describes *where* rainfall is measured.
* An :class:`Observation` describes *how much* rain fell at a station at a time.
* Missing rainfall is represented by ``None`` (SQL NULL semantics). It is never
  silently coerced to ``0.0``. A rainfall value of ``0.0`` is a valid measurement
  meaning "no rain".
* All rainfall depths are stored in millimetres.
* Timestamps are timezone-aware :class:`datetime.datetime` objects in UTC unless
  the caller explicitly supplies a timezone.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Iterable, Iterator, Optional


class RainfallError(Exception):
    """Base class for all rainfall data errors."""


class ValidationError(RainfallError):
    """Raised when data fails a hard validation rule."""


class DuplicateStationError(RainfallError):
    """Raised when a station identifier is inserted twice."""


class UnknownStationError(RainfallError):
    """Raised when an observation references a station that does not exist."""


class ObservationInterval(str, Enum):
    """Supported observation intervals.

    The value is the canonical string stored in the repository and exported to
    files. ``UNKNOWN`` exists so that imported data with an unrecognised interval
    is preserved rather than discarded.
    """

    HOURLY = "hourly"
    DAILY = "daily"
    MONTHLY = "monthly"
    UNKNOWN = "unknown"

    @classmethod
    def from_value(cls, value: object) -> "ObservationInterval":
        """Coerce an arbitrary value into an :class:`ObservationInterval`.

        Recognises the canonical values plus a few common aliases. Anything
        unrecognised becomes :attr:`UNKNOWN` instead of raising, so that imports
        never lose records.
        """
        if isinstance(value, cls):
            return value
        if value is None:
            return cls.UNKNOWN
        text = str(value).strip().lower()
        aliases = {
            "hourly": cls.HOURLY,
            "hour": cls.HOURLY,
            "h": cls.HOURLY,
            "1h": cls.HOURLY,
            "daily": cls.DAILY,
            "day": cls.DAILY,
            "d": cls.DAILY,
            "24h": cls.DAILY,
            "monthly": cls.MONTHLY,
            "month": cls.MONTHLY,
            "m": cls.MONTHLY,
            "bulanan": cls.MONTHLY,
        }
        return aliases.get(text, cls.UNKNOWN)


class QualityFlag(str, Enum):
    """Optional quality indicator attached to an observation."""

    GOOD = "good"
    SUSPECT = "suspect"
    ESTIMATED = "estimated"
    MISSING = "missing"
    UNKNOWN = "unknown"

    @classmethod
    def from_value(cls, value: object) -> "QualityFlag":
        """Coerce an arbitrary value into a :class:`QualityFlag`."""
        if isinstance(value, cls):
            return value
        if value is None:
            return cls.UNKNOWN
        text = str(value).strip().lower()
        aliases = {
            "good": cls.GOOD,
            "ok": cls.GOOD,
            "valid": cls.GOOD,
            "suspect": cls.SUSPECT,
            "doubtful": cls.SUSPECT,
            "estimated": cls.ESTIMATED,
            "est": cls.ESTIMATED,
            "missing": cls.MISSING,
            "unknown": cls.UNKNOWN,
            "": cls.UNKNOWN,
        }
        return aliases.get(text, cls.UNKNOWN)


def _normalise_timestamp(value: object) -> _dt.datetime:
    """Convert a value into a timezone-aware UTC datetime.

    Accepts :class:`datetime.datetime`, :class:`datetime.date`, ISO-8601 strings,
    and epoch seconds. Naive datetimes are assumed to be UTC.

    :raises ValidationError: if the value cannot be interpreted as a timestamp.
    """
    if isinstance(value, _dt.datetime):
        moment = value
    elif isinstance(value, _dt.date):
        moment = _dt.datetime(value.year, value.month, value.day)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            moment = _dt.datetime.fromtimestamp(float(value), tz=_dt.timezone.utc)
        except (OverflowError, OSError, ValueError) as exc:
            raise ValidationError(f"Invalid epoch timestamp: {value!r}") from exc
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValidationError("Empty timestamp string")
        # Support a trailing 'Z' which fromisoformat handles from Python 3.11,
        # but normalise anyway for clarity and older behaviour.
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            moment = _dt.datetime.fromisoformat(text)
        except ValueError as exc:
            raise ValidationError(f"Invalid ISO-8601 timestamp: {value!r}") from exc
    else:
        raise ValidationError(f"Unsupported timestamp type: {type(value).__name__}")

    if moment.tzinfo is None:
        return moment.replace(tzinfo=_dt.timezone.utc)
    return moment.astimezone(_dt.timezone.utc)


def _normalise_rainfall(value: object) -> Optional[float]:
    """Convert a rainfall value into ``float`` millimetres or ``None``.

    ``None`` and empty strings mean "missing" and return ``None``. Numeric strings
    are parsed. Negative values are rejected because rainfall depth cannot be
    negative.

    :raises ValidationError: if the value is non-numeric or negative.
    """
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        # Accept a comma decimal separator, common in European CSV exports.
        if "," in text and "." not in text:
            text = text.replace(",", ".")
        try:
            number = float(text)
        except ValueError as exc:
            raise ValidationError(f"Non-numeric rainfall value: {value!r}") from exc
    elif isinstance(value, bool):
        raise ValidationError(f"Boolean is not a valid rainfall value: {value!r}")
    elif isinstance(value, (int, float)):
        number = float(value)
    else:
        raise ValidationError(
            f"Unsupported rainfall value type: {type(value).__name__}"
        )

    if number != number:  # NaN check without importing math
        return None
    if number < 0.0:
        raise ValidationError(f"Negative rainfall value: {number}")
    return number


@dataclass(frozen=True)
class Station:
    """A rainfall measurement station.

    :param station_id: Unique identifier. Required and non-empty.
    :param station_name: Human readable name. Defaults to the identifier.
    :param x: X coordinate (longitude or easting) in :attr:`crs_authid`.
    :param y: Y coordinate (latitude or northing) in :attr:`crs_authid`.
    :param crs_authid: CRS authority identifier such as ``"EPSG:4326"``.
    :param source: Provenance label, e.g. ``"manual"`` or ``"open-meteo"``.
    """

    station_id: str
    station_name: str
    x: float
    y: float
    crs_authid: str = "EPSG:4326"
    source: str = "manual"

    def __post_init__(self) -> None:
        station_id = str(self.station_id).strip() if self.station_id is not None else ""
        if not station_id:
            raise ValidationError("Station identifier must not be empty")
        object.__setattr__(self, "station_id", station_id)

        name = str(self.station_name).strip() if self.station_name is not None else ""
        object.__setattr__(self, "station_name", name or station_id)

        try:
            x = float(self.x)
            y = float(self.y)
        except (TypeError, ValueError) as exc:
            raise ValidationError(
                f"Station {station_id!r} has non-numeric coordinates"
            ) from exc
        if x != x or y != y:
            raise ValidationError(f"Station {station_id!r} has NaN coordinates")
        object.__setattr__(self, "x", x)
        object.__setattr__(self, "y", y)

        crs = str(self.crs_authid).strip() if self.crs_authid else ""
        if not crs:
            raise ValidationError(f"Station {station_id!r} has an empty CRS")
        object.__setattr__(self, "crs_authid", crs)

        object.__setattr__(self, "source", str(self.source or "manual").strip())

    def with_coordinates(self, x: float, y: float, crs_authid: str) -> "Station":
        """Return a copy of this station with new coordinates and CRS."""
        return replace(self, x=x, y=y, crs_authid=crs_authid)

    def to_dict(self) -> dict:
        """Return a plain dictionary representation."""
        return {
            "station_id": self.station_id,
            "station_name": self.station_name,
            "x": self.x,
            "y": self.y,
            "crs_authid": self.crs_authid,
            "source": self.source,
        }


@dataclass(frozen=True)
class Observation:
    """A single rainfall observation at a station.

    :param station_id: Identifier of the owning station.
    :param timestamp: Observation time. Normalised to timezone-aware UTC.
    :param rainfall_mm: Rainfall depth in millimetres, or ``None`` if missing.
    :param interval: Observation interval.
    :param quality_flag: Optional quality indicator.
    """

    station_id: str
    timestamp: _dt.datetime
    rainfall_mm: Optional[float]
    interval: ObservationInterval = ObservationInterval.DAILY
    quality_flag: QualityFlag = QualityFlag.UNKNOWN

    def __post_init__(self) -> None:
        station_id = str(self.station_id).strip() if self.station_id is not None else ""
        if not station_id:
            raise ValidationError("Observation station identifier must not be empty")
        object.__setattr__(self, "station_id", station_id)

        object.__setattr__(self, "timestamp", _normalise_timestamp(self.timestamp))
        object.__setattr__(self, "rainfall_mm", _normalise_rainfall(self.rainfall_mm))
        object.__setattr__(
            self, "interval", ObservationInterval.from_value(self.interval)
        )
        object.__setattr__(
            self, "quality_flag", QualityFlag.from_value(self.quality_flag)
        )

    @property
    def is_missing(self) -> bool:
        """``True`` when no rainfall value was recorded."""
        return self.rainfall_mm is None

    @property
    def key(self) -> tuple[str, _dt.datetime]:
        """Uniqueness key: one observation per station per timestamp."""
        return (self.station_id, self.timestamp)

    def to_dict(self) -> dict:
        """Return a plain dictionary representation."""
        return {
            "station_id": self.station_id,
            "timestamp": self.timestamp.isoformat(),
            "rainfall_mm": self.rainfall_mm,
            "interval": self.interval.value,
            "quality_flag": self.quality_flag.value,
        }


@dataclass
class RainfallDataset:
    """A collection of stations and their observations.

    This is a lightweight value object used for passing data between the
    repository, importers, exporters, and interpolation algorithms. It performs no
    validation beyond what :class:`Station` and :class:`Observation` already do.
    """

    stations: dict[str, Station] = field(default_factory=dict)
    observations: list[Observation] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    """Free-form provenance for the dataset.

    Used to record where the data came from (API endpoint, model, download
    timestamp, timezone, variable and unit) so that exported files can carry
    that information. Keys are plain strings; values must be JSON-serialisable.
    """

    def add_station(self, station: Station) -> None:
        """Add or replace a station by identifier."""
        self.stations[station.station_id] = station

    def add_observation(self, observation: Observation) -> None:
        """Append an observation."""
        self.observations.append(observation)

    def extend_observations(self, observations: Iterable[Observation]) -> None:
        """Append several observations."""
        self.observations.extend(observations)

    def station_ids(self) -> list[str]:
        """Return station identifiers in insertion order."""
        return list(self.stations.keys())

    def observations_for(self, station_id: str) -> list[Observation]:
        """Return all observations belonging to a station."""
        return [o for o in self.observations if o.station_id == station_id]

    def timestamps(self) -> list[_dt.datetime]:
        """Return the sorted unique timestamps present in the dataset."""
        return sorted({o.timestamp for o in self.observations})

    def is_empty(self) -> bool:
        """``True`` when there are no stations and no observations."""
        return not self.stations and not self.observations

    def __len__(self) -> int:
        return len(self.observations)

    def __iter__(self) -> Iterator[Observation]:
        return iter(self.observations)
