"""Background interpolation task.

Runs the selected interpolation method on a QGIS worker thread. The task never
touches widgets: results are stored on the task object and read from the
``taskCompleted`` signal on the main thread, mirroring :mod:`download_task`.
"""

from __future__ import annotations

import datetime as _dt
from typing import Optional

from qgis.core import QgsTask

from ..core.rainfall_model import RainfallDataset
from ..processing import idw, thiessen
from ..processing.arithmetic_mean import arithmetic_mean
from ..processing.interpolation_base import (
    InsufficientStationsError,
    InterpolationError,
    InterpolationResult,
    StationValue,
)
from ..processing.dataset_bridge import station_values_for_date

#: Progress fractions handed to :meth:`QgsTask.setProgress`.
PROGRESS_COLLECTED = 10.0
PROGRESS_COMPUTED = 70.0
PROGRESS_WRITTEN = 95.0


class InterpolationTask(QgsTask):
    """Run one interpolation in the background.

    :param dataset: The rainfall dataset to interpolate.
    :param date: Calendar date whose observations are used.
    :param method: ``"arithmetic"``, ``"thiessen"`` or ``"idw"``.
    :param analysis_authid: Projected CRS authority id for distances and areas.
    :param boundary_geometry: Optional WKT of the boundary, already
        transformed into ``analysis_authid``. May be a polygon or a
        multipolygon; a multipolygon's area is the sum of its parts. Required
        for Thiessen; optional for IDW clipping; ignored for the mean.
    :param power: IDW power parameter.
    :param nearest: IDW nearest-N parameter (``0`` = all).
    :param cell_size: IDW output cell size in analysis-CRS units.
    :param raster_path: Optional GeoTIFF output path for IDW.
    :param gpkg_path: Optional GeoPackage output path.
    """

    def __init__(
        self,
        dataset: RainfallDataset,
        date: _dt.date,
        method: str,
        analysis_authid: str,
        boundary_geometry=None,
        *,
        power: float = 2.0,
        nearest: int = 0,
        cell_size: float = 100.0,
        raster_path: str = "",
        gpkg_path: str = "",
        description: str = "",
    ) -> None:
        label = description or f"Interpolate rainfall ({method}, {date.isoformat()})"
        super().__init__(label, QgsTask.Flag.CanCancel)
        self.dataset = dataset
        self.date = date
        self.method = method
        self.analysis_authid = analysis_authid
        self.boundary_geometry = boundary_geometry
        self.power = float(power)
        self.nearest = int(nearest)
        self.cell_size = float(cell_size)
        self.raster_path = raster_path
        self.gpkg_path = gpkg_path

        #: Populated on success.
        self.result: Optional[InterpolationResult] = None
        #: Populated on failure.
        self.error: Optional[str] = None

    # -- QgsTask interface ------------------------------------------------

    def run(self) -> bool:
        """Perform the interpolation. Executed on a worker thread."""
        try:
            self._run_checked()
        except InterpolationError as exc:
            self.error = str(exc)
            return False
        except Exception as exc:  # noqa: BLE001 - surface anything unexpected
            self.error = f"Unexpected error during interpolation: {exc}"
            return False
        return not self.isCanceled()

    def _run_checked(self) -> None:
        values = station_values_for_date(
            self.dataset, self.date, self.analysis_authid
        )
        self.setProgress(PROGRESS_COLLECTED)
        self._check_cancelled()

        if self.method == "arithmetic":
            self.result = arithmetic_mean(values)
            self.setProgress(PROGRESS_COMPUTED)
        elif self.method == "thiessen":
            self._run_thiessen(values)
        elif self.method == "idw":
            self._run_idw(values)
        else:
            raise InterpolationError(f"Unknown method {self.method!r}")

        self.setProgress(PROGRESS_WRITTEN)
        self.setProgress(100.0)

    def _boundary_polygon(self):
        """Parse :attr:`boundary_geometry` WKT into a shapely geometry."""
        from shapely import wkt

        if not self.boundary_geometry:
            return None
        return wkt.loads(self.boundary_geometry)

    def _run_thiessen(self, values: list[StationValue]) -> None:
        if not self.boundary_geometry:
            raise InterpolationError("Thiessen interpolation needs a boundary")
        boundary = self._boundary_polygon()
        cells = thiessen.thiessen_polygons(values, boundary)
        self.setProgress(PROGRESS_COMPUTED)
        self._check_cancelled()
        self.result = thiessen.thiessen_average(values, boundary)
        self.result.report["Cells written"] = sum(
            1 for _, polygon in cells if not polygon.is_empty
        )
        if self.gpkg_path:
            from ..processing.raster_writer import write_thiessen_layer

            write_thiessen_layer(self.gpkg_path, cells, self.analysis_authid)
            self.result.report["GeoPackage"] = self.gpkg_path

    def _run_idw(self, values: list[StationValue]) -> None:
        import math

        import numpy as np

        if not self.boundary_geometry:
            raise InterpolationError("IDW interpolation needs a boundary to clip to")
        boundary = self._boundary_polygon()
        min_x, min_y, max_x, max_y = boundary.bounds
        # Snap the extent out to whole cells so the boundary is fully covered.
        min_x = math.floor(min_x / self.cell_size) * self.cell_size
        min_y = math.floor(min_y / self.cell_size) * self.cell_size
        max_x = math.ceil(max_x / self.cell_size) * self.cell_size
        max_y = math.ceil(max_y / self.cell_size) * self.cell_size

        grid = idw.idw_grid(
            values,
            min_x,
            min_y,
            max_x,
            max_y,
            self.cell_size,
            power=self.power,
            nearest=self.nearest,
        )
        self._mask_outside_boundary(grid, min_x, min_y, max_x, max_y, boundary)
        self.setProgress(PROGRESS_COMPUTED)
        self._check_cancelled()

        # Catchment average: mean of the cells whose centre falls inside the
        # boundary (cells outside were masked to NaN above).
        inside_values = grid[~np.isnan(grid)]
        if not inside_values.size:
            raise InterpolationError(
                "No IDW cell falls inside the boundary. The cell size "
                f"({self.cell_size:g}) is larger than the boundary in the "
                f"analysis CRS ({self.analysis_authid}), or the boundary "
                "does not overlap the grid. Use a projected CRS and a "
                "smaller cell size."
            )
        self.result = self.result or InterpolationResult(method=idw.METHOD_NAME)
        self.result.value_mm = float(inside_values.mean())

        if self.raster_path:
            from ..processing.raster_writer import write_idw_raster

            write_idw_raster(
                self.raster_path,
                grid,
                min_x,
                max_y,
                self.cell_size,
                self.analysis_authid,
            )
            self.result.report["GeoTIFF"] = self.raster_path

        self.result.report["Cell size"] = self.cell_size
        self.result.report["Grid"] = f"{grid.shape[1]} x {grid.shape[0]} cells"

    def _mask_outside_boundary(
        self, grid, min_x, min_y, max_x, max_y, boundary
    ) -> None:
        """Set every cell whose centre lies outside the boundary to NaN."""
        import numpy as np
        from shapely.geometry import Point
        from shapely.prepared import prep

        prepared = prep(boundary)
        rows, cols = grid.shape
        centres_x = min_x + (np.arange(cols) + 0.5) * self.cell_size
        centres_y = max_y - (np.arange(rows) + 0.5) * self.cell_size
        for i, y in enumerate(centres_y):
            for j, x in enumerate(centres_x):
                if np.isnan(grid[i, j]):
                    continue
                if not prepared.contains(Point(x, y)):
                    grid[i, j] = np.nan

    def _check_cancelled(self) -> None:
        if self.isCanceled():
            raise InterpolationError("Interpolation cancelled")

    def finished(self, result: bool) -> None:
        """Called on the main thread once :meth:`run` returns."""
        # The widget reacts to taskCompleted/taskTerminated; nothing to do here.


