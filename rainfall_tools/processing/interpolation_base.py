"""Shared value objects for the interpolation module.

Qt-free and QGIS-free so the numerical results can be unit tested standalone.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass(frozen=True)
class StationValue:
    """One station's location and rainfall for a single interpolation run.

    Coordinates are always in the *analysis* CRS (projected), already
    transformed by the caller.

    :param station_id: Unique station identifier.
    :param station_name: Human readable name.
    :param x: X coordinate in the analysis CRS.
    :param y: Y coordinate in the analysis CRS.
    :param rainfall_mm: Station rainfall in mm, or ``None`` if missing.
    """

    station_id: str
    station_name: str
    x: float
    y: float
    rainfall_mm: Optional[float]

    @property
    def is_valid(self) -> bool:
        """``True`` when the station carries a usable rainfall value."""
        return self.rainfall_mm is not None


@dataclass
class InterpolationResult:
    """Outcome of one interpolation run.

    ``value_mm`` is the catchment-average rainfall for the mean and Thiessen
    methods. ``report`` carries method-specific numbers (valid station count,
    polygon areas, raster statistics) for the user-facing summary.
    """

    method: str
    value_mm: Optional[float] = None
    report: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> str:
        """Return a short human readable summary of the run."""
        lines = [f"Method: {self.method}"]
        if self.value_mm is not None:
            lines.append(f"Catchment average rainfall: {self.value_mm:.2f} mm")
        for key, item in self.report.items():
            lines.append(f"{key}: {item}")
        for warning in self.warnings:
            lines.append(f"Warning: {warning}")
        return "\n".join(lines)


class InterpolationError(Exception):
    """Raised when an interpolation request cannot be carried out."""


class InsufficientStationsError(InterpolationError):
    """Raised when too few valid stations exist for the requested method."""


class BoundaryError(InterpolationError):
    """Raised when the analysis boundary is missing or unusable."""
