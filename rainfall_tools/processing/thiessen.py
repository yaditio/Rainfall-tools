"""Thiessen (Voronoi) polygon interpolation.

Builds Voronoi cells from the station locations, clips them to the analysis
boundary, assigns each cell its station's rainfall and computes the
area-weighted catchment average::

    P_avg = sum(A_i * P_i) / sum(A_i)

Geometry work uses shapely (available in the QGIS Python environment). Areas are
computed in the analysis CRS, which the caller must ensure is projected.
"""

from __future__ import annotations

from typing import Optional, Sequence

from shapely.geometry import Point, Polygon, box
from shapely.ops import voronoi_diagram

from .interpolation_base import (
    BoundaryError,
    InsufficientStationsError,
    InterpolationResult,
    StationValue,
)

METHOD_NAME = "Thiessen polygons"

#: Half-width of the bounding box used to seed the Voronoi diagram. The box is
#: deliberately much larger than any realistic station spread so that every
#: station owns a cell before clipping.
_ENVELOPE_FACTOR = 100.0

#: Fraction of the station spread used to pad the display envelope. Drawn
#: cells without a boundary are clipped to this padded bounding box so the
#: layer stays at map scale instead of spanning the huge Voronoi envelope.
_DISPLAY_PAD_FRACTION = 0.5


def _bounding_polygon(stations: Sequence[StationValue]) -> Polygon:
    """Return a generous rectangle around all stations."""
    xs = [s.x for s in stations]
    ys = [s.y for s in stations]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    width = max(max_x - min_x, 1.0)
    height = max(max_y - min_y, 1.0)
    pad_x = width * _ENVELOPE_FACTOR
    pad_y = height * _ENVELOPE_FACTOR
    return box(min_x - pad_x, min_y - pad_y, max_x + pad_x, max_y + pad_y)


def station_envelope(stations: Sequence[StationValue]) -> Polygon:
    """Return a modest rectangle around the stations for drawing cells.

    :func:`voronoi_cells` spans a deliberately huge envelope so boundary
    clipping never loses area. When no boundary is given the drawn layer is
    clipped to this padded station bounding box instead, keeping the cells
    at map scale around the stations.
    """
    xs = [s.x for s in stations]
    ys = [s.y for s in stations]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    pad_x = max(max_x - min_x, 1.0) * _DISPLAY_PAD_FRACTION
    pad_y = max(max_y - min_y, 1.0) * _DISPLAY_PAD_FRACTION
    return box(min_x - pad_x, min_y - pad_y, max_x + pad_x, max_y + pad_y)


def thiessen_polygons(
    stations: Sequence[StationValue],
    boundary: Polygon,
) -> list[tuple[StationValue, Polygon]]:
    """Build one clipped Voronoi cell per station.

    :param stations: Station values in the analysis CRS.
    :param boundary: Analysis boundary polygon in the same CRS.
    :returns: ``(station, polygon)`` pairs in input order. The polygon is the
            station's Voronoi cell intersected with ``boundary``; it may be
            empty when the station lies outside the boundary and its cell does
            not reach inside.
    """
    if not stations:
        raise InsufficientStationsError("No stations to build polygons from")
    if boundary is None or boundary.is_empty:
        raise BoundaryError("Analysis boundary is empty")

    seeds = [Point(s.x, s.y) for s in stations]
    envelope = _bounding_polygon(stations)
    diagram = voronoi_diagram(
        _MultiPoint(seeds), envelope=envelope, edges=False
    )

    # voronoi_diagram does not guarantee output order matches input order, so
    # each cell is matched back to its nearest seed.
    cells: list[tuple[StationValue, Polygon]] = []
    for station, seed in zip(stations, seeds):
        cell = min(diagram.geoms, key=lambda poly: poly.distance(seed))
        cells.append((station, cell.intersection(boundary)))
    return cells


def _MultiPoint(seeds):  # noqa: N802 - keeps the call site compact
    from shapely.geometry import MultiPoint

    return MultiPoint(seeds)


def thiessen_average(
    stations: Sequence[StationValue],
    boundary: Polygon,
) -> InterpolationResult:
    """Compute the area-weighted catchment average over the boundary.

    :param stations: Station values in the analysis CRS.
    :param boundary: Analysis boundary polygon in the same CRS (projected).
    :returns: An :class:`InterpolationResult` with the weighted mean in
        ``value_mm`` and per-station areas in the report.
    :raises InsufficientStationsError: if no station inside or near the
        boundary carries a value.
    :raises BoundaryError: if the boundary is empty or has zero area.
    """
    if boundary is None or boundary.is_empty:
        raise BoundaryError("Analysis boundary is empty")
    if boundary.area <= 0.0:
        raise BoundaryError("Analysis boundary has zero area")

    valid = [s for s in stations if s.is_valid]
    if not valid:
        raise InsufficientStationsError(
            "No station has a rainfall value for the selected date"
        )

    cells = thiessen_polygons(valid, boundary)

    numerator = 0.0
    denominator = 0.0
    areas: dict[str, float] = {}
    for station, cell in cells:
        area = cell.area if not cell.is_empty else 0.0
        areas[station.station_id] = area
        if area > 0.0:
            numerator += area * station.rainfall_mm
            denominator += area

    if denominator <= 0.0:
        raise InsufficientStationsError(
            "No station's Thiessen cell intersects the boundary"
        )

    warnings: list[str] = []
    outside = [
        s.station_id
        for s, cell in cells
        if cell.is_empty or cell.area <= 0.0
    ]
    if outside:
        warnings.append(
            "Station(s) with no area inside the boundary: " + ", ".join(outside)
        )

    return InterpolationResult(
        method=METHOD_NAME,
        value_mm=numerator / denominator,
        report={
            "Valid stations": len(valid),
            "Boundary area": round(boundary.area, 4),
            "Cell areas": {k: round(v, 4) for k, v in areas.items()},
        },
        warnings=warnings,
    )


def voronoi_cells(
    stations: Sequence[StationValue],
) -> list[tuple[StationValue, Polygon]]:
    """Build one unclipped Voronoi cell per station.

    :param stations: Station values in the analysis CRS.
    :returns: ``(station, polygon)`` pairs in input order. The polygon is the
        station's raw Voronoi cell over the generous station envelope, with no
        boundary clipping applied.
    :raises InsufficientStationsError: if fewer than three stations are given
        (two points share one perpendicular bisector, so no three-sided cell
        structure exists).
    """
    if len(stations) < 3:
        raise InsufficientStationsError(
            "Drawing Thiessen polygons needs at least three stations"
        )
    seeds = [Point(s.x, s.y) for s in stations]
    envelope = _bounding_polygon(stations)
    diagram = voronoi_diagram(_MultiPoint(seeds), envelope=envelope, edges=False)
    # voronoi_diagram does not guarantee output order matches input order, so
    # each cell is matched back to its nearest seed.
    return [
        (station, min(diagram.geoms, key=lambda poly: poly.distance(seed)))
        for station, seed in zip(stations, seeds)
    ]
