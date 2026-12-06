"""Unit tests for the rainfall data model.

Run with the QGIS Python interpreter:
    python -m unittest discover -s tests -v
"""

import datetime as dt
import os
import sys
import unittest

# Allow running from the plugin root without installation.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.rainfall_model import (  # noqa: E402
    Observation,
    ObservationInterval,
    QualityFlag,
    RainfallDataset,
    Station,
    ValidationError,
)


class TestStation(unittest.TestCase):
    def test_valid_station(self):
        s = Station("S1", "Station One", 106.8, -6.2, "EPSG:4326", "manual")
        self.assertEqual(s.station_id, "S1")
        self.assertEqual(s.station_name, "Station One")
        self.assertAlmostEqual(s.x, 106.8)
        self.assertAlmostEqual(s.y, -6.2)
        self.assertEqual(s.crs_authid, "EPSG:4326")
        self.assertEqual(s.source, "manual")

    def test_station_id_is_stripped(self):
        s = Station("  S1  ", "Name", 1.0, 2.0)
        self.assertEqual(s.station_id, "S1")

    def test_empty_station_id_rejected(self):
        with self.assertRaises(ValidationError):
            Station("", "Name", 1.0, 2.0)

    def test_whitespace_station_id_rejected(self):
        with self.assertRaises(ValidationError):
            Station("   ", "Name", 1.0, 2.0)

    def test_name_defaults_to_id(self):
        s = Station("S1", "", 1.0, 2.0)
        self.assertEqual(s.station_name, "S1")

    def test_non_numeric_coordinates_rejected(self):
        with self.assertRaises(ValidationError):
            Station("S1", "Name", "abc", 2.0)

    def test_nan_coordinates_rejected(self):
        with self.assertRaises(ValidationError):
            Station("S1", "Name", float("nan"), 2.0)

    def test_empty_crs_rejected(self):
        with self.assertRaises(ValidationError):
            Station("S1", "Name", 1.0, 2.0, "")

    def test_station_is_immutable(self):
        s = Station("S1", "Name", 1.0, 2.0)
        with self.assertRaises(Exception):
            s.x = 5.0

    def test_with_coordinates_returns_copy(self):
        s = Station("S1", "Name", 1.0, 2.0)
        moved = s.with_coordinates(3.0, 4.0, "EPSG:32748")
        self.assertEqual(s.x, 1.0)
        self.assertEqual(moved.x, 3.0)
        self.assertEqual(moved.crs_authid, "EPSG:32748")

    def test_to_dict(self):
        s = Station("S1", "Name", 1.0, 2.0)
        d = s.to_dict()
        self.assertEqual(d["station_id"], "S1")
        self.assertEqual(d["x"], 1.0)


