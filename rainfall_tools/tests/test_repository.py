"""Unit tests for the in-memory rainfall repository."""

import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.rainfall_model import (  # noqa: E402
    DuplicateStationError,
    Observation,
    RainfallDataset,
    Station,
    UnknownStationError,
    ValidationError,
)
from core.rainfall_repository import InMemoryRainfallRepository  # noqa: E402


def make_station(sid="S1", x=106.8, y=-6.2, crs="EPSG:4326"):
    return Station(sid, f"Station {sid}", x, y, crs)


def make_obs(sid="S1", day=1, rain=10.0):
    return Observation(sid, dt.datetime(2020, 1, day), rain)


class TestStationManagement(unittest.TestCase):
    def setUp(self):
        self.repo = InMemoryRainfallRepository()

    def test_add_and_get_station(self):
        self.repo.add_station(make_station())
        station = self.repo.get_station("S1")
        self.assertIsNotNone(station)
        self.assertEqual(station.station_name, "Station S1")

    def test_get_missing_station_returns_none(self):
        self.assertIsNone(self.repo.get_station("nope"))

    def test_duplicate_station_rejected(self):
        self.repo.add_station(make_station())
        with self.assertRaises(DuplicateStationError):
            self.repo.add_station(make_station())

    def test_duplicate_station_replace(self):
        self.repo.add_station(make_station())
        self.repo.add_station(make_station(x=107.0), replace=True)
        self.assertAlmostEqual(self.repo.get_station("S1").x, 107.0)

    def test_stations_preserve_insertion_order(self):
        for sid in ("S3", "S1", "S2"):
            self.repo.add_station(make_station(sid))
        self.assertEqual([s.station_id for s in self.repo.stations()], ["S3", "S1", "S2"])

    def test_remove_station(self):
        self.repo.add_station(make_station())
        self.assertTrue(self.repo.remove_station("S1"))
        self.assertIsNone(self.repo.get_station("S1"))

    def test_remove_missing_station_returns_false(self):
        self.assertFalse(self.repo.remove_station("nope"))

    def test_remove_station_cascades_observations(self):
        self.repo.add_station(make_station())
        self.repo.add_observation(make_obs())
        self.repo.remove_station("S1")
        self.assertEqual(self.repo.observation_count(), 0)

    def test_add_station_rejects_wrong_type(self):
        with self.assertRaises(ValidationError):
            self.repo.add_station({"station_id": "S1"})


class TestObservationManagement(unittest.TestCase):
    def setUp(self):
        self.repo = InMemoryRainfallRepository()
        self.repo.add_station(make_station())

    def test_add_observation(self):
        self.repo.add_observation(make_obs())
        self.assertEqual(self.repo.observation_count(), 1)

    def test_observation_requires_existing_station(self):
        with self.assertRaises(UnknownStationError):
            self.repo.add_observation(make_obs("GHOST"))

    def test_duplicate_observation_rejected(self):
        self.repo.add_observation(make_obs())
        with self.assertRaises(ValidationError):
            self.repo.add_observation(make_obs())

    def test_duplicate_observation_replace(self):
        self.repo.add_observation(make_obs(rain=10.0))
        self.repo.add_observation(make_obs(rain=20.0), replace=True)
        obs = self.repo.observations("S1")
        self.assertEqual(len(obs), 1)
        self.assertAlmostEqual(obs[0].rainfall_mm, 20.0)

    def test_missing_rainfall_stored_as_none(self):
        self.repo.add_observation(make_obs(rain=None))
        self.assertIsNone(self.repo.observations("S1")[0].rainfall_mm)

    def test_zero_rainfall_stored_as_zero(self):
        self.repo.add_observation(make_obs(rain=0.0))
        self.assertEqual(self.repo.observations("S1")[0].rainfall_mm, 0.0)

    def test_filter_by_station(self):
        self.repo.add_station(make_station("S2"))
        self.repo.add_observation(make_obs("S1"))
        self.repo.add_observation(make_obs("S2"))
        self.assertEqual(len(self.repo.observations("S1")), 1)
        self.assertEqual(len(self.repo.observations()), 2)

    def test_filter_by_date_range(self):
        for day in (1, 5, 10):
            self.repo.add_observation(make_obs(day=day))
        result = self.repo.observations(
            start=dt.datetime(2020, 1, 2, tzinfo=dt.timezone.utc),
            end=dt.datetime(2020, 1, 9, tzinfo=dt.timezone.utc),
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].timestamp.day, 5)

    def test_observations_sorted(self):
        for day in (10, 1, 5):
            self.repo.add_observation(make_obs(day=day))
        days = [o.timestamp.day for o in self.repo.observations("S1")]
        self.assertEqual(days, [1, 5, 10])

    def test_remove_observations(self):
        self.repo.add_observation(make_obs(day=1))
        self.repo.add_observation(make_obs(day=2))
        self.assertEqual(self.repo.remove_observations("S1"), 2)
        self.assertEqual(self.repo.observation_count(), 0)


class TestDatasetOperations(unittest.TestCase):
    def setUp(self):
        self.repo = InMemoryRainfallRepository()

    def _dataset(self):
        ds = RainfallDataset()
        ds.add_station(make_station("S1"))
        ds.add_station(make_station("S2", 107.0, -6.5))
        ds.add_observation(make_obs("S1", 1, 10.0))
        ds.add_observation(make_obs("S2", 1, 20.0))
        return ds

    def test_replace_all(self):
        self.repo.add_station(make_station("OLD"))
        self.repo.replace_all(self._dataset())
        self.assertEqual(self.repo.station_count(), 2)
        self.assertIsNone(self.repo.get_station("OLD"))

    def test_append_dataset(self):
        self.repo.append_dataset(self._dataset())
        self.assertEqual(self.repo.station_count(), 2)
        self.assertEqual(self.repo.observation_count(), 2)

    def test_append_skips_duplicate_observations(self):
        self.repo.append_dataset(self._dataset())
        self.repo.append_dataset(self._dataset())
        self.assertEqual(self.repo.observation_count(), 2)

    def test_append_conflicting_coordinates_raises(self):
        self.repo.append_dataset(self._dataset())
        conflicting = RainfallDataset()
        conflicting.add_station(make_station("S1", 999.0, 999.0))
        with self.assertRaises(ValidationError):
            self.repo.append_dataset(conflicting)

    def test_append_unknown_station_observation_raises(self):
        bad = RainfallDataset()
        bad.add_observation(make_obs("GHOST"))
        with self.assertRaises(UnknownStationError):
            self.repo.append_dataset(bad)

    def test_to_dataset_roundtrip(self):
        self.repo.append_dataset(self._dataset())
        snapshot = self.repo.to_dataset()
        self.assertEqual(len(snapshot.stations), 2)
        self.assertEqual(len(snapshot.observations), 2)

    def test_clear(self):
        self.repo.append_dataset(self._dataset())
        self.repo.clear()
        self.assertTrue(self.repo.is_empty())

    def test_counts(self):
        self.repo.append_dataset(self._dataset())
        self.assertEqual(self.repo.station_count(), 2)
        self.assertEqual(self.repo.observation_count(), 2)
        self.assertFalse(self.repo.is_empty())


if __name__ == "__main__":
    unittest.main(verbosity=2)
