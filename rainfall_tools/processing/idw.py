"""Inverse distance weighting (IDW) interpolation.

Implements::

    P(x) = sum(P_i / d_i^p) / sum(1 / d_i^p)

over the stations nearest to ``x``. The raster is computed block-wise so a
large output never materialises as one full distance array. Distances are
computed in the analysis CRS, which the caller must ensure is projected.
"""

from __future__ import annotations

import math
from typing import Optional, Sequence

import numpy as np

from .interpolation_base import (
    InsufficientStationsError,
    InterpolationResult,
    StationValue,
)

METHOD_NAME = "Inverse distance weighting"

#: Block height (rows) processed per pass. 256 rows of a few thousand columns
#: is a few megabytes per block, far below any memory concern.
BLOCK_ROWS = 256


def idw_value(
    x: float,
    y: float,
    stations: Sequence[StationValue],
    power: float = 2.0,
    nearest: int = 0,
) -> Optional[float]:
    """Interpolate a single point.

    :param x: X coordinate in the analysis CRS.
    :param y: Y coordinate in the analysis CRS.
    :param stations: Station values in the analysis CRS; missing values are
        ignored.
    :param power: Distance power parameter ``p``.
    :param nearest: Use only the N nearest stations; ``0`` means all.
    :returns: The interpolated value, or ``None`` when no station has a value.
    """
    valid = [s for s in stations if s.is_valid]
    if not valid:
        return None
    if nearest > 0:
        valid = sorted(valid, key=lambda s: (s.x - x) ** 2 + (s.y - y) ** 2)[:nearest]

    numerator = 0.0
    denominator = 0.0
    for station in valid:
        distance = math.hypot(station.x - x, station.y - y)
        if distance < 1e-12:
            # The cell coincides with a station: take its value exactly.
            return station.rainfall_mm
        weight = 1.0 / (distance**power)
        numerator += weight * station.rainfall_mm
        denominator += weight
    if denominator == 0.0:
        return None
    return numerator / denominator


def idw_grid(
    stations: Sequence[StationValue],
    min_x: float,
    min_y: float,
    max_x: float,
    max_y: float,
    cell_size: float,
    power: float = 2.0,
    nearest: int = 0,
    rows: Optional[np.ndarray] = None,
    cols: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Compute an IDW raster block-wise.

    :param stations: Station values in the analysis CRS.
    :param min_x: Western edge of the output extent.
    :param min_y: Southern edge of the output extent.
    :param max_x: Eastern edge of the output extent.
    :param max_y: Northern edge of the output extent.
    :param cell_size: Output cell size in analysis-CRS units.
    :param power: Distance power parameter ``p``.
    :param nearest: Use only the N nearest stations; ``0`` means all.
    :param rows: Optional row indices to compute (``None`` means all).
    :param cols: Optional column indices to compute (``None`` means all).
    :returns: A 2-D :class:`numpy.ndarray` of ``float64`` with ``np.nan`` where
        no value could be computed.
    """
    valid = [s for s in stations if s.is_valid]
    if not valid:
        raise InsufficientStationsError(
            "No station has a rainfall value for the selected date"
        )
    if cell_size <= 0.0:
        raise ValueError("Cell size must be positive")
    if max_x <= min_x or max_y <= min_y:
        raise ValueError("Output extent is empty")

    n_cols = int(math.ceil((max_x - min_x) / cell_size))
    n_rows = int(math.ceil((max_y - min_y) / cell_size))
    if n_cols < 1 or n_rows < 1:
        raise ValueError("Output extent is smaller than one cell")

    row_index = np.arange(n_rows) if rows is None else np.asarray(rows, dtype=int)
    col_index = np.arange(n_cols) if cols is None else np.asarray(cols, dtype=int)

    xs = np.asarray([s.x for s in valid], dtype=float)
    ys = np.asarray([s.y for s in valid], dtype=float)
    values = np.asarray([s.rainfall_mm for s in valid], dtype=float)

    out = np.full((row_index.size, col_index.size), np.nan, dtype=float)
    for start in range(0, row_index.size, BLOCK_ROWS):
        block_rows = row_index[start : start + BLOCK_ROWS]
        # Cell centres. Row 0 is the northernmost row of the raster.
        cell_x = min_x + (col_index + 0.5) * cell_size
        cell_y = max_y - (block_rows + 0.5) * cell_size
        grid_x, grid_y = np.meshgrid(cell_x, cell_y)

        dx = grid_x[..., None] - xs[None, None, :]
        dy = grid_y[..., None] - ys[None, None, :]
        distance = np.hypot(dx, dy)

        if nearest > 0:
            order = np.argsort(distance, axis=2)[:, :, :nearest]
            pick_values = values[order]
            pick_distance = np.take_along_axis(distance, order, axis=2)
            weights = 1.0 / np.power(pick_distance, power)
            block = np.sum(weights * pick_values, axis=2) / np.sum(weights, axis=2)
        else:
            weights = 1.0 / np.power(distance, power)
            block = np.sum(weights * values, axis=2) / np.sum(weights, axis=2)

        # A cell that coincides with a station takes that station's value
        # exactly, overriding the weighted result for that cell only.
        exact = distance < 1e-9
        if exact.any():
            hit_values = np.where(exact, values[None, None, :], np.nan)
            hits = np.nanmax(hit_values, axis=2)
            block = np.where(exact.any(axis=2), hits, block)

        out[start : start + block_rows.size, :] = block

    return out


def idw_average(
    stations: Sequence[StationValue],
    boundary_area: float,
) -> InterpolationResult:
    """Report the plain IDW statistics for a run without a raster.

    The IDW method produces a raster, not a single number, but the plan asks
    for a catchment-average report as well. The average of the raster cells
    clipped to the boundary is computed by the caller; this helper validates
    the station set and returns the shared result shell.
    """
    valid = [s for s in stations if s.is_valid]
    if not valid:
        raise InsufficientStationsError(
            "No station has a rainfall value for the selected date"
        )
    return InterpolationResult(
        method=METHOD_NAME,
        report={"Valid stations": len(valid), "Boundary area": boundary_area},
    )
