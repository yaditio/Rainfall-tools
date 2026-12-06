"""Tests for the wide-format rainfall table model.

These tests need the QGIS Python environment because the model derives from
``QAbstractTableModel``. Run them with::

    _dev\\qgis_python.ps1 -Script "rainfall_tools\\tests\\test_table_model.py"
"""

from __future__ import annotations

import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from qgis.PyQt.QtCore import Qt  # noqa: E402

from rainfall_tools.core.rainfall_model import (  # noqa: E402
    Observation,
    ObservationInterval,
    RainfallDataset,
    Station,
)
from rainfall_tools.gui.table_model import (  # noqa: E402
    COL_DATES,
    COL_NAME,
    COL_STATION,
    COL_X,
    COL_Y,
    FIRST_DATE_COLUMN,
    RainfallTableModel,
    build_model_from_rows,
)

D1 = dt.date(2024, 1, 1)
D2 = dt.date(2024, 1, 2)
D3 = dt.date(2024, 1, 3)


def make_model() -> RainfallTableModel:
    """Return a model with two stations and three date columns."""
    model = RainfallTableModel()
    model.add_date_columns(3, start_date=D1)
    model.add_station(Station("STA01", "STA01", 106.8, -6.2))
    model.add_station(Station("STA02", "STA02", 107.1, -6.5))
    return model


class TestModelShape(unittest.TestCase):
    def test_empty_model(self):
        model = RainfallTableModel()
        self.assertEqual(model.rowCount(), 0)
        self.assertEqual(model.columnCount(), FIRST_DATE_COLUMN)
        self.assertEqual(model.dates, [])
        self.assertEqual(model.stations, [])

    def test_name_column(self):
        model = make_model()
        index = model.index(0, COL_NAME)
        self.assertEqual(model.headerData(COL_NAME, Qt.Orientation.Horizontal), "Name")
        self.assertEqual(model.data(index, Qt.ItemDataRole.DisplayRole), "STA01")
        self.assertTrue(
            model.setData(index, "Bogor Station", Qt.ItemDataRole.EditRole)
        )
        self.assertEqual(model.station_at(0).station_name, "Bogor Station")

    def test_empty_name_falls_back_to_id(self):
        model = make_model()
        model.setData(model.index(0, COL_NAME), "  ", Qt.ItemDataRole.EditRole)
        self.assertEqual(model.station_at(0).station_name, "STA01")

    def test_dates_button_column(self):
        model = make_model()
        index = model.index(0, COL_DATES)
        self.assertEqual(
            model.headerData(COL_DATES, Qt.Orientation.Horizontal), "Dates"
        )
        self.assertEqual(
            model.data(index, Qt.ItemDataRole.DisplayRole), "Dates…"
        )
        # Not editable, not a paste target.
        self.assertFalse(
            model.flags(index) & Qt.ItemFlag.ItemIsEditable
        )
        self.assertFalse(model.setData(index, "x", Qt.ItemDataRole.EditRole))

    def test_row_and_column_counts(self):
        model = make_model()
        self.assertEqual(model.rowCount(), 2)
        self.assertEqual(model.columnCount(), FIRST_DATE_COLUMN + 3)

    def test_headers(self):
        model = make_model()
        self.assertEqual(
            model.headerData(COL_STATION, Qt.Orientation.Horizontal),
            "Station",
        )
        self.assertEqual(
            model.headerData(COL_NAME, Qt.Orientation.Horizontal), "Name"
        )
        self.assertEqual(model.headerData(COL_X, Qt.Orientation.Horizontal), "X")
        self.assertEqual(model.headerData(COL_Y, Qt.Orientation.Horizontal), "Y")
        self.assertEqual(
            model.headerData(FIRST_DATE_COLUMN, Qt.Orientation.Horizontal),
            "2024-01-01",
        )
        self.assertEqual(model.headerData(0, Qt.Orientation.Vertical), 1)

    def test_insert_rows(self):
        model = RainfallTableModel()
        self.assertTrue(model.insertRows(0, 3))
        self.assertEqual(model.rowCount(), 3)
        ids = [s.station_id for s in model.stations]
        self.assertEqual(len(set(ids)), 3, "generated ids must be unique")

    def test_remove_rows_drops_values(self):
        model = make_model()
        model.set_value(0, D1, 5.0)
        self.assertTrue(model.removeRows(0, 1))
        self.assertEqual(model.rowCount(), 1)
        self.assertEqual(model.observation_count(), 0)

    def test_add_date_columns_consecutive(self):
        model = RainfallTableModel()
        model.add_date_columns(3, start_date=D1)
        self.assertEqual(model.dates, [D1, D2, D3])

    def test_add_date_columns_continues_from_last(self):
        model = RainfallTableModel()
        model.add_date_columns(2, start_date=D1)
        model.add_date_columns(1)
        self.assertEqual(model.dates, [D1, D2, D3])

    def test_remove_date_column(self):
        model = make_model()
        model.set_value(0, D2, 7.0)
        self.assertTrue(model.remove_date_column(FIRST_DATE_COLUMN + 1))
        self.assertEqual(model.dates, [D1, D3])
        self.assertEqual(model.observation_count(), 0)

    def test_clear(self):
        model = make_model()
        model.set_value(0, D1, 1.0)
        model.clear()
        self.assertEqual(model.rowCount(), 0)
        self.assertEqual(model.columnCount(), FIRST_DATE_COLUMN)


