"""Unit tests for the Phase 5 interpolation algorithms.

The numerical expectations are computed by hand in the docstring of each test,
independently of the implementation, per the plan's testing rules.
"""

import datetime as dt
import math
import os
import sys
import unittest

sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)

from rainfall_tools.processing import arithmetic_mean, idw, thiessen  # noqa: E402
from rainfall_tools.processing.dataset_bridge import (  # noqa: E402
    available_dates,
    station_values_for_date,
)
from rainfall_tools.processing.interpolation_base import (  # noqa: E402
    BoundaryError,
    InsufficientStationsError,
    StationValue,
)
from rainfall_tools.core.rainfall_model import (  # noqa: E402
    Observation,
    RainfallDataset,
    Station,
)


def station(sid, x, y, value):
    """Build a station value fixture."""
    return StationValue(sid, f"Station {sid}", x, y, value)


class TestArithmeticMean(unittest.TestCase):
    def test_mean_of_three(self):
        # (10 + 20 + 30) / 3 = 20
        result = arithmetic_mean.arithmetic_mean(
            [station("A", 0, 0, 10.0), station("B", 1, 1, 20.0), station("C", 2, 2, 30.0)]
        )
        self.assertAlmostEqual(result.value_mm, 20.0)
        self.assertEqual(result.report["Valid stations"], 3)

    def test_missing_excluded_and_counted(self):
        # (10 + 30) / 2 = 20, one station excluded
        result = arithmetic_mean.arithmetic_mean(
            [station("A", 0, 0, 10.0), station("B", 1, 1, None), station("C", 2, 2, 30.0)]
        )
        self.assertAlmostEqual(result.value_mm, 20.0)
        self.assertEqual(result.report["Valid stations"], 2)
        self.assertEqual(result.report["Excluded (missing)"], 1)
        self.assertTrue(result.warnings)

    def test_all_missing_raises(self):
        with self.assertRaises(InsufficientStationsError):
            arithmetic_mean.arithmetic_mean([station("A", 0, 0, None)])

    def test_single_station_is_itself(self):
        result = arithmetic_mean.arithmetic_mean([station("A", 0, 0, 7.5)])
        self.assertAlmostEqual(result.value_mm, 7.5)


class TestThiessen(unittest.TestCase):
    def test_single_station_takes_its_value(self):
        # One station: its cell covers the whole boundary, so the weighted
        # average equals the station value.
        from shapely.geometry import box

        boundary = box(0, 0, 100, 100)
        result = thiessen.thiessen_average(
            [station("A", 50, 50, 12.0)], boundary
        )
        self.assertAlmostEqual(result.value_mm, 12.0)

    def test_two_stations_symmetric_split(self):
        # Two stations at x=25 and x=75 in a 0..100 square. The Voronoi edge
        # falls at x=50, so each cell covers half the area and the weighted
        # average is (10 + 30) / 2 = 20.
        from shapely.geometry import box

        boundary = box(0, 0, 100, 100)
        result = thiessen.thiessen_average(
            [station("A", 25, 50, 10.0), station("B", 75, 50, 30.0)], boundary
        )
        self.assertAlmostEqual(result.value_mm, 20.0, places=6)

    def test_area_weighting_is_not_the_plain_mean(self):
        # Three stations on one line: A at x=10, B at x=50, C at x=90.
        # Voronoi edges fall at x=30 and x=70, so A's cell covers 30% of the
        # width, B's 40%, C's 30%. Weighted average =
        # 0.3*10 + 0.4*20 + 0.3*30 = 20. Now move A to x=0: edges at x=25 and
        # x=70 give A 25%, B 45%, C 30% -> 0.25*10 + 0.45*20 + 0.3*30 = 20.5.
        from shapely.geometry import box

        boundary = box(0, 0, 100, 100)
        result = thiessen.thiessen_average(
            [
                station("A", 0, 50, 10.0),
                station("B", 50, 50, 20.0),
                station("C", 90, 50, 30.0),
            ],
            boundary,
        )
        self.assertAlmostEqual(result.value_mm, 20.5, places=6)
        areas = result.report["Cell areas"]
        self.assertAlmostEqual(areas["A"], 2500.0, places=3)
        self.assertAlmostEqual(areas["B"], 4500.0, places=3)
        self.assertAlmostEqual(areas["C"], 3000.0, places=3)

    def test_cells_are_clipped_to_the_boundary(self):
        from shapely.geometry import box

        boundary = box(0, 0, 100, 100)
        cells = thiessen.thiessen_polygons(
            [station("A", 25, 50, 10.0), station("B", 75, 50, 30.0)], boundary
        )
        for _, polygon in cells:
            self.assertTrue(polygon.within(boundary) or polygon.equals(boundary))
        total = sum(polygon.area for _, polygon in cells)
        self.assertAlmostEqual(total, boundary.area, places=6)

    def test_station_outside_boundary_gets_no_area(self):
        from shapely.geometry import box

        boundary = box(0, 0, 100, 100)
        result = thiessen.thiessen_average(
            [station("A", 50, 50, 10.0), station("B", 500, 500, 99.0)], boundary
        )
        # B's cell does not reach the boundary; A dominates.
        self.assertAlmostEqual(result.value_mm, 10.0, places=6)
        self.assertTrue(any("B" in w for w in result.warnings))

    def test_empty_boundary_raises(self):
        with self.assertRaises(BoundaryError):
            thiessen.thiessen_average([station("A", 0, 0, 1.0)], None)

    def test_zero_area_boundary_raises(self):
        from shapely.geometry import Polygon

        with self.assertRaises(BoundaryError):
            thiessen.thiessen_average(
                [station("A", 0, 0, 1.0)], Polygon([(0, 0), (1, 0), (1, 0)])
            )

    def test_all_missing_raises(self):
        from shapely.geometry import box

        with self.assertRaises(InsufficientStationsError):
            thiessen.thiessen_average([station("A", 0, 0, None)], box(0, 0, 1, 1))


