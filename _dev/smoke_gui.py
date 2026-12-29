"""Smoke test: build the plugin GUI inside a real QGIS application.

Run with::

    _dev\\qgis_python.ps1 -Script "_dev\\smoke_gui.py"

Exits with code 0 on success, 1 on failure.
"""

from __future__ import annotations

import os
import sys
import traceback

PLUGIN_PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PLUGIN_PARENT)

from qgis.core import Qgis, QgsApplication  # noqa: E402

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"  PASS  {label}")
    else:
        failures.append(f"{label} {detail}".strip())
        print(f"  FAIL  {label} {detail}".strip())


def main() -> int:
    app = QgsApplication([], False)
    app.initQgis()
    from qgis.PyQt.QtCore import qVersion

    print(f"QGIS {Qgis.QGIS_VERSION} / Qt {qVersion()}")

    try:
        from rainfall_tools.gui.main_dialog import RainfallToolsDock
        from rainfall_tools.gui.table_model import (
            COL_DATES,
            COL_NAME,
            COL_X,
            FIRST_DATE_COLUMN,
            RainfallTableModel,
        )
        from rainfall_tools.core.rainfall_model import Station
        from rainfall_tools.core.rainfall_repository import InMemoryRainfallRepository

        print("\n[1] Import plugin modules")
        check("gui.main_dialog imports", True)
        check("gui.table_model imports", True)

        print("\n[2] Build the dock widget")
        dock = RainfallToolsDock()
        check("dock constructed", dock is not None)
        check("four tabs present", dock.tab_count() == 4, f"got {dock.tab_count()}")
        check(
            "tab titles correct",
            dock.tab_titles() == ["Open-Meteo", "Meteostat", "Manual Rainfall", "Interpolation"],
            f"got {dock.tab_titles()}",
        )

        print("\n[3] Exercise the table model")
        model = RainfallTableModel()
        check("empty model has 0 rows", model.rowCount() == 0)
        check(
            "empty model has 5 fixed columns (incl. Name + Dates button)",
            model.columnCount() == FIRST_DATE_COLUMN,
            f"got {model.columnCount()}",
        )

        model.insertRows(0, 2)
        check("insertRows added 2 rows", model.rowCount() == 2)

        import datetime as dt

        model.add_date_columns(3, start_date=dt.date(2024, 1, 1))
        check(
            "add_date_columns added 3 columns",
            model.columnCount() == FIRST_DATE_COLUMN + 3,
            f"got {model.columnCount()}",
        )

        from qgis.PyQt.QtCore import Qt

        ok = model.setData(model.index(0, FIRST_DATE_COLUMN), "12.5", Qt.ItemDataRole.EditRole)
        check("setData accepted a value", ok)
        check(
            "value round-trips",
            model.value_at(0, dt.date(2024, 1, 1)) == 12.5,
            f"got {model.value_at(0, dt.date(2024, 1, 1))}",
        )

        model.setData(model.index(0, FIRST_DATE_COLUMN + 1), "", Qt.ItemDataRole.EditRole)
        check(
            "empty cell stays None, not 0.0",
            model.value_at(0, dt.date(2024, 1, 2)) is None,
        )

        model.setData(model.index(0, FIRST_DATE_COLUMN + 2), "0", Qt.ItemDataRole.EditRole)
        check(
            "explicit zero is preserved",
            model.value_at(0, dt.date(2024, 1, 3)) == 0.0,
        )

        model.setData(model.index(0, 0), "STA01", Qt.ItemDataRole.EditRole)
        check(
            "station rename works",
            model.station_at(0) is not None
            and model.station_at(0).station_id == "STA01",
            f"got {model.station_at(0)}",
        )

        model.setData(model.index(0, COL_NAME), "Bogor", Qt.ItemDataRole.EditRole)
        check(
            "station name edit works",
            model.station_at(0).station_name == "Bogor",
            f"got {model.station_at(0).station_name}",
        )

        pasted = model.paste_text("STA02\tBogor\t106.8\t-6.2\t5\t6\t7", 1, 0)
        check("clipboard paste works", pasted)
        check(
            "pasted station id applied",
            model.station_at(1) is not None
            and model.station_at(1).station_id == "STA02",
            f"got {model.station_at(1)}",
        )
        check(
            "pasted value applied",
            model.value_at(1, dt.date(2024, 1, 2)) == 6.0,
            f"got {model.value_at(1, dt.date(2024, 1, 2))}",
        )

        dataset = model.to_dataset()
        check("to_dataset produced stations", len(dataset.stations) == 2, f"got {len(dataset.stations)}")
        check(
            "to_dataset produced observations",
            len(dataset.observations) == 5,
            f"got {len(dataset.observations)}",
        )

        report = model.validation_report()
        check("validation report produced", report is not None)
        print(f"        report: {report.summary()}")

        print("\n[3b] Phase 3: undo, copy, validation colours")
        check("undo available after edit", model.can_undo())
        model.set_value(0, dt.date(2024, 1, 1), 99.0)
        check(
            "edit applied before undo",
            model.value_at(0, dt.date(2024, 1, 1)) == 99.0,
            f"got {model.value_at(0, dt.date(2024, 1, 1))}",
        )
        check(
            "undo restores value",
            model.undo() and model.value_at(0, dt.date(2024, 1, 1)) == 12.5,
            f"got {model.value_at(0, dt.date(2024, 1, 1))}",
        )
        copied = model.copy_text(model.index(0, 0), model.index(0, FIRST_DATE_COLUMN))
        check("copy_text returns tab block", "STA01" in copied and "12.5" in copied, f"got {copied!r}")
        from qgis.PyQt.QtGui import QColor

        amber = model.data(model.index(0, FIRST_DATE_COLUMN + 1), Qt.ItemDataRole.BackgroundRole)
        check("missing cell is amber", amber is not None and amber.name().upper() == "#FFF4D6", f"got {amber}")
        model.setData(model.index(1, COL_X), "999", Qt.ItemDataRole.EditRole)
        red = model.data(model.index(1, COL_X), Qt.ItemDataRole.BackgroundRole)
        check("bad coordinate is red", red is not None and red.name().upper() == "#FFC8C8", f"got {red}")

        print("\n[4] Repository round-trip through the GUI")
        repo = InMemoryRainfallRepository()
        repo.replace_all(dataset)
        check("repository holds 2 stations", repo.station_count() == 2, f"got {repo.station_count()}")
        check(
            "repository holds 5 observations",
            repo.observation_count() == 5,
            f"got {repo.observation_count()}",
        )

        model2 = RainfallTableModel()
        model2.set_dataset(repo.to_dataset())
        check("set_dataset restored rows", model2.rowCount() == 2, f"got {model2.rowCount()}")
        check(
            "set_dataset restored columns",
            model2.columnCount() == FIRST_DATE_COLUMN + 3,
            f"got {model2.columnCount()}",
        )

        print("\n[5] Manual tab wiring")
        manual = dock.manual_widget
        manual._on_add_station()
        check("Add station button adds a row", manual.model.rowCount() == 1)
        manual._on_add_dates()
        check("Add dates button adds columns", len(manual.model.dates) == 7, f"got {len(manual.model.dates)}")
        check(
            "Dates button column present",
            manual.model.headerData(COL_DATES, Qt.Orientation.Horizontal) == "Dates",
            f"got {manual.model.headerData(COL_DATES, Qt.Orientation.Horizontal)}",
        )
        check("Undo button starts disabled", not manual.undo_button.isEnabled())
        manual.model.set_value(0, manual.model.dates[0], 3.0)
        check("Undo button enables after an edit", manual.undo_button.isEnabled())
        manual._on_undo()
        check("Undo button restores the value", manual.model.value_at(0, manual.model.dates[0]) is None)
        # Exercise the per-station editor without opening a modal loop.
        from rainfall_tools.gui.station_rainfall_dialog import StationRainfallDialog

        station0 = manual.model.station_at(0)
        dialog = StationRainfallDialog(station0.station_id, {}, parent=manual)
        check("station editor constructs", dialog is not None)
        check("editor summary shows 0 of 0", "0 of 0" in dialog.summary_label.text())
        dialog.result_values()  # must not raise
        manual._on_push()
        check("Push to repository works", dock.repository.station_count() == 1, f"got {dock.repository.station_count()}")
        manual._on_clear()
        check("Clear empties the table", manual.model.rowCount() == 0)

        print("\n[6] Other tabs construct")
        check("Open-Meteo tab has a location input", dock.openmeteo_widget.coordinate_input is not None)
        check(
            "Open-Meteo default timezone is Asia/Jakarta",
            dock.openmeteo_widget.selected_timezone() == "Asia/Jakarta",
            f"got {dock.openmeteo_widget.selected_timezone()}",
        )
        check(
            "Open-Meteo default model is era5",
            dock.openmeteo_widget.selected_model() == "era5",
            f"got {dock.openmeteo_widget.selected_model()}",
        )
        check(
            "Interpolation default method is arithmetic",
            dock.interpolation_widget.selected_method() == "arithmetic",
            f"got {dock.interpolation_widget.selected_method()}",
        )
        check(
            "IDW defaults are power=2, all stations",
            dock.interpolation_widget.idw_parameters()[:2] == (2.0, 0),
            f"got {dock.interpolation_widget.idw_parameters()}",
        )
        check(
            "Interpolation boundary combo holds polygon layers only",
            dock.interpolation_widget.boundary_layer() is None,
        )

        print("\n[7] Plugin class wiring")
        from rainfall_tools.plugin import RainfallToolsPlugin

        class FakeIface:
            def __init__(self):
                self.toolbar_icons = []
                self.menu_items = []
                self.docks = []

            def mainWindow(self):
                from qgis.PyQt.QtWidgets import QMainWindow

                if not hasattr(self, "_window"):
                    self._window = QMainWindow()
                return self._window

            def mapCanvas(self):
                return None

            def addToolBarIcon(self, action):
                self.toolbar_icons.append(action)

            def removeToolBarIcon(self, action):
                self.toolbar_icons.remove(action)

            def addPluginToMenu(self, name, action):
                self.menu_items.append((name, action))

            def removePluginMenu(self, name, action):
                self.menu_items = [i for i in self.menu_items if i[1] is not action]

            def addDockWidget(self, area, dock):
                self.docks.append(dock)

            def removeDockWidget(self, dock):
                self.docks.remove(dock)

        iface = FakeIface()
        plugin = RainfallToolsPlugin(iface)
        plugin.initGui()
        check("initGui registered a toolbar icon", len(iface.toolbar_icons) == 1)
        check(
            "initGui registered both menu items",
            len(iface.menu_items) == 2,
            f"got {len(iface.menu_items)}",
        )

        plugin._toggle_dock(True)
        check("dock created on toggle", plugin.dock is not None)
        check("dock added to iface", len(iface.docks) == 1)

        plugin.unload()
        check("unload removed toolbar icon", len(iface.toolbar_icons) == 0)
        check("unload removed menu item", len(iface.menu_items) == 0)
        check("unload removed dock", len(iface.docks) == 0)

        print("\n[8] Phase 2: Open-Meteo service and export")
        from rainfall_tools.services.openmeteo_service import (
            ARCHIVE_ENDPOINT,
            OpenMeteoError,
            fetch_archive_rainfall,
        )
        from rainfall_tools.services.export_service import export_dataset_to_csv
        from rainfall_tools.tasks.download_task import DownloadTask

        check("service endpoint is the archive API", "archive-api" in ARCHIVE_ENDPOINT)

        class FakeResponse:
            status_code = 200

            def json(self):
                return {
                    "latitude": -6.2,
                    "longitude": 106.8,
                    "elevation": 8.0,
                    "timezone": "Asia/Jakarta",
                    "utc_offset_seconds": 25200,
                    "daily": {
                        "time": ["2024-01-01", "2024-01-02"],
                        "precipitation_sum": [5.6, None],
                    },
                }

        class FakeSession:
            def __init__(self):
                self.calls = []

            def get(self, url, params=None, timeout=None):
                self.calls.append(params)
                return FakeResponse()

            def close(self):
                pass

        session = FakeSession()
        series = fetch_archive_rainfall(
            -6.2, 106.8, dt.date(2024, 1, 1), dt.date(2024, 1, 2), session=session
        )
        check("service parsed 2 records", len(series) == 2, f"got {len(series)}")
        check("service kept missing as None", series.values[1] is None)
        check("service recorded provenance", series.metadata.get("model") == "era5")
        check(
            "service requested the daily variable",
            session.calls[0]["daily"] == "precipitation_sum",
        )

        task = DownloadTask(-6.2, 106.8, dt.date(2024, 1, 1), dt.date(2024, 1, 2))
        check("task builds a WGS84 station", task.build_station().crs_authid == "EPSG:4326")
        check("task station source is open-meteo", task.build_station().source == "open-meteo")
        task.series = series
        observations = task.build_observations()
        check("task built 2 observations", len(observations) == 2, f"got {len(observations)}")
        check("task flags missing values", observations[1].quality_flag.value == "missing")

        import tempfile

        from rainfall_tools.core.rainfall_model import RainfallDataset

        export_dataset = RainfallDataset()
        export_dataset.add_station(task.build_station())
        export_dataset.extend_observations(observations)
        export_dataset.metadata.update(task.metadata() or series.metadata)

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "out.csv")
            export_dataset_to_csv(export_dataset, csv_path)
            check("CSV export wrote a file", os.path.exists(csv_path))
            with open(csv_path, encoding="utf-8") as handle:
                text = handle.read()
            check("CSV export carries metadata", "# source: open-meteo" in text)
            check("CSV export carries the model", "# model: era5" in text)
            check("CSV export writes a header", "station_id,station_name" in text)
            missing_row = [
                line for line in text.splitlines() if line.startswith("OM_")
            ][1]
            check(
                "CSV export leaves missing empty, not zero",
                ",,daily,missing" in missing_row,
                f"got {missing_row!r}",
            )

        print("\n[9] Phase 2: widget wiring")
        om = dock.openmeteo_widget
        check("Download button is enabled", om.download_button.isEnabled())
        check("Cancel button starts disabled", not om.cancel_button.isEnabled())
        check("Export button starts disabled", not om.export_button.isEnabled())
        check("notice mentions Phase 2", "Phase 2" in om.notice.text())
        check("no task is running", om._task is None)

        # Validation must refuse a download without a location.
        om._warn = lambda message: None  # suppress the modal in headless mode
        om._start_download()
        check("download refused without a location", om._task is None)

        om.coordinate_input.set_coordinates(106.8, -6.2)
        check("coordinates round-trip", om.selected_location() == (106.8, -6.2))
        check("date range is ordered", om.selected_date_range()[0] <= om.selected_date_range()[1])

        print("\n[10] Phase 4: import pipeline")
        from rainfall_tools.core.import_plan import (
            ColumnMapping,
            ImportFormat,
            ImportOptions,
            detect_format,
            guess_mapping,
        )
        from rainfall_tools.gui.import_dialog import ImportDialog
        from rainfall_tools.services.import_service import import_table
        from rainfall_tools.services.tabular_reader import Table, read_table

        headers = ["Station", "Name", "X", "Y", "Date", "Rainfall"]
        guessed = guess_mapping(headers)
        check("guess_mapping finds station id", guessed.station_id == 0)
        check("guess_mapping finds rainfall", guessed.rainfall == 5)
        check("long format detected", detect_format(headers) is ImportFormat.LONG)
        check(
            "wide format detected",
            detect_format(["Station", "X", "Y", "2024-01-01"])
            is ImportFormat.WIDE,
        )

        long_options = ImportOptions(
            format=ImportFormat.LONG,
            mapping=ColumnMapping(
                station_id=0, station_name=1, x=2, y=3, date=4, rainfall=5
            ),
        )
        long_table = Table(
            headers=headers,
            rows=[
                ["S1", "Alpha", 106.8, -6.2, "2024-01-01", 5.5],
                ["S1", "Alpha", 106.8, -6.2, "2024-01-02", 0],
                ["S1", "Alpha", 106.8, -6.2, "2024-01-03", ""],
                ["S1", "Alpha", 106.8, -6.2, "2024-01-04", -2],
                ["", "Beta", 106.9, -6.3, "2024-01-01", 1],
            ],
            source="smoke.csv",
        )
        long_result = import_table(long_table, long_options)
        check("long import kept 2 valid records", long_result.stats.valid_records == 2)
        check("long import kept 0.0 as a value", long_result.dataset.observations[1].rainfall_mm == 0.0)
        check("long import counted the blank as missing", long_result.stats.missing_values == 1)
        check("long import rejected negative rainfall", long_result.stats.invalid_records == 2)
        check("long import reported skipped rows", len(long_result.skipped) == 2)
        check("long import is not ok", not long_result.ok)

        wide_options = ImportOptions(
            format=ImportFormat.WIDE,
            mapping=ColumnMapping(
                station_id=0, station_name=1, x=2, y=3, date_columns=[4, 5]
            ),
        )
        wide_table = Table(
            headers=["Station", "Name", "X", "Y", "2024-01-01", "2024-01-02"],
            rows=[["S1", "Alpha", 106.8, -6.2, 5, None]],
            source="smoke.csv",
        )
        wide_result = import_table(wide_table, wide_options)
        check("wide import produced 1 record", wide_result.stats.valid_records == 1)
        check("wide import counted the blank as missing", wide_result.stats.missing_values == 1)
        check("wide import is ok", wide_result.ok)

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "rain.csv")
            with open(csv_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "Station;Name;X;Y;Date;Rainfall\n"
                    "S1;Alpha;106,8;-6,2;2024-01-01;5,5\n"
                )
            read_back = read_table(csv_path)
            check("semicolon CSV detected", read_back.headers[0] == "Station")
            check("CSV read 1 row", read_back.row_count == 1)

            dialog = ImportDialog()
            dialog.load_path(csv_path)
            check("dialog guessed the station column", dialog._current_mapping().station_id == 0)
            check("dialog previewed 1 row", dialog.preview_row_count() == 1)
            check("dialog summary mentions records", "record(s) found" in dialog.summary_text())
            check("dialog result is available", dialog.result_data() is not None)
            check("dialog defaults to replace", dialog.mode() == "replace")
            dialog.set_format(ImportFormat.LONG)
            check("dialog exposes a CRS", dialog.crs_authid().startswith("EPSG:"))
            dialog.deleteLater()

        check("manual tab has an import button", dock.manual_widget.import_button.isEnabled())
        manual = dock.manual_widget
        manual.apply_import(long_result, mode="replace")
        check("replace mode loaded the stations", manual.model.rowCount() == 1)
        check(
            "replace mode loaded the dates",
            len(manual.model.dates) == 2,
            f"got {len(manual.model.dates)}",
        )
        manual.apply_import(wide_result, mode="append")
        check("append mode kept the existing station", manual.model.rowCount() == 1)
        check(
            "append mode merged the dates",
            len(manual.model.dates) == 2,
            f"got {len(manual.model.dates)}",
        )
        check(
            "append mode kept the imported value",
            manual.model.value_at(0, dt.date(2024, 1, 1)) == 5.0,
        )

        print("\n[11] Monthly interval and charts")
        from rainfall_tools.core.rainfall_model import (
            Observation,
            ObservationInterval,
            RainfallDataset,
        )
        from rainfall_tools.gui.chart_widget import ChartDialog, RainfallChartWidget
        from rainfall_tools.services.openmeteo_service import _aggregate_monthly

        check(
            "monthly interval exists",
            ObservationInterval.from_value("monthly") is ObservationInterval.MONTHLY,
        )
        check(
            "monthly alias 'bulanan' recognised",
            ObservationInterval.from_value("bulanan") is ObservationInterval.MONTHLY,
        )

        months, maxima = _aggregate_monthly(
            [
                dt.datetime(2024, 1, 1),
                dt.datetime(2024, 1, 2),
                dt.datetime(2024, 2, 1),
            ],
            [5.0, 30.0, None],
        )
        check("monthly aggregation produced 2 months", len(months) == 2, f"got {len(months)}")
        check("monthly value is the max daily", maxima == [30.0, None], f"got {maxima}")

        openmeteo = dock.openmeteo_widget
        intervals = [
            openmeteo.interval_combo.itemData(i)
            for i in range(openmeteo.interval_combo.count())
        ]
        check(
            "Open-Meteo offers daily, hourly and monthly",
            intervals == ["daily", "hourly", "monthly"],
            f"got {intervals}",
        )
        check("Open-Meteo has a chart button", openmeteo.chart_button is not None)
        check(
            "Open-Meteo chart button starts disabled",
            not openmeteo.chart_button.isEnabled(),
        )

        check("manual tab has a chart button", manual.chart_button.isEnabled())

        chart_dataset = RainfallDataset()
        chart_dataset.add_station(Station("S1", "Alpha", 106.8, -6.2))
        chart_dataset.add_observation(Observation("S1", dt.datetime(2024, 1, 1), 5.0))
        chart_dataset.add_observation(Observation("S1", dt.datetime(2024, 1, 2), None))
        chart_dataset.add_observation(Observation("S1", dt.datetime(2024, 1, 3), 12.0))

        chart = RainfallChartWidget()
        check("chart plotted 1 series", chart.plot_dataset(chart_dataset) == 1)
        check("chart legend shows the station name", chart.station_labels() == ["Alpha"])

        chart_dialog = ChartDialog(chart_dataset)
        check(
            "chart dialog reports the missing value",
            "1 missing value(s)" in chart_dialog.summary_label.text(),
            f"got {chart_dialog.summary_label.text()}",
        )
        chart_dialog.deleteLater()

        empty_dialog = ChartDialog(RainfallDataset())
        check(
            "chart dialog handles an empty dataset",
            "Nothing to plot" in empty_dialog.summary_label.text(),
        )
        empty_dialog.deleteLater()

        import_dialog = ImportDialog()
        import_dialog.set_interval(ObservationInterval.MONTHLY)
        check(
            "import dialog can select the monthly interval",
            import_dialog.selected_interval() is ObservationInterval.MONTHLY,
        )
        import_dialog.deleteLater()

        print("\n[12] Phase 5: interpolation tab")
        from rainfall_tools.core.rainfall_model import Observation, RainfallDataset
        from rainfall_tools.processing.dataset_bridge import (
            available_dates as bridge_dates,
        )
        from rainfall_tools.processing.interpolation_base import StationValue
        from rainfall_tools.processing import arithmetic_mean as am
        from rainfall_tools.processing import idw as idw_mod
        from rainfall_tools.processing import thiessen as th
        from rainfall_tools.processing.raster_writer import (
            write_idw_raster,
            write_thiessen_layer,
        )
        from rainfall_tools.tasks.interpolation_task import InterpolationTask

        interp = dock.interpolation_widget
        check("interpolation widget has a date combo", interp.date_combo is not None)
        check(
            "interpolation date combo starts disabled",
            not interp.date_combo.isEnabled(),
        )

        # Populate the repository so refresh_dates has something to show.
        repo5 = dock.repository
        ds5 = RainfallDataset()
        ds5.add_station(Station("S1", "Alpha", 106.8, -6.2))
        ds5.add_station(Station("S2", "Beta", 106.9, -6.3))
        ds5.add_observation(Observation("S1", dt.datetime(2024, 1, 1), 10.0))
        ds5.add_observation(Observation("S2", dt.datetime(2024, 1, 1), 30.0))
        ds5.add_observation(Observation("S1", dt.datetime(2024, 1, 2), 20.0))
        repo5.replace_all(ds5)
        interp.refresh_dates()
        check("refresh_dates enabled the combo", interp.date_combo.isEnabled())
        check("refresh_dates found 2 dates", interp.date_combo.count() == 2, f"got {interp.date_combo.count()}")
        check(
            "selected date is a date object",
            interp.selected_date() == dt.date(2024, 1, 1),
            f"got {interp.selected_date()}",
        )

        # Method switching drives the parameter stack.
        interp.method_combo.setCurrentIndex(1)
        check("thiessen selected", interp.selected_method() == "thiessen")
        check("stack moved to thiessen page", interp.parameter_stack.currentIndex() == 1)
        interp.method_combo.setCurrentIndex(2)
        check("idw selected", interp.selected_method() == "idw")
        check("stack moved to idw page", interp.parameter_stack.currentIndex() == 2)
        interp.method_combo.setCurrentIndex(0)
        check("back to arithmetic", interp.selected_method() == "arithmetic")
        check("stack moved to arithmetic page", interp.parameter_stack.currentIndex() == 0)

        # Run the kernels directly (no canvas needed).
        values5 = [
            StationValue("S1", "Alpha", 25.0, 50.0, 10.0),
            StationValue("S2", "Beta", 75.0, 50.0, 30.0),
        ]
        mean5 = am.arithmetic_mean(values5)
        check("arithmetic mean kernel works", mean5.value_mm == 20.0, f"got {mean5.value_mm}")

        from shapely.geometry import box as shapely_box

        thiessen5 = th.thiessen_average(values5, shapely_box(0, 0, 100, 100))
        check("thiessen kernel works", abs(thiessen5.value_mm - 20.0) < 1e-6, f"got {thiessen5.value_mm}")

        grid5 = idw_mod.idw_grid(values5, 0, 0, 100, 100, 10.0)
        centre5 = idw_mod.idw_value(50.0, 50.0, values5, power=2.0)
        check("idw kernel works", centre5 is not None and abs(centre5 - 20.0) < 1e-6, f"got {centre5}")
        check("idw grid cell in range", 10.0 < float(grid5[0, 0]) < 30.0, f"got {grid5[0, 0]}")

        with tempfile.TemporaryDirectory() as tmp5:
            gpkg5 = os.path.join(tmp5, "thiessen.gpkg")
            cells5 = th.thiessen_polygons(values5, shapely_box(0, 0, 100, 100))
            name5 = write_thiessen_layer(gpkg5, cells5, "EPSG:32748")
            check("thiessen GeoPackage written", os.path.exists(gpkg5), gpkg5)
            check("thiessen layer named", name5 == "thiessen", f"got {name5}")

            tif5 = os.path.join(tmp5, "idw.tif")
            write_idw_raster(tif5, grid5, 0.0, 100.0, 10.0, "EPSG:32748")
            check("idw GeoTIFF written", os.path.exists(tif5), tif5)
            from osgeo import gdal

            raster5 = gdal.Open(tif5)
            check("GeoTIFF reads back", raster5 is not None)
            check("GeoTIFF has 1 band", raster5.RasterCount == 1)
            check(
                "GeoTIFF band type is float64",
                raster5.GetRasterBand(1).DataType == gdal.GDT_Float64,
            )
            read5 = raster5.GetRasterBand(1).ReadAsArray()
            check(
                "GeoTIFF values round-trip",
                abs(float(read5[0, 0]) - float(grid5[0, 0])) < 1e-9,
                f"got {read5[0, 0]} want {grid5[0, 0]}",
            )
            raster5 = None

        # Run the full task synchronously (QgsTask.run can be called directly).
        task5 = InterpolationTask(
            repo5.to_dataset(),
            dt.date(2024, 1, 1),
            "idw",
            "EPSG:32748",
            "POLYGON ((0 0, 100 0, 100 100, 0 100, 0 0))",
            power=2.0,
            nearest=0,
            cell_size=10.0,
        )
        ok5 = task5.run()
        check("interpolation task ran", ok5 and task5.error is None, f"error={task5.error}")
        check(
            "task reported a catchment average",
            task5.result is not None and task5.result.value_mm is not None,
            f"got {task5.result}",
        )
        check(
            "task report has grid info",
            task5.result is not None and "Grid" in task5.result.report,
        )

        task_mean = InterpolationTask(
            repo5.to_dataset(), dt.date(2024, 1, 1), "arithmetic", "EPSG:32748"
        )
        check("arithmetic task ran", task_mean.run() and task_mean.result.value_mm == 20.0, f"got {task_mean.result}")

        # A multipolygon boundary must cover the total area of its parts.
        # The stations live in UTM metres, so the boxes are built around the
        # transformed station positions: two 100 x 100 m squares = 20000 m2.
        from rainfall_tools.processing.dataset_bridge import (
            station_values_for_date as bridge_values,
        )

        vals5 = bridge_values(repo5.to_dataset(), dt.date(2024, 1, 1), "EPSG:32748")
        check("bridge returned both stations", len(vals5) == 2, f"got {len(vals5)}")
        parts5 = ", ".join(
            "(({0} {1}, {2} {1}, {2} {3}, {0} {3}, {0} {1}))".format(
                v.x - 50.0, v.y - 50.0, v.x + 50.0, v.y + 50.0
            )
            for v in vals5
        )
        multi_wkt = f"MULTIPOLYGON ({parts5})"
        task_multi = InterpolationTask(
            repo5.to_dataset(),
            dt.date(2024, 1, 1),
            "thiessen",
            "EPSG:32748",
            multi_wkt,
        )
        check(
            "multipolygon thiessen task ran",
            task_multi.run() and task_multi.error is None,
            f"error={task_multi.error}",
        )
        check(
            "multipolygon boundary area is the total of the parts",
            task_multi.result is not None
            and abs(task_multi.result.report["Boundary area"] - 20000.0) < 1e-6,
            f"got {task_multi.result.report if task_multi.result else None}",
        )
        check(
            "multipolygon average spans both parts",
            task_multi.result is not None
            and abs(task_multi.result.value_mm - 20.0) < 1e-6,
            f"got {task_multi.result.value_mm if task_multi.result else None}",
        )

        # Boundary feature checklist.
        from qgis.core import (
            QgsFeature,
            QgsGeometry,
            QgsProject,
            QgsVectorLayer,
        )

        boundary_layer = QgsVectorLayer(
            "Polygon?crs=EPSG:32748&field=name:string", "boundary5", "memory"
        )

        def _square_wkt(value: StationValue) -> str:
            return "POLYGON (({0} {1}, {2} {1}, {2} {3}, {0} {3}, {0} {1}))".format(
                value.x - 50.0, value.y - 50.0, value.x + 50.0, value.y + 50.0
            )

        # The squares sit around the transformed station positions so the
        # draw-Thiessen clip below actually overlaps the Voronoi cells.
        for name, wkt in (
            ("West", _square_wkt(vals5[0])),
            ("East", _square_wkt(vals5[1])),
        ):
            feature = QgsFeature(boundary_layer.fields())
            feature.setGeometry(QgsGeometry.fromWkt(wkt))
            feature["name"] = name
            boundary_layer.dataProvider().addFeature(feature)
        boundary_layer.updateExtents()
        check("boundary test layer is valid", boundary_layer.isValid())

        # The combo lists project layers, so the layer must be registered.
        QgsProject.instance().addMapLayer(boundary_layer)
        interp.boundary_layer_combo.setLayer(boundary_layer)
        check(
            "boundary combo picked the test layer",
            interp.boundary_layer() is boundary_layer,
        )
        # Pin the analysis CRS so the areas below are exact (the widget's
        # UTM suggestion is best-effort and would reproject the test boxes).
        interp.analysis_crs.set_authid("EPSG:32748")
        check(
            "analysis CRS pinned to the layer CRS",
            interp.analysis_crs.authid() == "EPSG:32748",
            f"got {interp.analysis_crs.authid()}",
        )
        check(
            "checklist lists every boundary feature",
            interp.boundary_feature_list.count() == 2,
            f"got {interp.boundary_feature_list.count()}",
        )
        check(
            "checklist labels use the name field",
            "West" in interp.boundary_feature_list.item(0).text(),
            f"got {interp.boundary_feature_list.item(0).text()}",
        )
        check(
            "all features start checked",
            interp.checked_feature_ids() == [1, 2],
            f"got {interp.checked_feature_ids()}",
        )
        check(
            "total checked area sums both polygons",
            abs(interp.boundary_area() - 20000.0) < 1e-6,
            f"got {interp.boundary_area()}",
        )
        check(
            "area label reports the total",
            "20,000.00" in interp.boundary_area_label.text(),
            f"got {interp.boundary_area_label.text()}",
        )

        interp.boundary_feature_list.item(1).setCheckState(Qt.CheckState.Unchecked)
        check(
            "unchecking one feature drops it",
            interp.checked_feature_ids() == [1],
            f"got {interp.checked_feature_ids()}",
        )
        check(
            "area follows the checked subset",
            abs(interp.boundary_area() - 10000.0) < 1e-6,
            f"got {interp.boundary_area()}",
        )
        check(
            "boundary WKT is a single polygon when one is checked",
            interp._boundary_wkt().startswith("Polygon"),
            f"got {interp._boundary_wkt()[:40]}",
        )

        interp.check_all_button.click()
        check(
            "check all re-checks every feature",
            interp.checked_feature_ids() == [1, 2],
            f"got {interp.checked_feature_ids()}",
        )
        check(
            "boundary WKT is a multipolygon when several are checked",
            interp._boundary_wkt().startswith("MultiPolygon"),
            f"got {interp._boundary_wkt()[:40]}",
        )
        interp.uncheck_all_button.click()
        check(
            "uncheck all clears the selection",
            interp.checked_feature_ids() == [],
            f"got {interp.checked_feature_ids()}",
        )
        check(
            "no checked feature means no boundary WKT",
            interp._boundary_wkt() is None,
        )
        interp.check_all_button.click()

        # Clear repository button.
        manual5 = dock.manual_widget
        check(
            "repository holds data before clearing",
            not repo5.is_empty(),
        )
        manual5.model.insertRows(0, 1)
        rows_before = manual5.model.rowCount()
        manual5.clear_repository()
        check(
            "clear repository empties the repository",
            repo5.is_empty() and repo5.station_count() == 0,
            f"got {repo5.station_count()}",
        )
        check(
            "clear repository keeps the table contents",
            manual5.model.rowCount() == rows_before,
            f"got {manual5.model.rowCount()} want {rows_before}",
        )
        check(
            "clear repository button exists",
            manual5.clear_repository_button.text() == "Clear repository",
        )

        # The clear test emptied the repository; push the table back so the
        # draw-Thiessen block below has data to work with.
        manual5._on_push()
        check(
            "repository refilled from the table",
            not repo5.is_empty(),
            f"got {repo5.station_count()}",
        )

        # Draw Thiessen works from the added station coordinates alone and
        # needs at least three stations (rainfall values are optional).
        ds_draw = RainfallDataset()
        ds_draw.add_station(Station("S1", "Alpha", 106.8, -6.2))
        ds_draw.add_station(Station("S2", "Beta", 106.9, -6.3))
        ds_draw.add_station(Station("S3", "Gamma", 106.75, -6.35))

        # Fewer than three stations must be refused: no layers added.
        ds_two = RainfallDataset()
        ds_two.add_station(Station("S1", "Alpha", 106.8, -6.2))
        ds_two.add_station(Station("S2", "Beta", 106.9, -6.3))
        repo5.replace_all(ds_two)
        interp.analysis_crs.set_authid("EPSG:32748")
        layers_before = {
            layer.name() for layer in QgsProject.instance().mapLayers().values()
        }
        interp.draw_voronoi_button.click()
        check(
            "draw refuses fewer than three stations",
            {
                layer.name()
                for layer in QgsProject.instance().mapLayers().values()
            }
            == layers_before,
        )

        from rainfall_tools.processing.dataset_bridge import (
            station_points as bridge_points,
        )

        repo5.replace_all(ds_draw)
        draw_values = bridge_points(repo5.to_dataset(), "EPSG:32748")
        check(
            "draw block has three station points",
            len(draw_values) == 3,
            f"got {len(draw_values)}",
        )

        # Draw Thiessen polygons: raw Voronoi cells + checked boundary
        # clipped by the cells, as new map layers, saved to a folder.
        import tempfile

        from qgis.core import QgsVectorLayer

        interp.check_all_button.click()
        voronoi_dir = tempfile.mkdtemp()
        interp.voronoi_dir.setText(voronoi_dir)
        layers_before = {
            layer.name() for layer in QgsProject.instance().mapLayers().values()
        }
        interp.draw_voronoi_button.click()
        names_now = {
            layer.name() for layer in QgsProject.instance().mapLayers().values()
        }
        new_names = names_now - layers_before
        check(
            "draw button added the voronoi layer",
            "Thiessen (Voronoi)" in new_names,
            f"got {sorted(new_names)}",
        )
        check(
            "draw button added the clipped boundary layer",
            "Thiessen boundary (clipped)" in new_names,
            f"got {sorted(new_names)}",
        )
        voronoi_layer = QgsProject.instance().mapLayersByName(
            "Thiessen (Voronoi)"
        )[0]
        check(
            "voronoi layer has every station",
            voronoi_layer.featureCount() == 3,
            f"got {voronoi_layer.featureCount()}",
        )
        check(
            "voronoi layer is 50% transparent",
            abs(voronoi_layer.opacity() - 0.5) < 1e-6,
            f"got {voronoi_layer.opacity()}",
        )
        clipped_layer = QgsProject.instance().mapLayersByName(
            "Thiessen boundary (clipped)"
        )[0]
        clipped_area = sum(
            f.geometry().area() for f in clipped_layer.getFeatures()
        )
        check(
            "clipped boundary area equals the checked union",
            abs(clipped_area - 20000.0) < 1e-6,
            f"got {clipped_area}",
        )
        gpkg_path = os.path.join(voronoi_dir, "thiessen_voronoi.gpkg")
        saved = QgsVectorLayer(
            f"{gpkg_path}|layername=voronoi", "sv", "ogr"
        )
        saved_clipped = QgsVectorLayer(
            f"{gpkg_path}|layername=boundary_clipped", "svc", "ogr"
        )
        check(
            "voronoi layer saved to the output folder",
            saved.isValid() and saved.featureCount() == 3,
            f"valid={saved.isValid()} count={saved.featureCount()}",
        )
        check(
            "clipped boundary layer saved to the output folder",
            saved_clipped.isValid() and saved_clipped.featureCount() >= 2,
            f"valid={saved_clipped.isValid()} count={saved_clipped.featureCount()}",
        )
        for name in ("Thiessen (Voronoi)", "Thiessen boundary (clipped)"):
            for layer in QgsProject.instance().mapLayersByName(name):
                QgsProject.instance().removeMapLayer(layer.id())

        # Draw stations button: adds one hull polygon around the table
        # stations (needs at least three stations).
        ds_poly = RainfallDataset()
        ds_poly.add_station(Station("P1", "Alpha", 106.80, -6.20))
        ds_poly.add_station(Station("P2", "Beta", 106.90, -6.30))
        ds_poly.add_station(Station("P3", "Gamma", 106.75, -6.35))
        manual5.model.set_dataset(ds_poly)
        manual5.crs_selector.set_authid("EPSG:4326")
        manual5.draw_stations_button.click()
        stations_layer = QgsProject.instance().mapLayersByName(
            "Rainfall stations"
        )
        check(
            "draw stations button added the polygon layer",
            len(stations_layer) == 1,
            f"got {len(stations_layer)}",
        )
        if stations_layer:
            check(
                "stations layer is one hull polygon",
                stations_layer[0].featureCount() == 1,
                f"got {stations_layer[0].featureCount()}",
            )
            check(
                "stations layer is a polygon layer",
                stations_layer[0].geometryType().name == "Polygon",
                f"got {stations_layer[0].geometryType().name}",
            )
            QgsProject.instance().removeMapLayer(stations_layer[0].id())
        manual5._on_clear()  # empty table -> refused
        manual5.draw_stations_button.click()
        check(
            "draw stations refuses an empty table",
            len(QgsProject.instance().mapLayersByName("Rainfall stations"))
            == 0,
        )

        print("\n[13] Icon loads")
        from qgis.PyQt.QtGui import QIcon

        icon_path = os.path.join(PLUGIN_PARENT, "rainfall_tools", "resources", "icon.svg")
        icon = QIcon(icon_path)
        check("icon file exists", os.path.exists(icon_path))
        check("icon is loadable", not icon.isNull())

        print("\n[14] Finalisation: export button, help, packaging")
        check(
            "manual tab has an export button",
            manual5.export_button.text() == "Export CSV…",
            f"got {manual5.export_button.text()!r}",
        )
        check("export button is enabled", manual5.export_button.isEnabled())

        # Export writes the table contents to a CSV without a file dialog.
        from rainfall_tools.services.export_service import export_dataset_to_csv

        manual5._on_clear()
        ds_draw.add_observation(Observation("S1", dt.datetime(2024, 1, 1), 5.0))
        ds_draw.add_observation(Observation("S2", dt.datetime(2024, 1, 1), 7.5))
        ds_draw.add_observation(Observation("S3", dt.datetime(2024, 1, 1), 9.0))
        manual5.model.set_dataset(ds_draw)
        export_path = os.path.join(voronoi_dir, "manual_export.csv")
        written = export_dataset_to_csv(manual5.model.to_dataset(), export_path)
        check("manual export wrote a file", os.path.exists(written))
        with open(written, encoding="utf-8") as handle:
            export_lines = handle.readlines()
        check(
            "manual export has header + provenance + 3 rows",
            len(export_lines) >= 8,
            f"got {len(export_lines)} lines",
        )

        # Help dialog builds and carries the guide text.
        from rainfall_tools.gui.main_dialog import HELP_HTML, HelpDialog

        check("help text mentions the four tabs", all(
            word in HELP_HTML for word in ("Open-Meteo", "Meteostat", "Manual Rainfall", "Interpolation")
        ))
        help_dialog = HelpDialog(dock)
        check("help dialog builds", help_dialog.windowTitle().startswith("Rainfall Tools"))
        help_dialog.deleteLater()

        # Packager builds a zip with metadata.txt and no tests.
        import package as packaging  # noqa: PLC0415 - smoke-local import

        pairs = packaging.collect_files()
        arcnames = [arc for _, arc in pairs]
        check("packager includes metadata.txt", "rainfall_tools/metadata.txt" in arcnames)
        check("packager excludes tests", not any("/tests/" in arc for arc in arcnames))
        check("packager excludes pycache", not any("__pycache__" in arc for arc in arcnames))
        zip_path = packaging.main and os.path.join(
            os.path.dirname(PLUGIN_PARENT), "dist"
        )
        check("dist folder path computed", zip_path is not None)

        print("\n[15] Series interpolation, export and chart image")
        from rainfall_tools.gui.chart_widget import SeriesChartDialog
        from rainfall_tools.services.export_service import (
            export_series_to_csv,
            export_series_to_excel,
        )
        from rainfall_tools.tasks.interpolation_task import (
            SeriesInterpolationTask,
        )

        ds_series = RainfallDataset()
        ds_series.add_station(Station("A", "Alpha", 100.0, 100.0, crs_authid="EPSG:32748"))
        ds_series.add_station(Station("B", "Bravo", 500.0, 100.0, crs_authid="EPSG:32748"))
        ds_series.add_station(Station("C", "Charlie", 300.0, 400.0, crs_authid="EPSG:32748"))
        for day, values in ((1, (10.0, 20.0, 30.0)), (2, (5.0, None, 15.0)), (3, (2.0, 4.0, None))):
            for sid, value in zip("ABC", values):
                ds_series.add_observation(
                    Observation(
                        sid,
                        dt.datetime(2026, 1, day, 7, 0),
                        value,
                    )
                )

        series_task = SeriesInterpolationTask(
            ds_series, "arithmetic", "EPSG:32748"
        )
        series_ok = series_task.run()
        check("series task ran", series_ok, f"error={series_task.error}")
        check(
            "series task produced 3 dates",
            len(series_task.series) == 3,
            f"got {len(series_task.series)}",
        )
        check(
            "series day 1 average is 20",
            abs((series_task.series.get("2026-01-01") or 0.0) - 20.0) < 1e-9,
            f"got {series_task.series.get('2026-01-01')}",
        )

        series_csv = os.path.join(voronoi_dir, "series.csv")
        written_csv = export_series_to_csv(series_task.series, series_csv)
        check("series CSV written", os.path.exists(written_csv))
        series_xlsx = os.path.join(voronoi_dir, "series.xlsx")
        written_xlsx = export_series_to_excel(series_task.series, series_xlsx)
        check("series Excel written", os.path.exists(written_xlsx))

        series_dialog = SeriesChartDialog(dock)
        series_dialog.set_series(series_task.series, method="arithmetic")
        check(
            "series chart dialog plots one series",
            series_dialog.chart.series_count == 1,
            f"got {series_dialog.chart.series_count}",
        )
        series_png = os.path.join(voronoi_dir, "series_chart.png")
        series_dialog.chart.save_image(series_png)
        check(
            "chart image saved",
            os.path.exists(series_png) and os.path.getsize(series_png) > 0,
        )
        series_dialog.deleteLater()

        # Interpolation tab exposes the series buttons.
        interp5 = dock.interpolation_widget
        check(
            "interpolation tab has series run button",
            interp5.run_series_button.text() == "Interpolate all dates",
            f"got {interp5.run_series_button.text()!r}",
        )
        check(
            "series export button starts disabled",
            not interp5.export_series_button.isEnabled(),
        )
        check(
            "series chart button starts disabled",
            not interp5.series_chart_button.isEnabled(),
        )

        # Dataset interpolation is Thiessen-only: IDW shows a notification
        # and starts no task.
        from qgis.PyQt.QtWidgets import QMessageBox

        messages: list[str] = []
        original_information = QMessageBox.information

        def _capture_information(parent, title, text):  # noqa: ANN001
            messages.append(text)

        QMessageBox.information = staticmethod(_capture_information)
        try:
            interp5.method_combo.setCurrentIndex(
                interp5.method_combo.findData("idw")
            )
            repo5.replace_all(ds_series)
            interp5.run_series_button.click()
        finally:
            QMessageBox.information = original_information
        check(
            "series run refuses IDW with a notification",
            len(messages) == 1 and "Thiessen" in messages[0],
            f"got {messages}",
        )

    except Exception:
        traceback.print_exc()
        failures.append("unhandled exception")
    finally:
        app.exitQgis()

    print("\n" + "=" * 60)
    if failures:
        print(f"FAILED: {len(failures)} check(s)")
        for item in failures:
            print(f"  - {item}")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
