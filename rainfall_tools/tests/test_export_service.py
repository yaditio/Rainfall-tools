"""Unit tests for the CSV export service."""

import csv
import datetime as dt
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)

from rainfall_tools.core.rainfall_model import (  # noqa: E402
    Observation,
    ObservationInterval,
    RainfallDataset,
    Station,
)
from rainfall_tools.services.export_service import (  # noqa: E402
    CSV_COLUMNS,
    ExportError,
    default_export_name,
    export_dataset_to_csv,
    export_observations_to_csv,
)


def make_dataset():
    dataset = RainfallDataset()
    dataset.add_station(Station("S1", "Alpha", 106.8, -6.2))
    dataset.add_station(Station("S2", "Beta", 107.1, -6.5))
    dataset.add_observation(Observation("S1", dt.datetime(2024, 1, 1), 5.6))
    dataset.add_observation(Observation("S1", dt.datetime(2024, 1, 2), None))
    dataset.add_observation(
        Observation(
            "S2",
            dt.datetime(2024, 1, 1, 6),
            2.5,
            interval=ObservationInterval.HOURLY,
        )
    )
    dataset.metadata.update(
        {"source": "open-meteo", "model": "era5", "unit": "mm", "empty": None}
    )
    return dataset


class TestDatasetExport(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "out.csv"

    def test_writes_one_row_per_observation(self):
        export_dataset_to_csv(make_dataset(), self.path)
        rows = _read_rows(self.path)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["station_id"], "S1")
        self.assertEqual(rows[0]["rainfall_mm"], "5.6")

    def test_missing_value_is_empty_not_zero(self):
        export_dataset_to_csv(make_dataset(), self.path)
        rows = _read_rows(self.path)
        self.assertEqual(rows[1]["rainfall_mm"], "")

    def test_station_columns_are_repeated(self):
        export_dataset_to_csv(make_dataset(), self.path)
        rows = _read_rows(self.path)
        self.assertEqual(rows[0]["station_name"], "Alpha")
        self.assertEqual(rows[0]["crs_authid"], "EPSG:4326")
        self.assertEqual(rows[2]["station_name"], "Beta")

    def test_metadata_block_is_written(self):
        export_dataset_to_csv(make_dataset(), self.path)
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("# source: open-meteo", text)
        self.assertIn("# model: era5", text)
        self.assertIn("# observation_count: 3", text)
        self.assertNotIn("empty", text)

    def test_metadata_can_be_disabled(self):
        export_dataset_to_csv(make_dataset(), self.path, include_metadata=False)
        text = self.path.read_text(encoding="utf-8")
        self.assertFalse(text.startswith("#"))
        self.assertTrue(text.startswith("station_id"))

    def test_header_matches_declared_columns(self):
        export_dataset_to_csv(make_dataset(), self.path)
        with self.path.open(encoding="utf-8", newline="") as handle:
            lines = [line for line in handle if not line.startswith("#")]
        header = next(csv.reader(lines))
        self.assertEqual(tuple(header), CSV_COLUMNS)

    def test_custom_delimiter(self):
        export_dataset_to_csv(make_dataset(), self.path, delimiter=";")
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("station_id;station_name", text)

    def test_creates_missing_parent_folders(self):
        nested = Path(self._tmp.name) / "a" / "b" / "out.csv"
        export_dataset_to_csv(make_dataset(), nested)
        self.assertTrue(nested.exists())

    def test_returns_resolved_path(self):
        result = export_dataset_to_csv(make_dataset(), self.path)
        self.assertEqual(result, self.path)

    def test_unwritable_destination_raises_export_error(self):
        with self.assertRaises(ExportError):
            export_dataset_to_csv(make_dataset(), Path(self._tmp.name))

    def test_empty_dataset_still_writes_header(self):
        export_dataset_to_csv(RainfallDataset(), self.path)
        rows = _read_rows(self.path)
        self.assertEqual(rows, [])


class TestObservationExport(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "obs.csv"

    def test_writes_bare_series(self):
        observations = [
            Observation("S1", dt.datetime(2024, 1, 1), 1.0),
            Observation("S1", dt.datetime(2024, 1, 2), None),
        ]
        export_observations_to_csv(observations, self.path)
        rows = _read_rows(self.path)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["rainfall_mm"], "")
        self.assertNotIn("station_name", rows[0])


class TestDefaultExportName(unittest.TestCase):
    def test_uses_supplied_date(self):
        name = default_export_name("rain", dt.date(2024, 3, 4))
        self.assertEqual(name, "rain_2024-03-04.csv")

    def test_default_prefix(self):
        self.assertTrue(default_export_name().startswith("rainfall_"))


def _read_rows(path):
    """Read a CSV file, skipping the ``#`` provenance block."""
    with Path(path).open(encoding="utf-8", newline="") as handle:
        lines = [line for line in handle if not line.startswith("#")]
    return list(csv.DictReader(lines))


if __name__ == "__main__":
    unittest.main()