class TestIdw(unittest.TestCase):
    def test_one_station_is_constant(self):
        # With a single station every cell takes its value.
        stations = [station("A", 50, 50, 15.0)]
        grid = idw.idw_grid(stations, 0, 0, 100, 100, 10.0)
        self.assertAlmostEqual(float(grid[0, 0]), 15.0)
        self.assertAlmostEqual(float(grid[-1, -1]), 15.0)

    def test_equal_values_give_equal_surface(self):
        # All stations report 20 mm: every cell is 20 mm regardless of p.
        stations = [
            station("A", 10, 10, 20.0),
            station("B", 90, 10, 20.0),
            station("C", 50, 90, 20.0),
        ]
        grid = idw.idw_grid(stations, 0, 0, 100, 100, 25.0, power=2.0)
        self.assertTrue(abs(float(grid[2, 2]) - 20.0) < 1e-9)

    def test_exact_station_cell_takes_station_value(self):
        # The cell containing station A must return A's value exactly, even
        # though B is close by.
        stations = [station("A", 50, 50, 5.0), station("B", 60, 50, 500.0)]
        grid = idw.idw_grid(stations, 0, 0, 100, 100, 10.0)
        # Cell (5, 5) spans x 50..60, y 40..50; its centre is (55, 45).
        # Instead compute the value at A's own cell centre directly.
        value = idw.idw_value(50.0, 50.0, stations, power=2.0)
        self.assertAlmostEqual(value, 5.0)

    def test_symmetric_pair_averages(self):
        # Two equidistant stations, p=2: (10/1 + 30/1) / (1/1 + 1/1) = 20.
        stations = [station("A", 40, 50, 10.0), station("B", 60, 50, 30.0)]
        value = idw.idw_value(50.0, 50.0, stations, power=2.0)
        self.assertAlmostEqual(value, 20.0)

    def test_hand_computed_weighted_value(self):
        # Stations at distance 1 (value 10) and distance 2 (value 30), p=2:
        # (10/1 + 30/4) / (1/1 + 1/4) = 17.5 / 1.25 = 14.
        stations = [station("A", 49, 50, 10.0), station("B", 48, 50, 30.0)]
        value = idw.idw_value(50.0, 50.0, stations, power=2.0)
        self.assertAlmostEqual(value, 14.0)

    def test_power_changes_the_result(self):
        # Closer station dominates more strongly at p=4 than at p=1.
        stations = [station("A", 45, 50, 10.0), station("B", 55, 50, 30.0)]
        at_left = idw.idw_value(46.0, 50.0, stations, power=4.0)
        at_left_p1 = idw.idw_value(46.0, 50.0, stations, power=1.0)
        self.assertLess(at_left, at_left_p1)  # p=4 hugs A's value harder
        self.assertGreater(at_left, 10.0)

    def test_nearest_n_restricts_influence(self):
        # With nearest=1 only the closest station is used.
        stations = [
            station("A", 45, 50, 10.0),
            station("B", 55, 50, 30.0),
            station("C", 90, 90, 90.0),
        ]
        value = idw.idw_value(46.0, 50.0, stations, power=2.0, nearest=1)
        self.assertAlmostEqual(value, 10.0)

    def test_missing_stations_are_excluded(self):
        stations = [station("A", 0, 0, None), station("B", 10, 0, 25.0)]
        value = idw.idw_value(5.0, 0.0, stations, power=2.0)
        self.assertAlmostEqual(value, 25.0)

    def test_all_missing_raises_in_grid(self):
        with self.assertRaises(InsufficientStationsError):
            idw.idw_grid([station("A", 0, 0, None)], 0, 0, 10, 10, 1.0)

    def test_grid_shape_and_nan_free(self):
        stations = [station("A", 5, 5, 1.0), station("B", 15, 15, 2.0)]
        grid = idw.idw_grid(stations, 0, 0, 20, 20, 2.0)
        self.assertEqual(grid.shape, (10, 10))
        self.assertFalse(bool((grid != grid).any()))  # no NaN

    def test_partial_block_matches_full_grid(self):
        # Computing rows [2, 3, 7] separately must match the full grid.
        stations = [station("A", 5, 5, 1.0), station("B", 15, 15, 2.0)]
        full = idw.idw_grid(stations, 0, 0, 20, 20, 2.0)
        partial = idw.idw_grid(stations, 0, 0, 20, 20, 2.0, rows=[2, 3, 7])
        for out_row, src_row in enumerate([2, 3, 7]):
            for col in range(full.shape[1]):
                self.assertAlmostEqual(partial[out_row, col], full[src_row, col])


