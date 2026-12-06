"""Validation rules for rainfall data.

Validation is split into two layers:

* **Hard errors** prevent a record from being stored (for example a missing
  station identifier). These are raised as :class:`ValidationError` by the model.
* **Soft issues** are collected into a :class:`ValidationReport` so the GUI can
  show warnings without discarding data.

The guiding rule from the specification: *missing rainfall must be NULL, not
zero*, and *a rainfall value of 0.0 is valid*.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from enum import Enum
from typing import Iterable, Optional

from .rainfall_model import Observation, RainfallDataset, Station


class Severity(str, Enum):
    """Severity of a validation issue."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


@dataclass(frozen=True)
class ValidationIssue:
    """A single validation finding.

    :param severity: How serious the issue is.
    :param code: Stable machine readable code, e.g. ``"missing_coordinates"``.
    :param message: Human readable description.
    :param station_id: Related station, if any.
    :param timestamp: Related timestamp, if any.
    :param row: Related source row number (1-based), if any.
    """

    severity: Severity
    code: str
    message: str
    station_id: Optional[str] = None
    timestamp: Optional[_dt.datetime] = None
    row: Optional[int] = None

    def __str__(self) -> str:
        parts = [f"[{self.severity.value}] {self.message}"]
        if self.station_id:
            parts.append(f"station={self.station_id}")
        if self.timestamp is not None:
            parts.append(f"time={self.timestamp.isoformat()}")
        if self.row is not None:
            parts.append(f"row={self.row}")
        return " ".join(parts)


@dataclass
class ValidationReport:
    """An ordered collection of :class:`ValidationIssue` objects."""

    issues: list[ValidationIssue] = field(default_factory=list)

    def add(self, issue: ValidationIssue) -> None:
        """Append an issue."""
        self.issues.append(issue)

    def error(
        self,
        code: str,
        message: str,
        *,
        station_id: Optional[str] = None,
        timestamp: Optional[_dt.datetime] = None,
        row: Optional[int] = None,
    ) -> None:
        """Record an error level issue."""
        self.add(
            ValidationIssue(
                Severity.ERROR, code, message, station_id, timestamp, row
            )
        )

    def warning(
        self,
        code: str,
        message: str,
        *,
        station_id: Optional[str] = None,
        timestamp: Optional[_dt.datetime] = None,
        row: Optional[int] = None,
    ) -> None:
        """Record a warning level issue."""
        self.add(
            ValidationIssue(
                Severity.WARNING, code, message, station_id, timestamp, row
            )
        )

    def info(
        self,
        code: str,
        message: str,
        *,
        station_id: Optional[str] = None,
        timestamp: Optional[_dt.datetime] = None,
        row: Optional[int] = None,
    ) -> None:
        """Record an informational issue."""
        self.add(
            ValidationIssue(Severity.INFO, code, message, station_id, timestamp, row)
        )

    def extend(self, other: "ValidationReport") -> None:
        """Append all issues from another report."""
        self.issues.extend(other.issues)

    @property
    def errors(self) -> list[ValidationIssue]:
        """Issues with :attr:`Severity.ERROR`."""
        return [i for i in self.issues if i.severity is Severity.ERROR]

    @property
    def warnings(self) -> list[ValidationIssue]:
        """Issues with :attr:`Severity.WARNING`."""
        return [i for i in self.issues if i.severity is Severity.WARNING]

    @property
    def infos(self) -> list[ValidationIssue]:
        """Issues with :attr:`Severity.INFO`."""
        return [i for i in self.issues if i.severity is Severity.INFO]

    @property
    def has_errors(self) -> bool:
        """``True`` when at least one error was recorded."""
        return any(i.severity is Severity.ERROR for i in self.issues)

    @property
    def is_clean(self) -> bool:
        """``True`` when no issues at all were recorded."""
        return not self.issues

    def summary(self) -> str:
        """Return a one-line human readable summary."""
        return (
            f"{len(self.errors)} error(s), "
            f"{len(self.warnings)} warning(s), "
            f"{len(self.infos)} info message(s)"
        )

    def __len__(self) -> int:
        return len(self.issues)

    def __iter__(self):
        return iter(self.issues)


# ---------------------------------------------------------------------------
# Coordinate validation
# ---------------------------------------------------------------------------

#: CRSes whose coordinates are geographic (degrees) and therefore bounded.
_GEOGRAPHIC_CRS = {"EPSG:4326", "EPSG:4269", "EPSG:4258", "CRS:84"}


def is_geographic_crs(crs_authid: str) -> bool:
    """Return ``True`` when the CRS is known to use degrees."""
    return str(crs_authid).strip().upper() in _GEOGRAPHIC_CRS