class TestMissingVersusZero(unittest.TestCase):
    def test_unset_cell_is_none(self):
        model = make_model()
        self.assertIsNone(model.value_at(0, D1))

    def test_unset_cell_displays_empty(self):
        model = make_model()
        index = model.index(0, FIRST_DATE_COLUMN)
        self.assertIsNone(model.data(index, Qt.ItemDataRole.DisplayRole))

    def test_explicit_zero_is_stored(self):
        model = make_model()
        self.assertTrue(model.set_value(0, D1, 0.0))
        self.assertEqual(model.value_at(0, D1), 0.0)

    def test_clearing_a_cell_removes_it(self):
        model = make_model()
        model.set_value(0, D1, 4.0)
        model.setData(model.index(0, FIRST_DATE_COLUMN), "", Qt.ItemDataRole.EditRole)
        self.assertIsNone(model.value_at(0, D1))

    def test_zero_survives_dataset_round_trip(self):
        model = make_model()
        model.set_value(0, D1, 0.0)
        dataset = model.to_dataset()
        self.assertEqual(len(dataset.observations), 1)
        self.assertEqual(dataset.observations[0].rainfall_mm, 0.0)

    def test_missing_does_not_become_observation(self):
        model = make_model()
        model.set_value(0, D1, 3.0)
        dataset = model.to_dataset()
        self.assertEqual(len(dataset.observations), 1)


class TestEditing(unittest.TestCase):
    def test_set_rainfall_value(self):
        model = make_model()
        index = model.index(0, FIRST_DATE_COLUMN)
        self.assertTrue(model.setData(index, "12.5", Qt.ItemDataRole.EditRole))
        self.assertEqual(model.value_at(0, D1), 12.5)

    def test_comma_decimal_accepted(self):
        model = make_model()
        index = model.index(0, FIRST_DATE_COLUMN)
        self.assertTrue(model.setData(index, "12,5", Qt.ItemDataRole.EditRole))
        self.assertEqual(model.value_at(0, D1), 12.5)

    def test_negative_rejected(self):
        model = make_model()
        index = model.index(0, FIRST_DATE_COLUMN)
        self.assertFalse(model.setData(index, "-3", Qt.ItemDataRole.EditRole))
        self.assertIsNone(model.value_at(0, D1))

    def test_non_numeric_rejected(self):
        model = make_model()
        index = model.index(0, FIRST_DATE_COLUMN)
        self.assertFalse(model.setData(index, "abc", Qt.ItemDataRole.EditRole))

    def test_rename_station_moves_values(self):
        model = make_model()
        model.set_value(0, D1, 9.0)
        self.assertTrue(
            model.setData(model.index(0, COL_STATION), "NEW", Qt.ItemDataRole.EditRole)
        )
        self.assertEqual(model.station_at(0).station_id, "NEW")
        self.assertEqual(model.value_at(0, D1), 9.0)

    def test_rename_to_existing_id_rejected(self):
        model = make_model()
        self.assertFalse(
            model.setData(
                model.index(0, COL_STATION), "STA02", Qt.ItemDataRole.EditRole
            )
        )
        self.assertEqual(model.station_at(0).station_id, "STA01")

    def test_rename_to_empty_rejected(self):
        model = make_model()
        self.assertFalse(
            model.setData(model.index(0, COL_STATION), "  ", Qt.ItemDataRole.EditRole)
        )

    def test_edit_coordinate(self):
        model = make_model()
        self.assertTrue(
            model.setData(model.index(0, COL_X), "110.5", Qt.ItemDataRole.EditRole)
        )
        self.assertEqual(model.station_at(0).x, 110.5)

    def test_invalid_index_returns_false(self):
        model = make_model()
        from qgis.PyQt.QtCore import QModelIndex

        self.assertFalse(model.setData(QModelIndex(), "1", Qt.ItemDataRole.EditRole))