class TestDatasetBridge(unittest.TestCase):
    def test_values_for_date_transforms_coordinates(self):
        # Jakarta points in EPSG:4326 read back in UTM 48S: x must grow to
        # hundreds of thousands of metres.
        dataset = RainfallDataset()
        dataset.add_station(
            Station("A", "Alpha", 106.8, -6.2, crs_authid="EPSG:4326")
        )
        dataset.add_observation(
            Observation("A", dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc), 5.0)
        )
        values = station_values_for_date(dataset, dt.date(2024, 1, 1), "EPSG:32748")
        self.assertEqual(len(values), 1)
        self.assertGreater(values[0].x, 100_000)
        self.assertAlmostEqual(values[0].rainfall_mm, 5.0)

    def test_station_without_observation_is_omitted(self):
        dataset = RainfallDataset()
        dataset.add_station(Station("A", "Alpha", 106.8, -6.2))
        dataset.add_station(Station("B", "Beta", 107.0, -6.3))
        dataset.add_observation(
            Observation("A", dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc), 5.0)
        )
        values = station_values_for_date(dataset, dt.date(2024, 1, 1), "EPSG:32748")
        self.assertEqual([v.station_id for v in values], ["A"])

    def test_no_observations_raises(self):
        dataset = RainfallDataset()
        dataset.add_station(Station("A", "Alpha", 106.8, -6.2))
        with self.assertRaises(InsufficientStationsError):
            station_values_for_date(dataset, dt.date(2024, 1, 1), "EPSG:32748")

    def test_station_points_uses_every_added_station(self):
        # Draw-Thiessen works from coordinates alone: stations without any
        # observation still contribute their X/Y point.
        from rainfall_tools.processing.dataset_bridge import station_points

        dataset = RainfallDataset()
        dataset.add_station(
            Station("A", "Alpha", 106.8, -6.2, crs_authid="EPSG:4326")
        )
        dataset.add_station(
            Station("B", "Beta", 107.0, -6.3, crs_authid="EPSG:4326")
        )
        dataset.add_station(
            Station("C", "Gamma", 106.9, -6.1, crs_authid="EPSG:4326")
        )
        values = station_points(dataset, "EPSG:32748")
        self.assertEqual([v.station_id for v in values], ["A", "B", "C"])
        for value in values:
            self.assertIsNone(value.rainfall_mm)
            self.assertGreater(value.x, 100_000)

    def test_available_dates_sorted_and_unique(self):
        dataset = RainfallDataset()
        dataset.add_station(Station("A", "Alpha", 106.8, -6.2))
        for day in (3, 1, 2, 1):
            dataset.add_observation(
                Observation(
                    "A", dt.datetime(2024, 1, day, tzinfo=dt.timezone.utc), 1.0
                )
            )
        self.assertEqual(
            available_dates(dataset),
            [dt.date(2024, 1, 1), dt.date(2024, 1, 2), dt.date(2024, 1, 3)],
        )