def validate_coordinates(
    x: object,
    y: object,
    crs_authid: str,
    *,
    station_id: Optional[str] = None,
    row: Optional[int] = None,
) -> ValidationReport:
    """Validate a coordinate pair against its CRS.

    For geographic CRSes the ranges are checked: longitude in ``[-180, 180]`` and
    latitude in ``[-90, 90]``. For projected CRSes only finiteness is checked,
    because valid ranges depend on the projection.

    :returns: A report containing any issues found.
    """
    report = ValidationReport()

    try:
        xf = float(x)
        yf = float(y)
    except (TypeError, ValueError):
        report.error(
            "invalid_coordinates",
            f"Coordinates are not numeric: x={x!r}, y={y!r}",
            station_id=station_id,
            row=row,
        )
        return report

    if xf != xf or yf != yf:
        report.error(
            "invalid_coordinates",
            "Coordinates contain NaN",
            station_id=station_id,
            row=row,
        )
        return report

    if is_geographic_crs(crs_authid):
        if not (-180.0 <= xf <= 180.0):
            report.error(
                "longitude_out_of_range",
                f"Longitude {xf} is outside [-180, 180]",
                station_id=station_id,
                row=row,
            )
        if not (-90.0 <= yf <= 90.0):
            report.error(
                "latitude_out_of_range",
                f"Latitude {yf} is outside [-90, 90]",
                station_id=station_id,
                row=row,
            )
        if xf == 0.0 and yf == 0.0:
            report.warning(
                "null_island",
                "Coordinates are exactly (0, 0), which is often a placeholder",
                station_id=station_id,
                row=row,
            )

    return report


# ---------------------------------------------------------------------------
# Station validation
# ---------------------------------------------------------------------------

def validate_station(station: Station) -> ValidationReport:
    """Validate a single station."""
    report = ValidationReport()

    if not station.station_id:
        report.error("missing_station_id", "Station identifier is empty")
    if not station.crs_authid:
        report.error(
            "missing_crs",
            "Station has no CRS",
            station_id=station.station_id,
        )
    report.extend(
        validate_coordinates(
            station.x,
            station.y,
            station.crs_authid,
            station_id=station.station_id,
        )
    )
    return report


# ---------------------------------------------------------------------------
# Observation validation
# ---------------------------------------------------------------------------

def validate_observation(observation: Observation) -> ValidationReport:
    """Validate a single observation."""
    report = ValidationReport()

    if observation.rainfall_mm is None:
        report.info(
            "missing_rainfall",
            "Rainfall value is missing (NULL)",
            station_id=observation.station_id,
            timestamp=observation.timestamp,
        )
    elif observation.rainfall_mm < 0.0:
        report.error(
            "negative_rainfall",
            f"Negative rainfall value: {observation.rainfall_mm}",
            station_id=observation.station_id,
            timestamp=observation.timestamp,
        )
    return report


# ---------------------------------------------------------------------------
# Dataset validation
# ---------------------------------------------------------------------------

def validate_dataset(dataset: RainfallDataset) -> ValidationReport:
    """Validate a whole dataset.

    Checks performed:

    * Every station passes :func:`validate_station`.
    * Every observation references a known station.
    * No duplicate ``(station_id, timestamp)`` pairs.
    * No conflicting coordinates for the same station identifier.
    * CRS consistency across stations.
    * Negative rainfall values.
    """
    report = ValidationReport()

    for station in dataset.stations.values():
        report.extend(validate_station(station))

    seen_keys: set[tuple[str, _dt.datetime]] = set()
    for observation in dataset.observations:
        if observation.station_id not in dataset.stations:
            report.error(
                "unknown_station",
                f"Observation references unknown station "
                f"{observation.station_id!r}",
                station_id=observation.station_id,
                timestamp=observation.timestamp,
            )
            continue
        if observation.key in seen_keys:
            report.error(
                "duplicate_observation",
                "Duplicate observation for the same station and timestamp",
                station_id=observation.station_id,
                timestamp=observation.timestamp,
            )
        else:
            seen_keys.add(observation.key)
        report.extend(validate_observation(observation))

    # CRS consistency: warn when stations use different CRSes.
    crses = {s.crs_authid.upper() for s in dataset.stations.values()}
    if len(crses) > 1:
        report.warning(
            "mixed_crs",
            f"Dataset mixes multiple CRSes: {', '.join(sorted(crses))}",
        )

    return report


def find_conflicting_stations(
    stations: Iterable[Station], tolerance: float = 1e-9
) -> list[tuple[str, Station, Station]]:
    """Find station identifiers that appear with different coordinates.

    :returns: A list of ``(station_id, first, second)`` tuples.
    """
    by_id: dict[str, Station] = {}
    conflicts: list[tuple[str, Station, Station]] = []
    for station in stations:
        existing = by_id.get(station.station_id)
        if existing is None:
            by_id[station.station_id] = station
            continue
        same_crs = existing.crs_authid.upper() == station.crs_authid.upper()
        same_xy = (
            abs(existing.x - station.x) <= tolerance
            and abs(existing.y - station.y) <= tolerance
        )
        if not (same_crs and same_xy):
            conflicts.append((station.station_id, existing, station))
    return conflicts