class TestUndo(unittest.TestCase):
    def test_undo_empty_stack(self):
        model = RainfallTableModel()
        self.assertFalse(model.can_undo())
        self.assertFalse(model.undo())

    def test_undo_value_edit(self):
        model = make_model()
        model.set_value(0, D1, 5.0)
        self.assertTrue(model.can_undo())
        self.assertTrue(model.undo())
        self.assertIsNone(model.value_at(0, D1))
        self.assertFalse(model.can_undo())

    def test_undo_station_rename(self):
        model = make_model()
        model.set_value(0, D1, 9.0)
        model.setData(model.index(0, COL_STATION), "NEW", Qt.ItemDataRole.EditRole)
        model.undo()
        self.assertEqual(model.station_at(0).station_id, "STA01")
        self.assertEqual(model.value_at(0, D1), 9.0)

    def test_undo_name_edit(self):
        model = make_model()
        model.setData(model.index(0, COL_NAME), "X", Qt.ItemDataRole.EditRole)
        model.undo()
        self.assertEqual(model.station_at(0).station_name, "STA01")

    def test_undo_clears_on_clear(self):
        model = make_model()
        model.set_value(0, D1, 1.0)
        model.clear()
        self.assertFalse(model.can_undo())

    def test_undo_stack_bounded(self):
        model = make_model()
        for offset in range(60):
            model.set_value(0, D1, float(offset))
        self.assertLessEqual(len(model._undo_stack), 50)


class TestCopy(unittest.TestCase):
    def test_copy_range(self):
        model = make_model()
        model.set_value(0, D1, 1.5)
        text = model.copy_text(
            model.index(0, COL_STATION), model.index(1, FIRST_DATE_COLUMN)
        )
        lines = text.split("\n")
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0].split("\t")[0], "STA01")
        self.assertEqual(lines[0].split("\t")[-1], "1.5")
        self.assertEqual(lines[1].split("\t")[-1], "")

    def test_copy_invalid_range(self):
        model = make_model()
        self.assertEqual(model.copy_text(None, None), "")


class TestValidationIndicators(unittest.TestCase):
    def test_missing_cell_is_amber(self):
        model = make_model()
        index = model.index(0, FIRST_DATE_COLUMN)
        background = model.data(index, Qt.ItemDataRole.BackgroundRole)
        self.assertIsNotNone(background)
        self.assertEqual(background.name().upper(), "#FFF4D6")

    def test_filled_cell_has_no_background(self):
        model = make_model()
        model.set_value(0, D1, 2.0)
        index = model.index(0, FIRST_DATE_COLUMN)
        self.assertIsNone(model.data(index, Qt.ItemDataRole.BackgroundRole))

    def test_zero_rainfall_is_not_flagged(self):
        model = make_model()
        model.set_value(0, D1, 0.0)
        index = model.index(0, FIRST_DATE_COLUMN)
        self.assertIsNone(model.data(index, Qt.ItemDataRole.BackgroundRole))

    def test_bad_coordinate_is_red(self):
        model = make_model()
        model.setData(model.index(0, COL_X), "999", Qt.ItemDataRole.EditRole)
        index = model.index(0, COL_X)
        background = model.data(index, Qt.ItemDataRole.BackgroundRole)
        self.assertIsNotNone(background)
        self.assertEqual(background.name().upper(), "#FFC8C8")


