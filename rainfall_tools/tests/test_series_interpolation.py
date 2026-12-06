"""Unit tests for the series interpolation, series export and chart features.

Covers the three features added in this round:
1. drawing stations as one hull polygon connecting the outer stations,
2. ``station_series`` + ``SeriesInterpolationTask`` (interpolate all dates),
3. ``export_series_to_csv`` / ``export_series_to_excel`` and the chart
   ``plot_series`` / ``save_image`` helpers.

Numerical expectations are computed by hand in each test docstring.
"""

import datetime as dt
import os
import sys
import tempfile
import unittest

sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)

from rainfall_tools.core.rainfall_model import (  # noqa: E402
    Observation,
    RainfallDataset,
    Station,
)
from rainfall_tools.processing.dataset_bridge import station_series  # noqa: E402
from rainfall_tools.processing.interpolation_base import StationValue  # noqa: E402
from rainfall_tools.services.export_service import (  # noqa: E402
    export_series_to_csv,
    export_series_to_excel,
)
from rainfall_tools.tasks.interpolation_task import (  # noqa: E402
    SeriesInterpolationTask,
)


def station(sid, x, y, value):
    """Build a station value fixture."""
    return StationValue(sid, f"Station {sid}", x, y, value)


def make_dataset():
    """Three stations, three dates, one missing value.

    Station coordinates are already in the analysis CRS (EPSG:32748), so the
    stations are created with ``crs_authid="EPSG:32748"`` and no transform is
    needed.
    """
    dataset = RainfallDataset()
    dataset.add_station(Station("A", "Alpha", 100.0, 100.0, crs_authid="EPSG:32748"))
    dataset.add_station(Station("B", "Bravo", 500.0, 100.0, crs_authid="EPSG:32748"))
    dataset.add_station(Station("C", "Charlie", 300.0, 400.0, crs_authid="EPSG:32748"))
    day1 = dt.datetime(2026, 1, 1, 7, 0)
    day2 = dt.datetime(2026, 1, 2, 7, 0)
    day3 = dt.datetime(2026, 1, 3, 7, 0)
    dataset.add_observation(Observation("A", day1, 10.0))
    dataset.add_observation(Observation("B", day1, 20.0))
    dataset.add_observation(Observation("C", day1, 30.0))
    dataset.add_observation(Observation("A", day2, 5.0))
    dataset.add_observation(Observation("B", day2, None))
    dataset.add_observation(Observation("C", day2, 15.0))
    dataset.add_observation(Observation("A", day3, 2.0))
    dataset.add_observation(Observation("B", day3, 4.0))
    return dataset


class TestStationSeries(unittest.TestCase):
    def test_groups_by_date_and_sorts(self):
        series = station_series(make_dataset(), "EPSG:32748")
        self.assertEqual(
            list(series), ["2026-01-01", "2026-01-02", "2026-01-03"]
        )
        self.assertEqual(len(series["2026-01-01"]), 3)

    def test_missing_values_excluded(self):
        series = station_series(make_dataset(), "EPSG:32748")
        # Bravo is None on 2026-01-02, so only two values remain.
        self.assertEqual(len(series["2026-01-02"]), 2)
        ids = {value.station_id for value in series["2026-01-02"]}
        self.assertEqual(ids, {"A", "C"})

    def test_empty_dataset_gives_empty_series(self):
        self.assertEqual(station_series(RainfallDataset(), "EPSG:32748"), {})


