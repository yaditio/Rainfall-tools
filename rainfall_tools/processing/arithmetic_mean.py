"""Arithmetic mean catchment rainfall.

The simplest method: the unweighted mean of every station measurement for the
selected date. Missing observations are excluded and the valid station count is
reported. No spatial output is produced.
"""

from __future__ import annotations

from typing import Optional, Sequence

from .interpolation_base import InsufficientStationsError, InterpolationResult, StationValue

METHOD_NAME = "Arithmetic mean"


def arithmetic_mean(stations: Sequence[StationValue]) -> InterpolationResult:
    """Compute the unweighted mean of the valid station values.

    :param stations: Station values in the analysis CRS. Stations whose
        ``rainfall_mm`` is ``None`` are excluded.
    :returns: An :class:`InterpolationResult` whose ``value_mm`` is the mean and
        whose report records the valid and excluded station counts.
    :raises InsufficientStationsError: if no station carries a value.
    """
    valid = [s for s in stations if s.is_valid]
    excluded = len(stations) - len(valid)
    if not valid:
        raise InsufficientStationsError(
            "No station has a rainfall value for the selected date"
        )

    total = sum(s.rainfall_mm for s in valid)
    mean = total / len(valid)

    return InterpolationResult(
        method=METHOD_NAME,
        value_mm=mean,
        report={
            "Valid stations": len(valid),
            "Excluded (missing)": excluded,
            "Sum of values (mm)": round(total, 4),
        },
        warnings=(
            [f"{excluded} station(s) excluded because their value is missing"]
            if excluded
            else []
        ),
    )


def mean_of(values: Sequence[Optional[float]]) -> Optional[float]:
    """Mean of a plain sequence, ignoring ``None``. ``None`` when all missing."""
    valid = [v for v in values if v is not None]
    if not valid:
        return None
    return sum(valid) / len(valid)