class TestPaste(unittest.TestCase):
    def test_paste_single_row(self):
        model = RainfallTableModel()
        model.add_date_columns(3, start_date=D1)
        self.assertTrue(
            model.paste_text("STA01\tBogor\t106.8\t-6.2\t1\t2\t3", 0, 0)
        )
        self.assertEqual(model.rowCount(), 1)
        self.assertEqual(model.station_at(0).station_id, "STA01")
        self.assertEqual(model.station_at(0).station_name, "Bogor")
        self.assertEqual(model.station_at(0).x, 106.8)
        self.assertEqual(model.value_at(0, D1), 1.0)
        self.assertEqual(model.value_at(0, D3), 3.0)

    def test_paste_multiple_rows(self):
        model = RainfallTableModel()
        model.add_date_columns(2, start_date=D1)
        text = "A\tA\t1\t2\t3\t4\nB\tB\t5\t6\t7\t8"
        self.assertTrue(model.paste_text(text, 0, 0))
        self.assertEqual(model.rowCount(), 2)
        self.assertEqual(model.value_at(1, D2), 8.0)

    def test_paste_grows_table(self):
        model = RainfallTableModel()
        self.assertTrue(model.paste_text("A\tA\t1\t2\t3\t4\t5", 0, 0))
        self.assertEqual(model.rowCount(), 1)
        self.assertEqual(len(model.dates), 3)

    def test_paste_blank_cells_stay_missing(self):
        model = RainfallTableModel()
        model.add_date_columns(3, start_date=D1)
        # Station, Name, X, Y, then one cell per date; the middle date is blank.
        model.paste_text("A\tA\t1\t2\t3\t\t5", 0, 0)
        self.assertEqual(model.value_at(0, D1), 3.0)
        self.assertIsNone(model.value_at(0, D2))
        self.assertEqual(model.value_at(0, D3), 5.0)

    def test_paste_empty_text_returns_false(self):
        model = RainfallTableModel()
        self.assertFalse(model.paste_text("   \n  ", 0, 0))

    def test_paste_at_offset(self):
        model = RainfallTableModel()
        model.add_date_columns(3, start_date=D1)
        model.add_station(Station("A", "A", 1.0, 2.0))
        self.assertTrue(model.paste_text("5\t6", 0, FIRST_DATE_COLUMN + 1))
        self.assertIsNone(model.value_at(0, D1))
        self.assertEqual(model.value_at(0, D2), 5.0)
        self.assertEqual(model.value_at(0, D3), 6.0)

    def test_paste_skips_button_column(self):
        model = RainfallTableModel()
        model.add_date_columns(2, start_date=D1)
        # Pasting at the button column shifts right: values land on dates.
        self.assertTrue(model.paste_text("3\t4", 0, COL_DATES))
        self.assertEqual(model.value_at(0, D1), 3.0)
        self.assertEqual(model.value_at(0, D2), 4.0)


class TestDatasetConversion(unittest.TestCase):
    def test_to_dataset(self):
        model = make_model()
        model.set_value(0, D1, 1.0)
        model.set_value(1, D2, 2.0)
        dataset = model.to_dataset()
        self.assertEqual(len(dataset.stations), 2)
        self.assertEqual(len(dataset.observations), 2)
        self.assertEqual(
            dataset.observations[0].interval, ObservationInterval.DAILY
        )

    def test_to_dataset_timestamps_are_utc(self):
        model = make_model()
        model.set_value(0, D1, 1.0)
        observation = model.to_dataset().observations[0]
        self.assertIsNotNone(observation.timestamp.tzinfo)
        self.assertEqual(observation.timestamp.date(), D1)

    def test_set_dataset(self):
        dataset = RainfallDataset()
        dataset.add_station(Station("A", "A", 1.0, 2.0))
        dataset.add_station(Station("B", "B", 3.0, 4.0))
        dataset.add_observation(
            Observation(
                "A",
                dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc),
                5.0,
            )
        )
        dataset.add_observation(
            Observation(
                "B",
                dt.datetime(2024, 1, 2, tzinfo=dt.timezone.utc),
                6.0,
            )
        )

        model = RainfallTableModel()
        model.set_dataset(dataset)
        self.assertEqual(model.rowCount(), 2)
        self.assertEqual(model.dates, [D1, D2])
        self.assertEqual(model.value_at(0, D1), 5.0)
        self.assertEqual(model.value_at(1, D2), 6.0)

    def test_round_trip_preserves_values(self):
        model = make_model()
        model.set_value(0, D1, 1.5)
        model.set_value(1, D3, 0.0)

        other = RainfallTableModel()
        other.set_dataset(model.to_dataset())
        self.assertEqual(other.value_at(0, D1), 1.5)
        self.assertEqual(other.value_at(1, D3), 0.0)
        self.assertIsNone(other.value_at(0, D2))

    def test_validation_report_flags_null_island(self):
        model = RainfallTableModel()
        model.add_station(Station("A", "A", 0.0, 0.0))
        report = model.validation_report()
        self.assertTrue(report.warnings)

    def test_validation_report_clean_for_valid_data(self):
        model = make_model()
        model.set_value(0, D1, 1.0)
        report = model.validation_report()
        self.assertFalse(report.has_errors)


