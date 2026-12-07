"""Unit tests for the Meteostat background download task.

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
from rainfall_tools.services.meteostat_service import (  # noqa: E402
    MeteostatError,
    RainfallSeries,
)

try:
    from rainfall_tools.tasks.meteostat_task import MeteostatTask  # noqa: E402
except ImportError as exc:  # pragma: no cover - depends on the interpreter
    raise unittest.SkipTest(f"QGIS bindings are required: {exc}")

def make_task(**kwargs):
    params = {
        "station_id": "10382",
        "start_date": dt.date(2024, 1, 1),
        "end_date": dt.date(2024, 1, 3),
    }
    params.update(kwargs)
    return MeteostatTask(**params)

class TestStationIdentifier(unittest.TestCase):
    def test_identifier_uses_prefix_and_meteostat_id(self):
        task = make_task()
        self.assertEqual(task.station_id, "MS_10382")

    def test_explicit_name_is_kept(self):
        task = make_task(station_name="Berlin / Tegel")
        self.assertEqual(task.station_name, "Berlin / Tegel")

    def test_name_defaults_to_meteostat_id(self):
        task = make_task()
        self.assertEqual(task.station_name, "10382")

class TestStationConstruction(unittest.TestCase):
    def test_station_uses_wgs84_and_source_label(self):
        station = make_task(latitude=52.5667, longitude=13.3167).build_station()
        self.assertEqual(station.crs_authid, "EPSG:4326")
        self.assertEqual(station.source, "meteostat")
        self.assertAlmostEqual(station.x, 13.3167)
        self.assertAlmostEqual(station.y, 52.5667)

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
        self.assertEqual(observations[0].station_id, "MS_10382")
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

    def test_no_series_raises(self):
        task = make_task()
        with self.assertRaises(MeteostatError):
            task.build_observations()

    def test_metadata_copied_from_series(self):
        task = make_task()
        task.series = RainfallSeries(
            timestamps=[dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc)],
            values=[1.0],
            interval=ObservationInterval.DAILY,
            metadata={"source": "meteostat"},
        )
        self.assertEqual(task.metadata(), {"source": "meteostat"})