class TestMultiPolygonBoundary(unittest.TestCase):
    """A boundary made of several checked features is a MultiPolygon.

    Its area must be the total of the parts, so the area-weighted average
    covers every checked polygon rather than only the largest one.
    """

    @staticmethod
    def _two_boxes():
        from shapely.geometry import MultiPolygon, box

        return MultiPolygon([box(0, 0, 100, 100), box(200, 0, 300, 100)])

    def test_boundary_area_is_the_sum_of_the_parts(self):
        # 100 x 100 twice = 20000.
        result = thiessen.thiessen_average(
            [station("A", 50, 50, 10.0)], self._two_boxes()
        )
        self.assertAlmostEqual(result.report["Boundary area"], 20000.0)

    def test_average_spans_every_part(self):
        # A owns the first box (10000 m2, 10 mm), B the second (10000 m2,
        # 30 mm): (10000*10 + 10000*30) / 20000 = 20.
        result = thiessen.thiessen_average(
            [station("A", 50, 50, 10.0), station("B", 250, 50, 30.0)],
            self._two_boxes(),
        )
        self.assertAlmostEqual(result.value_mm, 20.0)

    def test_station_outside_every_part_gets_no_area(self):
        # C sits far away, so its cell never reaches either box.
        result = thiessen.thiessen_average(
            [station("A", 50, 50, 10.0), station("C", 5000, 5000, 99.0)],
            self._two_boxes(),
        )
        self.assertAlmostEqual(result.value_mm, 10.0)
        self.assertAlmostEqual(result.report["Cell areas"]["C"], 0.0)

    def test_idw_grid_covers_the_whole_multipolygon_extent(self):
        # The grid must span both boxes, i.e. x from 0 to 300.
        from shapely.geometry import MultiPolygon, box

        boundary = MultiPolygon([box(0, 0, 100, 100), box(200, 0, 300, 100)])
        min_x, min_y, max_x, max_y = boundary.bounds
        self.assertEqual((min_x, min_y, max_x, max_y), (0.0, 0.0, 300.0, 100.0))
        grid = idw.idw_grid(
            [station("A", 50, 50, 10.0), station("B", 250, 50, 30.0)],
            min_x,
            min_y,
            max_x,
            max_y,
            10.0,
        )
        self.assertEqual(grid.shape, (10, 30))

    def test_thiessen_cells_write_to_geopackage(self):
        # Regression: cells clipped against a multipolygon boundary are
        # MultiPolygons; the GeoPackage writer must accept them. A single
        # station between the two boxes owns a cell that covers both, so its
        # clipped cell is a MultiPolygon with two parts.
        import tempfile

        from qgis.core import QgsVectorLayer

        from rainfall_tools.processing.raster_writer import write_thiessen_layer

        cells = thiessen.thiessen_polygons(
            [station("A", 150, 50, 10.0)],
            self._two_boxes(),
        )
        self.assertEqual(len(cells), 1)
        self.assertEqual(cells[0][1].geom_type, "MultiPolygon")
        handle, path = tempfile.mkstemp(suffix=".gpkg")
        os.close(handle)
        os.remove(path)  # the writer must create the file itself
        try:
            layer_name = write_thiessen_layer(path, cells, "EPSG:32748")
            layer = QgsVectorLayer(f"{path}|layername={layer_name}", "t", "ogr")
            self.assertTrue(layer.isValid())
            self.assertEqual(layer.featureCount(), 1)
            self.assertEqual(
                layer.wkbType().name, "MultiPolygon"
            )
            del layer  # release the file handle before removing
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_voronoi_cells_are_unclipped(self):
        # Raw Voronoi cells span the generous envelope, far beyond the
        # boundary boxes; only the clipped variant respects the boundary.
        cells = thiessen.voronoi_cells(
            [
                station("A", 50, 50, 10.0),
                station("B", 250, 50, 30.0),
                station("C", 150, 250, 20.0),
            ]
        )
        self.assertEqual(len(cells), 3)
        self.assertEqual(
            {s.station_id for s, _ in cells}, {"A", "B", "C"}
        )
        for _, cell in cells:
            self.assertGreater(cell.area, 10000.0)

    def test_voronoi_cells_need_three_stations(self):
        with self.assertRaises(InsufficientStationsError):
            thiessen.voronoi_cells([station("A", 50, 50, 10.0)])
        with self.assertRaises(InsufficientStationsError):
            thiessen.voronoi_cells(
                [station("A", 50, 50, 10.0), station("B", 250, 50, 30.0)]
            )

    def test_voronoi_cells_use_all_stations_without_rainfall(self):
        # The draw feature works from coordinates alone: missing rainfall
        # (None) must not drop a station from the cells.
        cells = thiessen.voronoi_cells(
            [
                station("A", 0, 0, None),
                station("B", 100, 0, None),
                station("C", 50, 100, None),
            ]
        )
        self.assertEqual(len(cells), 3)
        self.assertEqual({s.station_id for s, _ in cells}, {"A", "B", "C"})
        for _, cell in cells:
            self.assertGreater(cell.area, 0.0)

    def test_clipped_boundary_is_voronoi_intersect_checked_features(self):
        # The drawn boundary layer = checked features ∩ Voronoi cells: the
        # union of the clipped pieces equals the checked union itself.
        from shapely.geometry import box
        from shapely.ops import unary_union

        boundary = unary_union([box(0, 0, 100, 100), box(200, 0, 300, 100)])
        cells = thiessen.voronoi_cells(
            [
                station("A", 50, 50, 10.0),
                station("B", 250, 50, 30.0),
                station("C", 150, 250, 20.0),
            ]
        )
        clipped = [cell.intersection(boundary) for _, cell in cells]
        reassembled = unary_union(clipped)
        self.assertAlmostEqual(reassembled.area, boundary.area, places=6)
        # And each piece stays inside its own box.
        for piece in clipped:
            self.assertLessEqual(piece.area, 10000.0 + 1e-6)

    def test_station_envelope_contains_every_station(self):
        # The padded envelope is the drawn-cell clip box when no boundary is
        # ticked, so every station must sit inside it.
        from shapely.geometry import Point

        stations = [
            station("A", 50, 50, 10.0),
            station("B", 250, 50, 30.0),
            station("C", 150, 250, 20.0),
        ]
        envelope = thiessen.station_envelope(stations)
        for s in stations:
            self.assertTrue(
                envelope.covers(Point(s.x, s.y)),
                f"station {s.station_id} outside the envelope",
            )

    def test_drawn_cells_stay_within_station_envelope(self):
        # Regression: without a boundary the drawn cells were continent-sized
        # because the raw Voronoi envelope is 100x the station spread. The
        # draw path clips cells to the padded station envelope instead.
        stations = [
            station("A", 50, 50, 10.0),
            station("B", 250, 50, 30.0),
            station("C", 150, 250, 20.0),
        ]
        envelope = thiessen.station_envelope(stations)
        cells = thiessen.voronoi_cells(stations)
        drawn = [cell.intersection(envelope) for _, cell in cells]
        for piece in drawn:
            self.assertFalse(piece.is_empty)
            self.assertLessEqual(piece.area, envelope.area + 1e-6)
            min_x, min_y, max_x, max_y = piece.bounds
            e_min_x, e_min_y, e_max_x, e_max_y = envelope.bounds
            self.assertGreaterEqual(min_x, e_min_x - 1e-6)
            self.assertGreaterEqual(min_y, e_min_y - 1e-6)
            self.assertLessEqual(max_x, e_max_x + 1e-6)
            self.assertLessEqual(max_y, e_max_y + 1e-6)
        # The pieces still cover the envelope: every station keeps area.
        from shapely.ops import unary_union

        self.assertAlmostEqual(
            unary_union(drawn).area, envelope.area, places=4
        )

    def test_thiessen_map_layer_defaults_to_half_opacity(self):
        # Drawn Thiessen polygons render 50% transparent by default so the
        # map underneath stays visible.
        from qgis.core import QgsVectorLayer

        from rainfall_tools.processing.raster_writer import thiessen_map_layer

        cells = thiessen.voronoi_cells(
            [
                station("A", 50, 50, 10.0),
                station("B", 250, 50, 30.0),
                station("C", 150, 250, 20.0),
            ]
        )
        layer = thiessen_map_layer("t", cells, "EPSG:32748")
        self.assertIsInstance(layer, QgsVectorLayer)
        self.assertTrue(layer.isValid())
        self.assertAlmostEqual(layer.opacity(), 0.5, places=6)
        self.assertEqual(layer.featureCount(), 3)

    def test_thiessen_map_layer_opacity_override(self):
        from rainfall_tools.processing.raster_writer import thiessen_map_layer

        cells = thiessen.voronoi_cells(
            [
                station("A", 50, 50, 10.0),
                station("B", 250, 50, 30.0),
                station("C", 150, 250, 20.0),
            ]
        )
        layer = thiessen_map_layer("t", cells, "EPSG:32748", opacity=1.0)
        self.assertAlmostEqual(layer.opacity(), 1.0, places=6)

    def test_station_map_layer_has_every_station(self):
        from qgis.core import QgsVectorLayer

        from rainfall_tools.processing.raster_writer import station_map_layer

        stations = [
            station("A", 699163.0, 9314348.0, None),
            station("B", 710191.0, 9303250.0, 5.0),
        ]
        layer = station_map_layer("s", stations, "EPSG:32748")
        self.assertIsInstance(layer, QgsVectorLayer)
        self.assertTrue(layer.isValid())
        self.assertEqual(layer.featureCount(), 2)
        self.assertEqual(layer.geometryType().name, "Point")
        ids = [
            f["station_id"] for f in layer.getFeatures()
        ]
        self.assertEqual(ids, ["A", "B"])
        first = next(layer.getFeatures())
        self.assertIsNone(first["rainfall_mm"])