class TestCrs(unittest.TestCase):
    def test_default_crs(self):
        self.assertEqual(RainfallTableModel().crs_authid, "EPSG:4326")

    def test_new_stations_use_selected_crs(self):
        model = RainfallTableModel()
        model.set_crs_authid("EPSG:32748")
        model.insertRows(0, 1)
        self.assertEqual(model.station_at(0).crs_authid, "EPSG:32748")

    def test_changing_crs_relabels_existing_stations(self):
        model = make_model()
        model.set_crs_authid("EPSG:32748")
        self.assertEqual(model.station_at(0).crs_authid, "EPSG:32748")
        self.assertEqual(model.station_at(1).crs_authid, "EPSG:32748")

    def test_empty_crs_ignored(self):
        model = make_model()
        model.set_crs_authid("   ")
        self.assertEqual(model.crs_authid, "EPSG:4326")


class TestHelpers(unittest.TestCase):
    def test_build_model_from_rows(self):
        model = build_model_from_rows(
            [("A", 1.0, 2.0, 3.0, 4.0), ("B", 5.0, 6.0, 7.0, 8.0)],
            [D1, D2],
        )
        self.assertEqual(model.rowCount(), 2)
        self.assertEqual(model.columnCount(), FIRST_DATE_COLUMN + 2)
        self.assertEqual(model.value_at(0, D1), 3.0)
        self.assertEqual(model.value_at(1, D2), 8.0)

    def test_build_model_skips_short_rows(self):
        model = build_model_from_rows([("A", 1.0)], [D1])
        self.assertEqual(model.rowCount(), 0)

    def test_column_for_date(self):
        model = make_model()
        self.assertEqual(model.column_for_date(D1), FIRST_DATE_COLUMN)
        self.assertIsNone(model.column_for_date(dt.date(2030, 1, 1)))

    def test_date_for_column(self):
        model = make_model()
        self.assertEqual(model.date_for_column(FIRST_DATE_COLUMN + 2), D3)
        self.assertIsNone(model.date_for_column(COL_X))

    def test_observation_count(self):
        model = make_model()
        model.set_value(0, D1, 1.0)
        model.set_value(0, D2, 0.0)
        self.assertEqual(model.observation_count(), 2)

    def test_station_values_round_trip(self):
        model = make_model()
        model.set_value(0, D1, 1.5)
        model.set_value(0, D2, 0.0)
        pairs = dict(model.station_values(0))
        self.assertEqual(pairs[D1], 1.5)
        self.assertEqual(pairs[D2], 0.0)
        self.assertIsNone(pairs[D3])

    def test_set_station_values(self):
        model = make_model()
        model.set_value(0, D1, 1.0)
        model.set_station_values(0, {D1: None, D2: 7.0})
        self.assertIsNone(model.value_at(0, D1))
        self.assertEqual(model.value_at(0, D2), 7.0)
        self.assertIsNone(model.value_at(0, D3))  # untouched date keeps None

    def test_station_values_empty_row(self):
        model = RainfallTableModel()
        self.assertEqual(model.station_values(0), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
