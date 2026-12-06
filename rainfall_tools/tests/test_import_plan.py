"""Unit tests for the import planning helpers."""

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
    ImportStats,
    detect_format,
    find_date_columns,
    guess_mapping,
    header_date,
)


class TestGuessMapping(unittest.TestCase):
    def test_english_headers(self):
        mapping = guess_mapping(["Station ID", "Name", "X", "Y", "Date", "Rainfall"])
        self.assertEqual(mapping.station_id, 0)
        self.assertEqual(mapping.station_name, 1)
        self.assertEqual(mapping.x, 2)
        self.assertEqual(mapping.y, 3)
        self.assertEqual(mapping.date, 4)
        self.assertEqual(mapping.rainfall, 5)

    def test_indonesian_headers(self):
        mapping = guess_mapping(["Stasiun", "Nama", "Bujur", "Lintang", "Tanggal", "Curah Hujan"])
        self.assertEqual(mapping.station_id, 0)
        self.assertEqual(mapping.station_name, 1)
        self.assertEqual(mapping.x, 2)
        self.assertEqual(mapping.y, 3)
        self.assertEqual(mapping.date, 4)
        self.assertEqual(mapping.rainfall, 5)

    def test_no_column_assigned_twice(self):
        mapping = guess_mapping(["x", "x", "x"])
        self.assertEqual(mapping.x, 0)
        self.assertIsNone(mapping.y)

    def test_blank_headers_ignored(self):
        mapping = guess_mapping(["", None, "  ", "rainfall"])
        self.assertEqual(mapping.rainfall, 3)

    def test_unknown_headers_leave_fields_empty(self):
        mapping = guess_mapping(["alpha", "beta"])
        self.assertIsNone(mapping.station_id)
        self.assertIsNone(mapping.rainfall)


class TestMappingCompleteness(unittest.TestCase):
    def test_long_requires_date_and_rainfall(self):
        mapping = ColumnMapping(station_id=0, x=1, y=2)
        missing = mapping.missing_fields(ImportFormat.LONG)
        self.assertIn("date", missing)
        self.assertIn("rainfall", missing)

    def test_wide_requires_date_columns(self):
        mapping = ColumnMapping(station_id=0, x=1, y=2)
        self.assertEqual(mapping.missing_fields(ImportFormat.WIDE), ["date_columns"])

    def test_complete_long_mapping(self):
        mapping = ColumnMapping(station_id=0, x=1, y=2, date=3, rainfall=4)
        self.assertTrue(mapping.is_complete(ImportFormat.LONG))

    def test_complete_wide_mapping(self):
        mapping = ColumnMapping(station_id=0, x=1, y=2, date_columns=[3, 4])
        self.assertTrue(mapping.is_complete(ImportFormat.WIDE))

    def test_mapped_columns_includes_date_columns(self):
        mapping = ColumnMapping(station_id=0, x=1, y=2, date_columns=[5, 6])
        self.assertEqual(mapping.mapped_columns(), {0, 1, 2, 5, 6})


class TestDetectFormat(unittest.TestCase):
    def test_long_when_date_and_rainfall_present(self):
        headers = ["Station", "X", "Y", "Date", "Rainfall"]
        self.assertIs(detect_format(headers), ImportFormat.LONG)

    def test_wide_when_headers_are_dates(self):
        headers = ["Station", "X", "Y", "2024-01-01", "2024-01-02"]
        self.assertIs(detect_format(headers), ImportFormat.WIDE)

    def test_defaults_to_long_when_ambiguous(self):
        headers = ["Station", "X", "Y", "alpha", "beta"]
        self.assertIs(detect_format(headers), ImportFormat.LONG)


class TestDateColumns(unittest.TestCase):
    def test_find_date_columns_skips_claimed(self):
        headers = ["Station", "X", "Y", "2024-01-01", "2024-01-02"]
        mapping = ColumnMapping(station_id=0, x=1, y=2)
        self.assertEqual(find_date_columns(headers, mapping), [3, 4])

    def test_find_date_columns_ignores_text(self):
        headers = ["Station", "X", "Y", "note", "2024-01-01"]
        mapping = ColumnMapping(station_id=0, x=1, y=2)
        self.assertEqual(find_date_columns(headers, mapping), [4])

    def test_header_date_parses_iso(self):
        headers = ["Station", "2024-03-05"]
        self.assertEqual(header_date(headers, 1), dt.date(2024, 3, 5))

    def test_header_date_parses_day_first(self):
        headers = ["Station", "05/03/2024"]
        self.assertEqual(header_date(headers, 1), dt.date(2024, 3, 5))

    def test_header_date_returns_none_for_text(self):
        headers = ["Station", "note"]
        self.assertIsNone(header_date(headers, 1))

    def test_header_date_out_of_range(self):
        self.assertIsNone(header_date(["Station"], 5))


class TestImportStats(unittest.TestCase):
    def test_summary_mentions_every_counter(self):
        stats = ImportStats(
            total_records=10,
            valid_records=7,
            invalid_records=1,
            duplicate_records=1,
            missing_values=1,
            warnings=2,
        )
        text = stats.summary()
        self.assertIn("10 record(s)", text)
        self.assertIn("7 valid", text)
        self.assertIn("1 invalid", text)
        self.assertIn("1 duplicate", text)
        self.assertIn("1 missing value(s)", text)
        self.assertIn("2 warning(s)", text)


class TestImportOptions(unittest.TestCase):
    def test_defaults(self):
        options = ImportOptions()
        self.assertIs(options.format, ImportFormat.LONG)
        self.assertEqual(options.crs_authid, "EPSG:4326")
        self.assertEqual(options.decimal_separator, ".")


if __name__ == "__main__":
    unittest.main()