class TestIdwBoundaryMask(unittest.TestCase):
    def test_raster_masks_cells_outside_boundary(self):
        # The boundary ends at x=44, so the snapped extent runs to x=50 and
        # the last column (centre x=45) must be nodata in the GeoTIFF.
        import tempfile

        from osgeo import gdal
        from shapely.geometry import box

        from rainfall_tools.tasks.interpolation_task import InterpolationTask

        dataset = RainfallDataset()
        dataset.add_station(
            Station("A", "Alpha", 25.0, 50.0, crs_authid="EPSG:32748")
        )
        dataset.add_station(
            Station("B", "Beta", 75.0, 50.0, crs_authid="EPSG:32748")
        )
        dataset.add_observation(Observation("A", dt.datetime(2024, 1, 1), 10.0))
        dataset.add_observation(Observation("B", dt.datetime(2024, 1, 1), 30.0))

        with tempfile.TemporaryDirectory() as tmp:
            tif = os.path.join(tmp, "idw.tif")
            task = InterpolationTask(
                dataset,
                dt.date(2024, 1, 1),
                "idw",
                "EPSG:32748",
                box(0.0, 0.0, 44.0, 100.0).wkt,
                cell_size=10.0,
                raster_path=tif,
            )
            self.assertTrue(task.run())
            self.assertIsNone(task.error)

            raster = gdal.Open(tif)
            self.assertIsNotNone(raster)
            band = raster.GetRasterBand(1)
            array = band.ReadAsArray()
            nodata = band.GetNoDataValue()
            raster = None
            self.assertEqual(array.shape, (10, 5))
            self.assertNotEqual(float(array[5, 3]), nodata)
            self.assertEqual(float(array[5, 4]), nodata)

            # The catchment average only uses in-boundary cells.
            self.assertIsNotNone(task.result.value_mm)
            self.assertGreater(task.result.value_mm, 10.0)
            self.assertLess(task.result.value_mm, 30.0)

    def test_idw_all_nodata_grid_raises_clear_error(self):
        # Regression: a cell size larger than the boundary (e.g. 100 "map
        # units" against a geographic CRS boundary of a fraction of a degree)
        # collapsed the grid to one cell whose centre fell outside, so the
        # GeoTIFF was written as all nodata and showed nothing. The task must
        # fail with a clear message instead.
        from shapely.geometry import box

        from rainfall_tools.tasks.interpolation_task import InterpolationTask

        dataset = RainfallDataset()
        dataset.add_station(
            Station("A", "Alpha", 106.80, -6.20, crs_authid="EPSG:4326")
        )
        dataset.add_station(
            Station("B", "Beta", 106.90, -6.30, crs_authid="EPSG:4326")
        )
        dataset.add_observation(Observation("A", dt.datetime(2024, 1, 1), 10.0))
        dataset.add_observation(Observation("B", dt.datetime(2024, 1, 1), 30.0))

        task = InterpolationTask(
            dataset,
            dt.date(2024, 1, 1),
            "idw",
            "EPSG:4326",
            box(106.70, -6.40, 106.95, -6.15).wkt,
            cell_size=100.0,
        )
        self.assertFalse(task.run())
        self.assertIsNotNone(task.error)
        self.assertIn("No IDW cell falls inside the boundary", task.error)


if __name__ == "__main__":
    unittest.main()
