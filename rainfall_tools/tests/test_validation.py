"""Unit tests for validation rules and date utilities."""

import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.date_utils import (  # noqa: E402
    date_range,
    is_valid_range,
    parse_date,
    parse_datetime,
    to_excel_serial,
)
from core.rainfall_model import Observation, RainfallDataset, Station  # noqa: E402
from core.validation import (  # noqa: E402
    Severity,
    find_conflicting_stations,
    validate_coordinates,
    validate_dataset,
    validate_observation,
    validate_station,
)


class TestCoordinateValidation(unittest.TestCase):
    def test_valid_geographic_coordinates(self):
        report = validate_coordinates(106.8, -6.2, "EPSG:4326")
        self.assertFalse(report.has_errors)

    def test_longitude_out_of_range(self):
        report = validate_coordinates(200.0, -6.2, "EPSG:4326")
        self.assertTrue(report.has_errors)
        self.assertEqual(report.errors[0].code, "longitude_out_of_range")

    def test_latitude_out_of_range(self):
        report = validate_coordinates(106.8, 95.0, "EPSG:4326")
        self.assertTrue(report.has_errors)
        self.assertEqual(report.errors[0].code, "latitude_out_of_range")

    def test_boundary_values_accepted(self):
        report = validate_coordinates(180.0, 90.0, "EPSG:4326")
        self.assertFalse(report.has_errors)

    def test_null_island_warning(self):
        report = validate_coordinates(0.0, 0.0, "EPSG:4326")
        self.assertFalse(report.has_errors)
        self.assertEqual(len(report.warnings), 1)
        self.assertEqual(report.warnings[0].code, "null_island")

    def test_projected_coordinates_not_range_checked(self):
        report = validate_coordinates(700000.0, 9300000.0, "EPSG:32748")
        self.assertFalse(report.has_errors)

    def test_non_numeric_coordinates(self):
        report = validate_coordinates("abc", 1.0, "EPSG:4326")
        self.assertTrue(report.has_errors)
        self.assertEqual(report.errors[0].code, "invalid_coordinates")

    def test_nan_coordinates(self):
        report = validate_coordinates(float("nan"), 1.0, "EPSG:4326")
        self.assertTrue(report.has_errors)


class TestStationValidation(unittest.TestCase):
    def test_valid_station(self):
        report = validate_station(Station("S1", "One", 106.8, -6.2))
        self.assertFalse(report.has_errors)

    def test_invalid_station_coordinates(self):
        report = validate_station(Station("S1", "One", 500.0, -6.2))
        self.assertTrue(report.has_errors)


class TestObservationValidation(unittest.TestCase):
    def test_missing_rainfall_is_info_not_error(self):
        report = validate_observation(
            Observation("S1", dt.datetime(2020, 1, 1), None)
        )
        self.assertFalse(report.has_errors)
        self.assertEqual(report.infos[0].code, "missing_rainfall")

    def test_zero_rainfall_is_clean(self):
        report = validate_observation(
            Observation("S1", dt.datetime(2020, 1, 1), 0.0)
        )
        self.assertTrue(report.is_clean)


class TestDatasetValidation(unittest.TestCase):
    def _dataset(self):
        ds = RainfallDataset()
        ds.add_station(Station("S1", "One", 106.8, -6.2))
        ds.add_station(Station("S2", "Two", 107.0, -6.5))
        ds.add_observation(Observation("S1", dt.datetime(2020, 1, 1), 10.0))
        ds.add_observation(Observation("S2", dt.datetime(2020, 1, 1), 20.0))
        return ds

    def test_clean_dataset(self):
        report = validate_dataset(self._dataset())
        self.assertFalse(report.has_errors)

    def test_duplicate_observation_detected(self):
        ds = self._dataset()
        ds.add_observation(Observation("S1", dt.datetime(2020, 1, 1), 99.0))
        report = validate_dataset(ds)
        self.assertTrue(report.has_errors)
        self.assertIn("duplicate_observation", [e.code for e in report.errors])

    def test_unknown_station_detected(self):
        ds = self._dataset()
        ds.add_observation(Observation("GHOST", dt.datetime(2020, 1, 1), 1.0))
        report = validate_dataset(ds)
        self.assertIn("unknown_station", [e.code for e in report.errors])

    def test_mixed_crs_warning(self):
        ds = self._dataset()
        ds.add_station(Station("S3", "Three", 700000.0, 9300000.0, "EPSG:32748"))
        report = validate_dataset(ds)
        self.assertIn("mixed_crs", [w.code for w in report.warnings])

    def test_report_summary(self):
        report = validate_dataset(self._dataset())
        self.assertIn("error(s)", report.summary())


