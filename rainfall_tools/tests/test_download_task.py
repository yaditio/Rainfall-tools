"""Unit tests for the Open-Meteo background download task.

These tests exercise the pure-Python parts of the task (station and observation
construction, identifier generation). The QGIS task machinery itself is covered by
the GUI smoke test.
"""

import datetime as dt
import os
import sys
import unittest

sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)

from rainfall_tools.core.rainfall_model import (  # noqa: E402
    ObservationInterval,
    QualityFlag,
)
from rainfall_tools.services.openmeteo_service import (  # noqa: E402
    OpenMeteoError,
    RainfallSeries,
)

try:
    from rainfall_tools.tasks.download_task import DownloadTask  # noqa: E402
except ImportError as exc:  # pragma: no cover - depends on the interpreter
    raise unittest.SkipTest(f"QGIS bindings are required: {exc}")


def make_task(**kwargs):
    params = {
        "latitude": -6.2,
        "longitude": 106.8,
        "start_date": dt.date(2024, 1, 1),
        "end_date": dt.date(2024, 1, 3),
    }
    params.update(kwargs)
    return DownloadTask(**params)


class TestStationIdentifier(unittest.TestCase):
    def test_identifier_encodes_coordinates(self):
        task = make_task()
        self.assertEqual(task.station_id, "OM_6.2000S_106.8000E")

    def test_northern_and_eastern_hemispheres(self):
        task = make_task(latitude=48.85, longitude=2.35)
        self.assertEqual(task.station_id, "OM_48.8500N_2.3500E")

    def test_explicit_identifier_is_kept(self):
        task = make_task(station_id="MY_STATION", station_name="My Station")
        self.assertEqual(task.station_id, "MY_STATION")
        self.assertEqual(task.station_name, "My Station")

    def test_name_defaults_to_identifier(self):
        task = make_task()
        self.assertEqual(task.station_name, task.station_id)


class TestStationConstruction(unittest.TestCase):
    def test_station_uses_wgs84_and_source_label(self):
        station = make_task().build_station()
        self.assertEqual(station.crs_authid, "EPSG:4326")
        self.assertEqual(station.source, "open-meteo")
        self.assertAlmostEqual(station.x, 106.8)
        self.assertAlmostEqual(station.y, -6.2)


class TestObservationConstruction(unittest.TestCase):
    def test_observations_match_series(self):
        task = make_task()
        task.series = RainfallSeries(
            timestamps=[
                dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc),
                dt.datetime(2024, 1, 2, tzinfo=dt.timezone.utc),
            ],
            values=[5.6, None],
            interval=ObservationInterval.DAILY,
        )
        observations = task.build_observations()
        self.assertEqual(len(observations), 2)
        self.assertEqual(observations[0].rainfall_mm, 5.6)
        self.assertEqual(observations[0].quality_flag, QualityFlag.GOOD)
        self.assertIsNone(observations[1].rainfall_mm)
        self.assertEqual(observations[1].quality_flag, QualityFlag.MISSING)
        self.assertEqual(observations[0].interval, ObservationInterval.DAILY)

    def test_hourly_interval_is_applied(self):
        task = make_task(interval="hourly")
        task.series = RainfallSeries(
            timestamps=[dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc)],
            values=[1.0],
            interval=ObservationInterval.HOURLY,
        )
        self.assertEqual(
            task.build_observations()[0].interval, ObservationInterval.HOURLY
        )

    def test_missing_series_raises(self):
        with self.assertRaises(OpenMeteoError):
            make_task().build_observations()

    def test_metadata_empty_without_series(self):
        self.assertEqual(make_task().metadata(), {})

    def test_metadata_copied_from_series(self):
        task = make_task()
        task.series = RainfallSeries(metadata={"model": "era5"})
        self.assertEqual(task.metadata(), {"model": "era5"})
        # A copy is returned, so callers cannot mutate the task's state.
        task.metadata()["model"] = "other"
        self.assertEqual(task.series.metadata["model"], "era5")


if __name__ == "__main__":
    unittest.main()