class SeriesInterpolationTask(QgsTask):
    """Run the selected method for every date in the dataset.

    Produces one catchment-average value per date. Dataset interpolation is
    limited to the arithmetic mean and Thiessen methods; Thiessen needs a
    boundary.

    :param dataset: The rainfall dataset to interpolate.
    :param method: ``"arithmetic"`` or ``"thiessen"``.
    :param analysis_authid: Projected CRS authority id for distances and areas.
    :param boundary_geometry: Optional WKT of the boundary in the analysis CRS.
        Required for Thiessen.
    """

    def __init__(
        self,
        dataset: RainfallDataset,
        method: str,
        analysis_authid: str,
        boundary_geometry=None,
        *,
        description: str = "",
    ) -> None:
        label = description or f"Interpolate rainfall series ({method})"
        super().__init__(label, QgsTask.Flag.CanCancel)
        self.dataset = dataset
        self.method = method
        self.analysis_authid = analysis_authid
        self.boundary_geometry = boundary_geometry

        #: ``{iso_date: average_mm}`` for every date that had enough data.
        self.series: dict[str, Optional[float]] = {}
        #: Dates skipped because no station had a usable value.
        self.skipped: list[str] = []
        #: Populated on failure.
        self.error: Optional[str] = None

    def run(self) -> bool:
        """Interpolate every date. Executed on a worker thread."""
        try:
            self._run_checked()
        except InterpolationError as exc:
            self.error = str(exc)
            return False
        except Exception as exc:  # noqa: BLE001 - surface anything unexpected
            self.error = f"Unexpected error during interpolation: {exc}"
            return False
        return not self.isCanceled()

    def _run_checked(self) -> None:
        from ..processing.dataset_bridge import station_series

        series = station_series(self.dataset, self.analysis_authid)
        if not series:
            raise InterpolationError(
                "The dataset has no observations to interpolate."
            )

        boundary = None
        if self.boundary_geometry:
            from shapely import wkt

            boundary = wkt.loads(self.boundary_geometry)

        dates = list(series)
        for index, date_text in enumerate(dates):
            self._check_cancelled()
            values = series[date_text]
            try:
                self.series[date_text] = self._one_date(values, boundary)
            except InsufficientStationsError:
                self.skipped.append(date_text)
            self.setProgress(100.0 * (index + 1) / len(dates))

    def _one_date(self, values, boundary):
        """Interpolate one date's station values."""
        if self.method == "arithmetic":
            return arithmetic_mean(values).value_mm
        if self.method == "thiessen":
            if boundary is None:
                raise InterpolationError(
                    "Thiessen interpolation needs a boundary"
                )
            return thiessen.thiessen_average(values, boundary).value_mm
        raise InterpolationError(f"Unknown method {self.method!r}")

    def _check_cancelled(self) -> None:
        if self.isCanceled():
            raise InterpolationError("Interpolation cancelled")

    def finished(self, result: bool) -> None:
        """Called on the main thread once :meth:`run` returns."""
        # The widget reacts to taskCompleted/taskTerminated; nothing to do here.
