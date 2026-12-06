"""Unit tests for the import service (table to dataset conversion)."""

import datetime as dt
import os
import sys
import unittest

sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)

from rainfall_tools.core.import_plan import (  # noqa: E402
    ColumnMapping,
    ImportFormat,
    ImportOptions,
)
from rainfall_tools.core.rainfall_model import ObservationInterval  # noqa: E402
from rainfall_tools.services.import_service import import_table  # noqa: E402
from rainfall_tools.services.tabular_reader import Table  # noqa: E402


def long_table(rows, headers=None):
    """Build a long-format table fixture."""
    return Table(
        headers=headers or ["Station", "Name", "X", "Y", "Date", "Rainfall"],
        rows=rows,
        source="memory.csv",
    )


def long_options(**overrides):
    """Build long-format import options."""
    options = ImportOptions(
        format=ImportFormat.LONG,
        mapping=ColumnMapping(
            station_id=0, station_name=1, x=2, y=3, date=4, rainfall=5
        ),
    )
    for key, value in overrides.items():
        setattr(options, key, value)
    return options


def wide_table(rows, headers=None):
    """Build a wide-format table fixture."""
    return Table(
        headers=headers
        or ["Station", "Name", "X", "Y", "2024-01-01", "2024-01-02"],
        rows=rows,
        source="memory.csv",
    )


def wide_options(**overrides):
    """Build wide-format import options."""
    options = ImportOptions(
        format=ImportFormat.WIDE,
        mapping=ColumnMapping(
            station_id=0, station_name=1, x=2, y=3, date_columns=[4, 5]
        ),
    )
    for key, value in overrides.items():
        setattr(options, key, value)
    return options


