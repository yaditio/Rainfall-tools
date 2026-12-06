"""Unit tests for the CSV and Excel table reader."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)

from rainfall_tools.services.tabular_reader import (  # noqa: E402
    ImportReadError,
    detect_decimal_separator,
    list_sheets,
    read_csv,
    read_table,
)


class TempFileMixin:
    """Helpers for writing throwaway fixture files."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.tmp = Path(self._dir.name)

    def write(self, name, text, encoding="utf-8"):
        path = self.tmp / name
        path.write_bytes(text.encode(encoding))
        return path


class TestReadCsv(TempFileMixin, unittest.TestCase):
    def test_comma_delimited(self):
        path = self.write("a.csv", "id,x,y\nS1,106.8,-6.2\n")
        table = read_csv(path)
        self.assertEqual(table.headers, ["id", "x", "y"])
        self.assertEqual(table.rows, [["S1", "106.8", "-6.2"]])

    def test_semicolon_detected(self):
        path = self.write("a.csv", "id;x;y\nS1;106.8;-6.2\n")
        table = read_csv(path)
        self.assertEqual(table.headers, ["id", "x", "y"])
        self.assertEqual(table.rows[0][1], "106.8")

    def test_tab_detected(self):
        path = self.write("a.csv", "id\tx\ty\nS1\t106.8\t-6.2\n")
        table = read_csv(path)
        self.assertEqual(len(table.headers), 3)

    def test_explicit_delimiter_wins(self):
        path = self.write("a.csv", "id;x;y\nS1;106.8;-6.2\n")
        table = read_csv(path, delimiter=";")
        self.assertEqual(table.headers, ["id", "x", "y"])

    def test_utf8_bom_stripped(self):
        path = self.write("a.csv", "id,x\nS1,1\n", encoding="utf-8-sig")
        table = read_csv(path)
        self.assertEqual(table.headers[0], "id")

    def test_cp1252_fallback(self):
        path = self.write("a.csv", "id,name\nS1,Bogor\u2013Cibinong\n", encoding="cp1252")
        table = read_csv(path)
        self.assertEqual(table.rows[0][1], "Bogor\u2013Cibinong")

    def test_short_rows_padded(self):
        path = self.write("a.csv", "id,x,y\nS1,106.8\n")
        table = read_csv(path)
        self.assertEqual(table.rows[0], ["S1", "106.8", None])

    def test_long_rows_truncated(self):
        path = self.write("a.csv", "id,x\nS1,1,extra\n")
        table = read_csv(path)
        self.assertEqual(table.rows[0], ["S1", "1"])

    def test_blank_lines_skipped(self):
        path = self.write("a.csv", "id,x\n\nS1,1\n\n")
        table = read_csv(path)
        self.assertEqual(table.row_count, 1)

    def test_header_row_offset(self):
        path = self.write("a.csv", "junk\nid,x\nS1,1\n")
        table = read_csv(path, header_row=1)
        self.assertEqual(table.headers, ["id", "x"])
        self.assertEqual(table.rows, [["S1", "1"]])

    def test_empty_file_raises(self):
        path = self.write("a.csv", "   \n")
        with self.assertRaises(ImportReadError):
            read_csv(path)

    def test_header_only_gives_no_rows(self):
        path = self.write("a.csv", "id,x\n")
        table = read_csv(path)
        self.assertEqual(table.headers, ["id", "x"])
        self.assertEqual(table.row_count, 0)

    def test_header_row_beyond_end_raises(self):
        path = self.write("a.csv", "id,x\nS1,1\n")
        with self.assertRaises(ImportReadError):
            read_csv(path, header_row=9)

    def test_missing_file_raises(self):
        with self.assertRaises(ImportReadError):
            read_csv(self.tmp / "nope.csv")


class TestTableHelpers(TempFileMixin, unittest.TestCase):
    def test_column_label_uses_header(self):
        path = self.write("a.csv", "id,x\nS1,1\n")
        table = read_csv(path)
        self.assertEqual(table.column_label(0), "id")

    def test_column_label_falls_back_to_position(self):
        path = self.write("a.csv", "id,\nS1,1\n")
        table = read_csv(path)
        self.assertEqual(table.column_label(1), "Column 2")

    def test_cell_out_of_range_is_none(self):
        path = self.write("a.csv", "id,x\nS1,1\n")
        table = read_csv(path)
        self.assertIsNone(table.cell(9, 0))
        self.assertIsNone(table.cell(0, 9))


