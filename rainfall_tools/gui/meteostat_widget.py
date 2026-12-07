"""Meteostat historical rainfall downloader tab.

The user picks a country, a city and a Meteostat station in the city's
region, chooses a date range, and downloads rainfall on a background task.
The downloaded series can be saved into the shared repository (where it
becomes visible in the Manual Rainfall tab) or exported to CSV/Excel without
touching the repository.

The GeoNames city catalog takes a few seconds to load, so it is read on a
background thread and the country combo is populated when it arrives. The
Meteostat station database (~66 MB) is downloaded once and cached on disk by
the service; station lookups run on a :class:`QgsTask` so the GUI stays
responsive.
"""

from __future__ import annotations

import datetime as _dt
import threading
from typing import Optional

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QDate, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QDateEdit,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..core.rainfall_model import RainfallDataset
from ..core.rainfall_repository import RainfallRepository
from ..services.export_service import (
    ExportError,
    default_export_name,
    export_dataset_to_csv,
    export_dataset_to_excel,
)
from ..services.geonames import CityCatalog, load_city_catalog
from ..tasks.meteostat_task import CityStationsTask, MeteostatTask
from .chart_widget import ChartDialog

class MeteostatWidget(QWidget):
    """Input form for downloading historical rainfall from Meteostat."""

    #: Emitted with the city catalog once it has finished loading.
    catalog_loaded = pyqtSignal(object)

    def __init__(
        self,
        repository: RainfallRepository,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._repository = repository
        self._catalog: Optional[CityCatalog] = None
        self._catalog_loading = False
        self._lookup_task: Optional[CityStationsTask] = None
        self._task: Optional[MeteostatTask] = None
        self._last_task: Optional[MeteostatTask] = None

        self._build_ui()
        self.catalog_loaded.connect(self._on_catalog_loaded)
        self._load_catalog()

    # -- construction -----------------------------------------------------

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        self.notice = QLabel(
            "<b>Meteostat:</b> historical rainfall from weather stations. Pick a "
            "country, a city and a station, choose a period and press Download. "
            "Save stores the data in the shared repository; export writes CSV or "
            "Excel files."
        )
        self.notice.setWordWrap(True)
        self.notice.setStyleSheet(
            "QLabel { background: #e7f3ff; border: 1px solid #8ab6e0; "
            "padding: 8px; border-radius: 4px; }"
        )
        layout.addWidget(self.notice)

        layout.addWidget(self._build_location_group())
        layout.addWidget(self._build_request_group())
        layout.addWidget(self._build_progress_group())
        layout.addStretch(1)

    def _build_location_group(self) -> QGroupBox:
        group = QGroupBox("Station")
        form = QFormLayout(group)

        self.country_combo = QComboBox()
        self.country_combo.setToolTip("Country of the weather station.")
        self.country_combo.currentIndexChanged.connect(self._on_country_changed)
        form.addRow("Country:", self.country_combo)

        self.city_combo = QComboBox()
        self.city_combo.setEnabled(False)
        self.city_combo.setToolTip("City whose region's weather stations are listed.")
        self.city_combo.currentIndexChanged.connect(self._on_city_changed)
        form.addRow("City:", self.city_combo)

        self.station_combo = QComboBox()
        self.station_combo.setEnabled(False)
        self.station_combo.setToolTip("Meteostat weather station.")
        form.addRow("Station:", self.station_combo)

        return group

    def _build_request_group(self) -> QGroupBox:
        group = QGroupBox("Request")
        form = QFormLayout(group)

        today = QDate.currentDate()

        self.start_date = QDateEdit()
        self.start_date.setCalendarPopup(True)
        self.start_date.setDisplayFormat("yyyy-MM-dd")
        self.start_date.setDate(today.addYears(-1))
        form.addRow("Start date:", self.start_date)

        self.end_date = QDateEdit()
        self.end_date.setCalendarPopup(True)
        self.end_date.setDisplayFormat("yyyy-MM-dd")
        self.end_date.setDate(today.addDays(-6))
        form.addRow("End date:", self.end_date)

        self.interval_combo = QComboBox()
        self.interval_combo.addItem("Daily total", "daily")
        self.interval_combo.addItem("Hourly", "hourly")
        form.addRow("Precipitation interval:", self.interval_combo)

        return group

    def _build_progress_group(self) -> QGroupBox:
        group = QGroupBox("Download")
        layout = QVBoxLayout(group)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)

        buttons = QHBoxLayout()
        self.download_button = QPushButton("Download")
        self.download_button.setToolTip(
            "Download the selected period from the Meteostat bulk data files."
        )
        self.download_button.clicked.connect(self._start_download)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self._cancel_download)
        self.save_button = QPushButton("Save to Repository")
        self.save_button.setEnabled(False)
        self.save_button.setToolTip(
            "Store the downloaded station and observations in the shared "
            "repository, replacing any previous data for this station."
        )
        self.save_button.clicked.connect(self._save_to_repository)
        self.export_csv_button = QPushButton("Export CSV…")
        self.export_csv_button.setEnabled(False)
        self.export_csv_button.setToolTip("Export the downloaded data to a CSV file.")
        self.export_csv_button.clicked.connect(self._export_csv)
        self.export_excel_button = QPushButton("Export Excel…")
        self.export_excel_button.setEnabled(False)
        self.export_excel_button.setToolTip("Export the downloaded data to an Excel workbook.")
        self.export_excel_button.clicked.connect(self._export_excel)
        self.chart_button = QPushButton("Chart…")
        self.chart_button.setEnabled(False)
        self.chart_button.setToolTip(
            "Plot the downloaded rainfall over time, one line per station."
        )
        self.chart_button.clicked.connect(self._show_chart)
        buttons.addWidget(self.download_button)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.export_csv_button)
        buttons.addWidget(self.export_excel_button)
        buttons.addWidget(self.chart_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        self.status_label = QLabel("Idle")
        self.status_label.setStyleSheet("color: #666;")
        layout.addWidget(self.status_label)

        return group

    # -- catalog ----------------------------------------------------------

    def _load_catalog(self) -> None:
        """Read the GeoNames catalog on a background thread."""
        if self._catalog is not None or self._catalog_loading:
            return
        self._catalog_loading = True
        self.country_combo.setEnabled(False)
        self.status_label.setText("Loading country list…")

        def work() -> None:
            catalog = load_city_catalog()
            self.catalog_loaded.emit(catalog)

        threading.Thread(target=work, name="geonames-catalog", daemon=True).start()

    def _on_catalog_loaded(self, catalog: CityCatalog) -> None:
        """Populate the country combo once the catalog is available."""
        self._catalog = catalog
        self._catalog_loading = False
        self.country_combo.blockSignals(True)
        self.country_combo.clear()
        for code, name in catalog.countries:
            self.country_combo.addItem(name, code)
        self.country_combo.blockSignals(False)
        self.country_combo.setEnabled(True)
        if self.status_label.text() == "Loading country list…":
            self.status_label.setText("Idle")

    def _on_country_changed(self) -> None:
        """Populate the city combo for the selected country."""
        self.city_combo.blockSignals(True)
        self.city_combo.clear()
        self.station_combo.blockSignals(True)
        self.station_combo.clear()
        self.station_combo.setEnabled(False)
        self.station_combo.blockSignals(False)
        if self._catalog is None:
            self.city_combo.setEnabled(False)
            return
        cities = self._catalog.cities(self.selected_country() or "")
        for city in cities:
            label = f"{city.name} ({city.region})" if city.region else city.name
            self.city_combo.addItem(label, city)
        self.city_combo.setEnabled(bool(cities))
        self.city_combo.blockSignals(False)
        if cities:
            self._on_city_changed()

    def _on_city_changed(self) -> None:
        """List the Meteostat stations of the selected city's region."""
        city = self.city_combo.currentData()
        if city is None:
            return
        if self._lookup_task is not None:
            self._lookup_task.cancel()
            self._lookup_task = None

        self.station_combo.clear()
        self.station_combo.setEnabled(False)
        self.status_label.setText(
            "Finding stations… (the station database is downloaded once)"
        )
        self._lookup_task = CityStationsTask(
            country_code=city.country_code,
            admin1_code=city.admin1_code,
        )
        self._lookup_task.taskCompleted.connect(self._on_lookup_completed)
        self._lookup_task.taskTerminated.connect(self._on_lookup_failed)
        QgsApplication.taskManager().addTask(self._lookup_task)

    def _on_lookup_completed(self) -> None:
        """Fill the station combo with the stations found in the region."""
        task = self._lookup_task
        self._lookup_task = None
        if task is None or not task.stations:
            self.status_label.setText(
                task.error if task and task.error else "No stations found in this city's region."
            )
            return
        for station in task.stations:
            self.station_combo.addItem(
                f"{station.name} ({station.station_id})",
                station,
            )
        self.station_combo.setEnabled(True)
        self.status_label.setText("Idle")

    def _on_lookup_failed(self) -> None:
        """Report a station lookup that was cancelled or crashed."""
        task = self._lookup_task
        self._lookup_task = None
        self.status_label.setText(
            task.error if task and task.error else "Station lookup cancelled."
        )

    # -- state ------------------------------------------------------------

    def selected_country(self) -> Optional[str]:
        """Return the selected country code, or ``None``."""
        return self.country_combo.currentData()

    def selected_station(self):
        """Return the selected :class:`StationInfo`, or ``None``."""
        return self.station_combo.currentData()

    def selected_date_range(self) -> tuple[_dt.date, _dt.date]:
        """Return the selected start and end dates."""
        start = self.start_date.date().toPyDate()
        end = self.end_date.date().toPyDate()
        return start, end

    def selected_interval(self) -> str:
        """Return ``"daily"`` or ``"hourly"``."""
        return self.interval_combo.currentData()

    # -- download ---------------------------------------------------------

    def _start_download(self) -> None:
        """Validate the form and start a background download."""
        if self._task is not None:
            return

        station = self.selected_station()
        if station is None:
            self._warn("Select a station first.")
            return

        start, end = self.selected_date_range()
        if end < start:
            self._warn("The end date must not be earlier than the start date.")
            return

        self._task = MeteostatTask(
            station_id=station.station_id,
            start_date=start,
            end_date=end,
            interval=self.selected_interval(),
            latitude=station.latitude,
            longitude=station.longitude,
            station_name=station.name,
        )
        self._task.progressChanged.connect(self._on_progress)
        self._task.taskCompleted.connect(self._on_task_completed)
        self._task.taskTerminated.connect(self._on_task_terminated)

        self._set_running(True)
        self.progress_bar.setValue(0)
        self.status_label.setText("Contacting Meteostat…")
        QgsApplication.taskManager().addTask(self._task)

    def _cancel_download(self) -> None:
        """Request cancellation of the running download."""
        if self._task is None:
            return
        self._task.cancel()
        self.status_label.setText("Cancelling…")
        self.cancel_button.setEnabled(False)

    def _on_progress(self, progress: float) -> None:
        self.progress_bar.setValue(int(progress))

    def _on_task_completed(self) -> None:
        """Keep the downloaded series for saving, charting and export."""
        task = self._task
        self._task = None
        self._set_running(False)

        if task is None or task.series is None:
            self._fail(task.error if task else "Download failed")
            return

        self._last_task = task
        series = task.series
        self.progress_bar.setValue(100)
        self.save_button.setEnabled(True)
        self.export_csv_button.setEnabled(True)
        self.export_excel_button.setEnabled(True)
        self.chart_button.setEnabled(True)
        self.status_label.setText(
            f"Downloaded {len(series)} {series.interval.value} records for "
            f"{task.station_id} ({series.missing_count} missing). "
            "Save to store them in the repository."
        )

    def _on_task_terminated(self) -> None:
        """Handle a task that was cancelled or crashed."""
        task = self._task
        self._task = None
        self._set_running(False)
        self.progress_bar.setValue(0)
        reason = (task.error if task and task.error else "Download cancelled")
        self.status_label.setText(reason)

    def _set_running(self, running: bool) -> None:
        """Toggle the controls between idle and running states."""
        if running:
            self.start_date.setFocus()
        self.download_button.setEnabled(not running)
        self.cancel_button.setEnabled(running)
        for widget in (
            self.country_combo,
            self.city_combo,
            self.station_combo,
            self.start_date,
            self.end_date,
            self.interval_combo,
        ):
            widget.setEnabled(not running)
        if not running:
            self.download_button.setFocus()

    def _fail(self, message: str) -> None:
        """Report a failed download without blocking the interface."""
        self.progress_bar.setValue(0)
        self.status_label.setText(message)
        self.notice.setText(f"<b>Download failed:</b> {message}")
        self.notice.setStyleSheet(
            "QLabel { background: #ffe0e0; border: 1px solid #d98080; "
            "padding: 8px; border-radius: 4px; }"
        )

    def _warn(self, message: str) -> None:
        """Show a non-fatal validation warning."""
        QMessageBox.warning(self, "Rainfall Tools", message)

    # -- results ----------------------------------------------------------

    def _downloaded_dataset(self) -> Optional[RainfallDataset]:
        """Build a dataset from the last successful download."""
        task = self._last_task
        if task is None or task.series is None:
            return None
        dataset = RainfallDataset()
        dataset.add_station(task.build_station())
        for observation in task.build_observations():
            dataset.add_observation(observation)
        return dataset

    def _save_to_repository(self) -> None:
        """Store the downloaded station and observations in the repository."""
        task = self._last_task
        if task is None or task.series is None:
            self._warn("There is nothing to save yet.")
            return
        try:
            self._repository.add_station(task.build_station(), replace=True)
            for observation in task.build_observations():
                self._repository.add_observation(observation, replace=True)
            self._repository.update_metadata(task.metadata())
        except Exception as exc:  # noqa: BLE001 - report instead of crashing QGIS
            self._fail(f"Could not store the downloaded data: {exc}")
            return
        self.status_label.setText(
            f"Saved {len(task.series)} records for {task.station_id} to the "
            "repository."
        )

    def _show_chart(self) -> None:
        """Open the rainfall chart for the downloaded series."""
        dataset = self._downloaded_dataset()
        if dataset is None:
            self._warn("There is nothing to plot yet.")
            return
        dialog = ChartDialog(dataset, title="Meteostat rainfall", parent=self)
        dialog.exec()

    def _export_csv(self) -> None:
        """Export the downloaded series to a CSV file."""
        dataset = self._downloaded_dataset()
        if dataset is None:
            self._warn("There is nothing to export yet.")
            return

        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export rainfall data",
            default_export_name(),
            "CSV files (*.csv);;All files (*)",
        )
        if not path:
            return

        try:
            written = export_dataset_to_csv(dataset, path)
        except ExportError as exc:
            self._warn(str(exc))
            return

        self.status_label.setText(f"Exported to {written}")

    def _export_excel(self) -> None:
        """Export the downloaded series to an Excel workbook."""
        dataset = self._downloaded_dataset()
        if dataset is None:
            self._warn("There is nothing to export yet.")
            return

        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export rainfall data",
            default_export_name().replace(".csv", ".xlsx"),
            "Excel files (*.xlsx);;All files (*)",
        )
        if not path:
            return

        try:
            written = export_dataset_to_excel(dataset, path)
        except ExportError as exc:
            self._warn(str(exc))
            return

        self.status_label.setText(f"Exported to {written}")