class TestLongImport(unittest.TestCase):
    def test_basic_import(self):
        table = long_table(
            [
                ["S1", "Alpha", 106.8, -6.2, "2024-01-01", 5.5],
                ["S1", "Alpha", 106.8, -6.2, "2024-01-02", 0],
            ]
        )
        result = import_table(table, long_options())
        self.assertTrue(result.ok)
        self.assertEqual(len(result.dataset.stations), 1)
        self.assertEqual(len(result.dataset.observations), 2)
        self.assertEqual(result.stats.valid_records, 2)
        self.assertEqual(result.stats.total_records, 2)

    def test_zero_rainfall_is_kept(self):
        table = long_table([["S1", "A", 106.8, -6.2, "2024-01-01", 0]])
        result = import_table(table, long_options())
        self.assertEqual(result.dataset.observations[0].rainfall_mm, 0.0)
        self.assertEqual(result.stats.missing_values, 0)

    def test_blank_rainfall_is_missing_not_zero(self):
        table = long_table([["S1", "A", 106.8, -6.2, "2024-01-01", ""]])
        result = import_table(table, long_options())
        self.assertEqual(result.dataset.observations, [])
        self.assertEqual(result.stats.missing_values, 1)
        self.assertEqual(result.stats.invalid_records, 0)

    def test_none_rainfall_is_missing(self):
        table = long_table([["S1", "A", 106.8, -6.2, "2024-01-01", None]])
        result = import_table(table, long_options())
        self.assertEqual(result.stats.missing_values, 1)

    def test_negative_rainfall_rejected(self):
        table = long_table([["S1", "A", 106.8, -6.2, "2024-01-01", -3]])
        result = import_table(table, long_options())
        self.assertEqual(result.stats.invalid_records, 1)
        self.assertTrue(result.report.has_errors)
        self.assertEqual(result.skipped[0][0], 1)

    def test_non_numeric_rainfall_rejected(self):
        table = long_table([["S1", "A", 106.8, -6.2, "2024-01-01", "trace"]])
        result = import_table(table, long_options())
        self.assertEqual(result.stats.invalid_records, 1)
        self.assertIn("Non-numeric", result.skipped[0][1])

    def test_missing_station_id_rejected(self):
        table = long_table([["", "A", 106.8, -6.2, "2024-01-01", 1]])
        result = import_table(table, long_options())
        self.assertEqual(result.stats.invalid_records, 1)
        self.assertIn("station identifier", result.skipped[0][1])

    def test_missing_coordinates_rejected(self):
        table = long_table([["S1", "A", None, -6.2, "2024-01-01", 1]])
        result = import_table(table, long_options())
        self.assertEqual(result.stats.invalid_records, 1)
        self.assertIn("coordinates", result.skipped[0][1])

    def test_out_of_range_coordinates_rejected(self):
        table = long_table([["S1", "A", 999, -6.2, "2024-01-01", 1]])
        result = import_table(table, long_options())
        self.assertEqual(result.stats.invalid_records, 1)
        self.assertIn("out of range", result.skipped[0][1])

    def test_invalid_date_rejected(self):
        table = long_table([["S1", "A", 106.8, -6.2, "not a date", 1]])
        result = import_table(table, long_options())
        self.assertEqual(result.stats.invalid_records, 1)
        self.assertIn("invalid date", result.skipped[0][1])

    def test_duplicate_station_date_kept_once(self):
        table = long_table(
            [
                ["S1", "A", 106.8, -6.2, "2024-01-01", 5],
                ["S1", "A", 106.8, -6.2, "2024-01-01", 9],
            ]
        )
        result = import_table(table, long_options())
        self.assertEqual(result.stats.duplicate_records, 1)
        self.assertEqual(len(result.dataset.observations), 1)
        self.assertEqual(result.dataset.observations[0].rainfall_mm, 5.0)

    def test_conflicting_coordinates_rejected(self):
        table = long_table(
            [
                ["S1", "A", 106.8, -6.2, "2024-01-01", 5],
                ["S1", "A", 107.9, -6.2, "2024-01-02", 6],
            ]
        )
        result = import_table(table, long_options())
        self.assertEqual(result.stats.invalid_records, 1)
        self.assertIn("conflicting coordinates", result.skipped[0][1])
        self.assertEqual(len(result.dataset.observations), 1)

    def test_station_name_defaults_to_id(self):
        table = long_table([["S1", "", 106.8, -6.2, "2024-01-01", 1]])
        result = import_table(table, long_options())
        self.assertEqual(result.dataset.stations["S1"].station_name, "S1")

    def test_comma_decimal_separator(self):
        table = long_table([["S1", "A", "106,8", "-6,2", "2024-01-01", "5,5"]])
        result = import_table(table, long_options(decimal_separator=","))
        self.assertEqual(result.dataset.stations["S1"].x, 106.8)
        self.assertEqual(result.dataset.observations[0].rainfall_mm, 5.5)

    def test_comma_tolerated_with_point_setting(self):
        table = long_table([["S1", "A", 106.8, -6.2, "2024-01-01", "5,5"]])
        result = import_table(table, long_options())
        self.assertEqual(result.dataset.observations[0].rainfall_mm, 5.5)

    def test_interval_column_used(self):
        table = long_table(
            [["S1", "A", 106.8, -6.2, "2024-01-01 06:00", 1, "hourly"]],
            headers=["Station", "Name", "X", "Y", "Date", "Rainfall", "Interval"],
        )
        options = long_options()
        options.mapping.interval = 6
        result = import_table(table, options)
        self.assertIs(
            result.dataset.observations[0].interval, ObservationInterval.HOURLY
        )

    def test_quality_flag_column_used(self):
        table = long_table(
            [["S1", "A", 106.8, -6.2, "2024-01-01", 1, "suspect"]],
            headers=["Station", "Name", "X", "Y", "Date", "Rainfall", "Flag"],
        )
        options = long_options()
        options.mapping.quality_flag = 6
        result = import_table(table, options)
        self.assertEqual(result.dataset.observations[0].quality_flag.value, "suspect")

    def test_metadata_records_provenance(self):
        table = long_table([["S1", "A", 106.8, -6.2, "2024-01-01", 1]])
        result = import_table(table, long_options())
        self.assertEqual(result.dataset.metadata["source_file"], "memory.csv")
        self.assertEqual(result.dataset.metadata["import_format"], "long")

    def test_skipped_rows_are_reported_not_dropped(self):
        table = long_table(
            [
                ["S1", "A", 106.8, -6.2, "2024-01-01", 1],
                ["", "B", 106.9, -6.3, "2024-01-01", 2],
            ]
        )
        result = import_table(table, long_options())
        self.assertEqual(len(result.skipped), 1)
        self.assertEqual(result.skipped[0][0], 2)
        self.assertIn("row 2", result.summary())

    def test_summary_lists_skipped_rows(self):
        table = long_table([["", "B", 106.9, -6.3, "2024-01-01", 2]])
        result = import_table(table, long_options())
        self.assertIn("1 row(s) skipped", result.summary())