class TestDecimalSeparator(TempFileMixin, unittest.TestCase):
    def test_semicolon_implies_comma(self):
        self.assertEqual(detect_decimal_separator("a;b\n1,5;2,5\n", ";"), ",")

    def test_point_numbers_detected(self):
        self.assertEqual(detect_decimal_separator("a,b\n1.5,2.5\n", ","), ".")

    def test_comma_numbers_detected(self):
        self.assertEqual(detect_decimal_separator("a,b\n1,5,2,5\n", ","), ",")

    def test_defaults_to_point_without_numbers(self):
        self.assertEqual(detect_decimal_separator("a,b\nx,y\n", ","), ".")

    def test_csv_records_detected_separator(self):
        path = self.write("a.csv", "id;x\nS1;106,8\n")
        self.assertEqual(read_csv(path).decimal_separator, ",")

    def test_csv_records_point_separator(self):
        path = self.write("a.csv", "id,x\nS1,106.8\n")
        self.assertEqual(read_csv(path).decimal_separator, ".")


class TestReadExcel(TempFileMixin, unittest.TestCase):
    def _workbook(self, name="a.xlsx", sheets=None):
        from openpyxl import Workbook

        sheets = sheets or {"Sheet1": [["id", "x", "y"], ["S1", 106.8, -6.2]]}
        workbook = Workbook()
        workbook.remove(workbook.active)
        for title, rows in sheets.items():
            worksheet = workbook.create_sheet(title=title)
            for row in rows:
                worksheet.append(row)
        path = self.tmp / name
        workbook.save(path)
        return path

    def test_reads_first_sheet(self):
        path = self._workbook()
        table = read_table(path)
        self.assertEqual(table.headers, ["id", "x", "y"])
        self.assertEqual(table.rows[0][0], "S1")

    def test_numeric_cells_stay_numeric(self):
        path = self._workbook()
        table = read_table(path)
        self.assertEqual(table.rows[0][1], 106.8)

    def test_sheet_selection(self):
        path = self._workbook(
            sheets={
                "First": [["id"], ["A"]],
                "Second": [["id"], ["B"]],
            }
        )
        table = read_table(path, sheet="Second")
        self.assertEqual(table.rows[0][0], "B")

    def test_unknown_sheet_raises(self):
        path = self._workbook()
        with self.assertRaises(ImportReadError):
            read_table(path, sheet="Missing")

    def test_sheet_names_listed(self):
        path = self._workbook(sheets={"Alpha": [["id"], ["A"]], "Beta": [["id"], ["B"]]})
        self.assertEqual(list_sheets(path), ["Alpha", "Beta"])

    def test_list_sheets_empty_for_csv(self):
        path = self.write("a.csv", "id\nS1\n")
        self.assertEqual(list_sheets(path), [])

    def test_blank_rows_skipped(self):
        path = self._workbook(sheets={"S": [["id"], [None], ["A"]]})
        table = read_table(path)
        self.assertEqual(table.row_count, 1)

    def test_empty_sheet_raises(self):
        path = self._workbook(sheets={"S": [[None], [None]]})
        with self.assertRaises(ImportReadError):
            read_table(path)


class TestReadTableDispatch(TempFileMixin, unittest.TestCase):
    def test_csv_dispatched(self):
        path = self.write("a.csv", "id\nS1\n")
        self.assertEqual(read_table(path).headers, ["id"])

    def test_xls_rejected_with_guidance(self):
        path = self.write("a.xls", "id\nS1\n")
        with self.assertRaises(ImportReadError) as ctx:
            read_table(path)
        self.assertIn(".xlsx", str(ctx.exception))

    def test_directory_rejected(self):
        with self.assertRaises(ImportReadError):
            read_table(self.tmp)


if __name__ == "__main__":
    unittest.main()