class TestConflictingStations(unittest.TestCase):
    def test_no_conflict(self):
        stations = [
            Station("S1", "One", 106.8, -6.2),
            Station("S2", "Two", 107.0, -6.5),
        ]
        self.assertEqual(find_conflicting_stations(stations), [])

    def test_conflict_detected(self):
        stations = [
            Station("S1", "One", 106.8, -6.2),
            Station("S1", "One", 107.0, -6.5),
        ]
        conflicts = find_conflicting_stations(stations)
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0][0], "S1")

    def test_same_coordinates_no_conflict(self):
        stations = [
            Station("S1", "One", 106.8, -6.2),
            Station("S1", "One", 106.8, -6.2),
        ]
        self.assertEqual(find_conflicting_stations(stations), [])


class TestDateUtils(unittest.TestCase):
    def test_parse_iso_date(self):
        self.assertEqual(parse_date("2020-01-15"), dt.date(2020, 1, 15))

    def test_parse_day_first(self):
        self.assertEqual(parse_date("15/01/2020"), dt.date(2020, 1, 15))

    def test_parse_day_first_dash(self):
        self.assertEqual(parse_date("15-01-2020"), dt.date(2020, 1, 15))

    def test_parse_compact(self):
        self.assertEqual(parse_date("20200115"), dt.date(2020, 1, 15))

    def test_parse_datetime_with_time(self):
        result = parse_datetime("2020-01-15 14:30")
        self.assertEqual(result.hour, 14)
        self.assertEqual(result.minute, 30)

    def test_parse_datetime_object(self):
        moment = dt.datetime(2020, 1, 15, 8, 0)
        self.assertEqual(parse_datetime(moment), moment)

    def test_parse_date_object(self):
        self.assertEqual(parse_datetime(dt.date(2020, 1, 15)), dt.datetime(2020, 1, 15))

    def test_parse_excel_serial(self):
        # Excel serial 43845 is 2020-01-15.
        self.assertEqual(parse_date(43845), dt.date(2020, 1, 15))

    def test_excel_serial_roundtrip(self):
        moment = dt.datetime(2020, 1, 15)
        self.assertEqual(parse_datetime(to_excel_serial(moment)), moment)

    def test_empty_returns_none(self):
        self.assertIsNone(parse_datetime(None))
        self.assertIsNone(parse_datetime(""))
        self.assertIsNone(parse_datetime("   "))

    def test_invalid_date_raises(self):
        with self.assertRaises(ValueError):
            parse_datetime("not a date")

    def test_date_range(self):
        days = list(date_range(dt.date(2020, 1, 1), dt.date(2020, 1, 3)))
        self.assertEqual(len(days), 3)

    def test_date_range_invalid(self):
        with self.assertRaises(ValueError):
            list(date_range(dt.date(2020, 1, 3), dt.date(2020, 1, 1)))

    def test_is_valid_range(self):
        self.assertTrue(is_valid_range("2020-01-01", "2020-01-31"))
        self.assertFalse(is_valid_range("2020-01-31", "2020-01-01"))
        self.assertFalse(is_valid_range("bad", "2020-01-01"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