class TestWideImport(unittest.TestCase):
    def test_basic_import(self):
        table = wide_table([["S1", "Alpha", 106.8, -6.2, 5, 0]])
        result = import_table(table, wide_options())
        self.assertTrue(result.ok)
        self.assertEqual(len(result.dataset.observations), 2)
        self.assertEqual(result.stats.total_records, 2)

    def test_zero_kept_and_blank_missing(self):
        table = wide_table([["S1", "A", 106.8, -6.2, 0, None]])
        result = import_table(table, wide_options())
        self.assertEqual(len(result.dataset.observations), 1)
        self.assertEqual(result.dataset.observations[0].rainfall_mm, 0.0)
        self.assertEqual(result.stats.missing_values, 1)

    def test_dates_come_from_headers(self):
        table = wide_table([["S1", "A", 106.8, -6.2, 5, 6]])
        result = import_table(table, wide_options())
        dates = sorted(o.timestamp.date() for o in result.dataset.observations)
        self.assertEqual(dates, [dt.date(2024, 1, 1), dt.date(2024, 1, 2)])

    def test_day_first_headers(self):
        table = wide_table(
            [["S1", "A", 106.8, -6.2, 5]],
            headers=["Station", "Name", "X", "Y", "05/03/2024"],
        )
        options = wide_options()
        options.mapping.date_columns = [4]
        result = import_table(table, options)
        self.assertEqual(
            result.dataset.observations[0].timestamp.date(), dt.date(2024, 3, 5)
        )

    def test_no_date_columns_reports_error(self):
        table = wide_table(
            [["S1", "A", 106.8, -6.2, 5, 6]],
            headers=["Station", "Name", "X", "Y", "alpha", "beta"],
        )
        options = wide_options()
        options.mapping.date_columns = []
        result = import_table(table, options)
        self.assertFalse(result.ok)
        self.assertIn("no_date_columns", [i.code for i in result.report.errors])

    def test_negative_cell_rejected(self):
        table = wide_table([["S1", "A", 106.8, -6.2, -1, 6]])
        result = import_table(table, wide_options())
        self.assertEqual(result.stats.invalid_records, 1)
        self.assertEqual(result.stats.valid_records, 1)

    def test_missing_station_id_rejected(self):
        table = wide_table([["", "A", 106.8, -6.2, 5, 6]])
        result = import_table(table, wide_options())
        self.assertEqual(result.stats.invalid_records, 1)
        self.assertEqual(result.dataset.observations, [])

    def test_conflicting_coordinates_rejected(self):
        table = wide_table(
            [
                ["S1", "A", 106.8, -6.2, 5, 6],
                ["S1", "A", 107.9, -6.2, 7, 8],
            ]
        )
        result = import_table(table, wide_options())
        self.assertEqual(result.stats.invalid_records, 1)
        self.assertEqual(len(result.dataset.observations), 2)

    def test_interval_defaults_to_daily(self):
        table = wide_table([["S1", "A", 106.8, -6.2, 5, 6]])
        result = import_table(table, wide_options())
        self.assertIs(
            result.dataset.observations[0].interval, ObservationInterval.DAILY
        )

    def test_default_interval_can_be_monthly(self):
        table = wide_table([["S1", "A", 106.8, -6.2, 5, 6]])
        options = wide_options(default_interval=ObservationInterval.MONTHLY)
        result = import_table(table, options)
        self.assertTrue(
            all(
                o.interval is ObservationInterval.MONTHLY
                for o in result.dataset.observations
            )
        )

    def test_monthly_interval_column_overrides_the_default(self):
        table = long_table(
            [["S1", "A", 106.8, -6.2, "2024-01", 5, "daily"]],
            headers=["Station", "Name", "X", "Y", "Date", "Rainfall", "Interval"],
        )
        options = long_options(default_interval=ObservationInterval.MONTHLY)
        options.mapping.interval = 6
        result = import_table(table, options)
        self.assertIs(
            result.dataset.observations[0].interval, ObservationInterval.DAILY
        )

    def test_month_only_date_header_is_parsed(self):
        table = long_table([["S1", "A", 106.8, -6.2, "2024-01", 5]])
        result = import_table(table, long_options())
        self.assertEqual(
            result.dataset.observations[0].timestamp.date(), dt.date(2024, 1, 1)
        )

    def test_metadata_records_wide_format(self):
        table = wide_table([["S1", "A", 106.8, -6.2, 5, 6]])
        result = import_table(table, wide_options())
        self.assertEqual(result.dataset.metadata["import_format"], "wide")


class TestImportResult(unittest.TestCase):
    def test_ok_when_no_errors(self):
        table = long_table([["S1", "A", 106.8, -6.2, "2024-01-01", 1]])
        self.assertTrue(import_table(table, long_options()).ok)

    def test_not_ok_when_errors(self):
        table = long_table([["S1", "A", 106.8, -6.2, "2024-01-01", -1]])
        self.assertFalse(import_table(table, long_options()).ok)


if __name__ == "__main__":
    unittest.main()