class TestObservation(unittest.TestCase):
    def test_valid_observation(self):
        o = Observation("S1", dt.datetime(2020, 1, 1), 12.5)
        self.assertEqual(o.station_id, "S1")
        self.assertAlmostEqual(o.rainfall_mm, 12.5)
        self.assertFalse(o.is_missing)

    def test_zero_rainfall_is_valid(self):
        o = Observation("S1", dt.datetime(2020, 1, 1), 0.0)
        self.assertAlmostEqual(o.rainfall_mm, 0.0)
        self.assertFalse(o.is_missing)

    def test_missing_rainfall_is_none_not_zero(self):
        o = Observation("S1", dt.datetime(2020, 1, 1), None)
        self.assertIsNone(o.rainfall_mm)
        self.assertTrue(o.is_missing)

    def test_empty_string_rainfall_is_missing(self):
        o = Observation("S1", dt.datetime(2020, 1, 1), "")
        self.assertIsNone(o.rainfall_mm)

    def test_negative_rainfall_rejected(self):
        with self.assertRaises(ValidationError):
            Observation("S1", dt.datetime(2020, 1, 1), -1.0)

    def test_non_numeric_rainfall_rejected(self):
        with self.assertRaises(ValidationError):
            Observation("S1", dt.datetime(2020, 1, 1), "abc")

    def test_comma_decimal_accepted(self):
        o = Observation("S1", dt.datetime(2020, 1, 1), "12,5")
        self.assertAlmostEqual(o.rainfall_mm, 12.5)

    def test_nan_rainfall_becomes_missing(self):
        o = Observation("S1", dt.datetime(2020, 1, 1), float("nan"))
        self.assertIsNone(o.rainfall_mm)

    def test_naive_timestamp_becomes_utc(self):
        o = Observation("S1", dt.datetime(2020, 1, 1, 12, 0), 1.0)
        self.assertIsNotNone(o.timestamp.tzinfo)
        self.assertEqual(o.timestamp.utcoffset(), dt.timedelta(0))

    def test_aware_timestamp_converted_to_utc(self):
        tz = dt.timezone(dt.timedelta(hours=7))
        o = Observation("S1", dt.datetime(2020, 1, 1, 12, 0, tzinfo=tz), 1.0)
        self.assertEqual(o.timestamp.hour, 5)

    def test_date_object_accepted(self):
        o = Observation("S1", dt.date(2020, 1, 1), 1.0)
        self.assertEqual(o.timestamp.year, 2020)

    def test_iso_string_accepted(self):
        o = Observation("S1", "2020-01-01T00:00:00", 1.0)
        self.assertEqual(o.timestamp.year, 2020)

    def test_invalid_timestamp_rejected(self):
        with self.assertRaises(ValidationError):
            Observation("S1", "not a date", 1.0)

    def test_interval_coercion(self):
        o = Observation("S1", dt.datetime(2020, 1, 1), 1.0, "hourly")
        self.assertIs(o.interval, ObservationInterval.HOURLY)

    def test_unknown_interval_preserved(self):
        o = Observation("S1", dt.datetime(2020, 1, 1), 1.0, "weekly")
        self.assertIs(o.interval, ObservationInterval.UNKNOWN)

    def test_quality_flag_coercion(self):
        o = Observation("S1", dt.datetime(2020, 1, 1), 1.0, quality_flag="suspect")
        self.assertIs(o.quality_flag, QualityFlag.SUSPECT)

    def test_key_is_station_and_timestamp(self):
        o = Observation("S1", dt.datetime(2020, 1, 1), 1.0)
        self.assertEqual(o.key, ("S1", o.timestamp))

    def test_to_dict(self):
        o = Observation("S1", dt.datetime(2020, 1, 1), 1.0)
        d = o.to_dict()
        self.assertEqual(d["station_id"], "S1")
        self.assertEqual(d["rainfall_mm"], 1.0)
        self.assertEqual(d["interval"], "daily")


class TestRainfallDataset(unittest.TestCase):
    def test_empty_dataset(self):
        ds = RainfallDataset()
        self.assertTrue(ds.is_empty())
        self.assertEqual(len(ds), 0)

    def test_add_station_and_observation(self):
        ds = RainfallDataset()
        ds.add_station(Station("S1", "One", 1.0, 2.0))
        ds.add_observation(Observation("S1", dt.datetime(2020, 1, 1), 5.0))
        self.assertFalse(ds.is_empty())
        self.assertEqual(len(ds), 1)
        self.assertEqual(ds.station_ids(), ["S1"])

    def test_observations_for_station(self):
        ds = RainfallDataset()
        ds.add_station(Station("S1", "One", 1.0, 2.0))
        ds.add_station(Station("S2", "Two", 3.0, 4.0))
        ds.add_observation(Observation("S1", dt.datetime(2020, 1, 1), 5.0))
        ds.add_observation(Observation("S2", dt.datetime(2020, 1, 1), 6.0))
        self.assertEqual(len(ds.observations_for("S1")), 1)
        self.assertEqual(ds.observations_for("S1")[0].rainfall_mm, 5.0)

    def test_timestamps_sorted_unique(self):
        ds = RainfallDataset()
        ds.add_station(Station("S1", "One", 1.0, 2.0))
        ds.add_observation(Observation("S1", dt.datetime(2020, 1, 2), 1.0))
        ds.add_observation(Observation("S1", dt.datetime(2020, 1, 1), 2.0))
        ds.add_observation(Observation("S1", dt.datetime(2020, 1, 2), 3.0))
        stamps = ds.timestamps()
        self.assertEqual(len(stamps), 2)
        self.assertLess(stamps[0], stamps[1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