class TestSeriesInterpolationTask(unittest.TestCase):
    def test_arithmetic_series(self):
        # Day 1: (10+20+30)/3 = 20; day 2: (5+15)/2 = 10; day 3: (2+4)/2 = 3.
        task = SeriesInterpolationTask(
            make_dataset(), "arithmetic", "EPSG:32748"
        )
        self.assertTrue(task.run())
        self.assertIsNone(task.error)
        self.assertAlmostEqual(task.series["2026-01-01"], 20.0)
        self.assertAlmostEqual(task.series["2026-01-02"], 10.0)
        self.assertAlmostEqual(task.series["2026-01-03"], 3.0)
        self.assertEqual(task.skipped, [])

    def test_thiessen_series_with_box_boundary(self):
        from shapely import wkt

        boundary = wkt.loads("POLYGON ((0 0, 600 0, 600 500, 0 500, 0 0))")
        task = SeriesInterpolationTask(
            make_dataset(),
            "thiessen",
            "EPSG:32748",
            boundary.wkt,
        )
        self.assertTrue(task.run())
        self.assertIsNone(task.error)
        self.assertEqual(len(task.series), 3)
        # Day 1 average must lie between the min and max station values.
        day1 = task.series["2026-01-01"]
        self.assertGreaterEqual(day1, 10.0)
        self.assertLessEqual(day1, 30.0)

    def test_empty_dataset_fails_with_message(self):
        task = SeriesInterpolationTask(RainfallDataset(), "arithmetic", "EPSG:32748")
        self.assertFalse(task.run())
        self.assertIn("no observations", task.error or "")


class TestSeriesExport(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.directory = self._tmp.name
        self.series = {"2026-01-01": 20.0, "2026-01-02": None, "2026-01-03": 3.0}

    def test_csv_content(self):
        path = export_series_to_csv(
            self.series, os.path.join(self.directory, "series.csv"),
            skipped=["2026-01-04"],
        )
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        self.assertEqual(lines[0], "date,average_mm")
        self.assertIn("2026-01-01,20.0", lines)
        self.assertIn("2026-01-02,", lines)
        self.assertIn("2026-01-03,3.0", lines)
        self.assertIn("# skipped: 2026-01-04", lines)

    def test_excel_content(self):
        path = export_series_to_excel(
            self.series, os.path.join(self.directory, "series.xlsx")
        )
        from openpyxl import load_workbook

        workbook = load_workbook(str(path))
        sheet = workbook.active
        rows = list(sheet.iter_rows(values_only=True))
        self.assertEqual(rows[0], ("date", "average_mm"))
        self.assertIn(("2026-01-01", 20.0), rows)
        self.assertIn(("2026-01-02", None), rows)


class TestStationPolygonLayer(unittest.TestCase):
    def test_hull_layer_is_one_polygon(self):
        from qgis.core import QgsVectorLayer

        from rainfall_tools.processing.raster_writer import (
            station_hull_map_layer,
        )

        stations = [
            station("A", 699163.0, 9314348.0, None),
            station("B", 710191.0, 9303250.0, 5.0),
            station("C", 705000.0, 9309000.0, 2.5),
        ]
        layer = station_hull_map_layer("s", stations, "EPSG:32748")
        self.assertIsInstance(layer, QgsVectorLayer)
        self.assertTrue(layer.isValid())
        self.assertEqual(layer.featureCount(), 1)
        self.assertEqual(layer.geometryType().name, "Polygon")
        feature = next(layer.getFeatures())
        self.assertGreater(feature.geometry().area(), 0.0)
        self.assertEqual(feature["station_count"], 3)

    def test_hull_layer_refuses_collinear_stations(self):
        from rainfall_tools.processing.raster_writer import (
            station_hull_map_layer,
        )

        stations = [
            station("A", 0.0, 0.0, None),
            station("B", 10.0, 10.0, None),
            station("C", 20.0, 20.0, None),
        ]
        with self.assertRaises(ValueError):
            station_hull_map_layer("s", stations, "EPSG:32748")


class TestSeriesChart(unittest.TestCase):
    def test_plot_series_and_save_image(self):
        from rainfall_tools.gui.chart_widget import RainfallChartWidget

        widget = RainfallChartWidget()
        count = widget.plot_series({"2026-01-01": 20.0, "2026-01-02": None})
        self.assertEqual(count, 1)

        path = os.path.join(tempfile.gettempdir(), "series_chart_test.png")
        try:
            saved = widget.save_image(path)
            self.assertTrue(os.path.isfile(saved))
            self.assertGreater(os.path.getsize(saved), 0)
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_save_image_without_plot_raises(self):
        from rainfall_tools.gui.chart_widget import RainfallChartWidget

        widget = RainfallChartWidget()
        with self.assertRaises(ValueError):
            widget.save_image(os.path.join(tempfile.gettempdir(), "nope.png"))


if __name__ == "__main__":
    unittest.main()
