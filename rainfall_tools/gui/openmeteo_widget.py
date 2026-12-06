"""Open-Meteo historical rainfall downloader tab.

Phase 2 scope: the form is fully wired. Downloading runs on a background
:class:`~rainfall_tools.tasks.download_task.DownloadTask` so the QGIS interface
stays responsive, progress is reported, and the request can be cancelled. Results
are stored in the shared repository together with their provenance metadata and
can be exported to CSV.
"""

from __future__ import annotations

import datetime as _dt
from typing import Optional

from qgis.core import QgsApplication, QgsPointXY
from qgis.gui import QgsMapCanvas, QgsMapToolEmitPoint
from qgis.PyQt.QtCore import QDate, Qt, pyqtSignal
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

from ..core.rainfall_repository import RainfallRepository
from ..services.export_service import ExportError, default_export_name, export_dataset_to_csv
from ..tasks.download_task import DownloadTask
from .chart_widget import ChartDialog
from .widgets import CoordinateInput, TimezoneSelector


class OpenMeteoWidget(QWidget):
    """Input form for downloading historical rainfall from Open-Meteo."""

    #: Emitted when the user picks a point on the map canvas.
    location_picked = pyqtSignal(float, float)

    def __init__(
        self,
        repository: RainfallRepository,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._repository = repository
        self._canvas: Optional[QgsMapCanvas] = None
        self._map_tool: Optional[QgsMapToolEmitPoint] = None
        self._previous_tool = None
        self._task: Optional[DownloadTask] = None

        self._build_ui()

    # -- construction -----------------------------------------------------

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        self.notice = QLabel(
            "<b>Phase 2:</b> historical rainfall is downloaded from the Open-Meteo "
            "archive API in the background. Pick a location, choose a period and "
            "press Download. The <b>Monthly</b> interval reports the maximum daily "
            "rainfall of each month."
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
        group = QGroupBox("Location")
        form = QFormLayout(group)

        self.coordinate_input = CoordinateInput()
        form.addRow("Coordinates:", self.coordinate_input)

        self.pick_button = QPushButton("Pick on map canvas")
        self.pick_button.setToolTip(
            "Click the button, then click a location on the QGIS map canvas."
        )
        self.pick_button.clicked.connect(self._start_map_pick)
        form.addRow("", self.pick_button)

        self.location_status = QLabel("No location selected")
        self.location_status.setStyleSheet("color: #666;")
        form.addRow("", self.location_status)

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

        self.model_combo = QComboBox()
        self.model_combo.addItem("ERA5 (0.25°, from 1940)", "era5")
        self.model_combo.addItem("ERA5-Land (0.1°, from 1950)", "era5_land")
        form.addRow("Historical model:", self.model_combo)

        self.interval_combo = QComboBox()
        self.interval_combo.addItem("Daily total", "daily")
        self.interval_combo.addItem("Hourly", "hourly")
        self.interval_combo.addItem("Monthly (max daily)", "monthly")
        self.interval_combo.setToolTip(
            "Monthly returns the maximum daily rainfall of each calendar month.\n"
            "Open-Meteo has no monthly endpoint, so daily data is aggregated "
            "by the plugin."
        )
        form.addRow("Precipitation interval:", self.interval_combo)

        self.timezone_combo = TimezoneSelector()
        form.addRow("Timezone:", self.timezone_combo)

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
            "Download the selected period from the Open-Meteo archive API."
        )
        self.download_button.clicked.connect(self._start_download)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self._cancel_download)
        self.export_button = QPushButton("Export CSV…")
        self.export_button.setEnabled(False)
        self.export_button.setToolTip("Export the downloaded data to a CSV file.")
        self.export_button.clicked.connect(self._export_csv)
        self.chart_button = QPushButton("Chart…")
        self.chart_button.setEnabled(False)
        self.chart_button.setToolTip(
            "Plot the downloaded rainfall over time, one line per station."
        )
        self.chart_button.clicked.connect(self._show_chart)
        buttons.addWidget(self.download_button)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.export_button)
        buttons.addWidget(self.chart_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        self.status_label = QLabel("Idle")
        self.status_label.setStyleSheet("color: #666;")
        layout.addWidget(self.status_label)

        return group

    # -- map interaction --------------------------------------------------

    def set_canvas(self, canvas: Optional[QgsMapCanvas]) -> None:
        """Attach the QGIS map canvas used for point picking."""
        self._canvas = canvas

    def _start_map_pick(self) -> None:
        if self._canvas is None:
            self.location_status.setText("No map canvas available")
            return
        if self._map_tool is None:
            self._map_tool = QgsMapToolEmitPoint(self._canvas)
            self._map_tool.canvasClicked.connect(self._on_canvas_clicked)

        self._previous_tool = self._canvas.mapTool()
        self._canvas.setMapTool(self._map_tool)
        self.pick_button.setText("Click on the map…")
        self.location_status.setText("Waiting for a map click")

    def _on_canvas_clicked(self, point: QgsPointXY, button) -> None:
        # Transform from the canvas CRS to WGS84 for the API request.
        from qgis.core import (
            QgsCoordinateReferenceSystem,
            QgsCoordinateTransform,
            QgsProject,
        )

        canvas_crs = self._canvas.mapSettings().destinationCrs()
        wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
        if canvas_crs != wgs84:
            transform = QgsCoordinateTransform(
                canvas_crs, wgs84, QgsProject.instance()
            )
            point = transform.transform(point)

        self.coordinate_input.set_coordinates(point.x(), point.y())
        self.location_status.setText(
            f"Selected: {point.y():.6f}, {point.x():.6f} (lat, lon)"
        )
        self._restore_tool()
        self.location_picked.emit(point.x(), point.y())

    def _restore_tool(self) -> None:
        if self._canvas is not None and self._previous_tool is not None:
            self._canvas.setMapTool(self._previous_tool)
        self._previous_tool = None
        self.pick_button.setText("Pick on map canvas")

    # -- state ------------------------------------------------------------

    def selected_location(self) -> Optional[tuple[float, float]]:
        """Return the selected ``(x, y)`` in WGS84, or ``None``."""
        return self.coordinate_input.coordinates()

    def selected_date_range(self) -> tuple[_dt.date, _dt.date]:
        """Return the selected start and end dates."""
        start = self.start_date.date().toPyDate()
        end = self.end_date.date().toPyDate()
        return start, end

    def selected_model(self) -> str:
        """Return the selected Open-Meteo model key."""
        return self.model_combo.currentData()

    def selected_interval(self) -> str:
        """Return ``"daily"``, ``"hourly"`` or ``"monthly"``."""
        return self.interval_combo.currentData()

    def selected_timezone(self) -> str:
        """Return the selected timezone name."""
        return self.timezone_combo.current_timezone()

    # -- download ---------------------------------------------------------

    def _start_download(self) -> None:
        """Validate the form and start a background download."""
        if self._task is not None:
            return

        location = self.selected_location()
        if location is None:
            self._warn("Select a location first, either by typing coordinates or "
                       "by picking a point on the map canvas.")
            return

        start, end = self.selected_date_range()
        if end < start:
            self._warn("The end date must not be earlier than the start date.")
            return

        longitude, latitude = location
        self._task = DownloadTask(
            latitude=latitude,
            longitude=longitude,
            start_date=start,
            end_date=end,
            model=self.selected_model(),
            interval=self.selected_interval(),
            timezone=self.selected_timezone(),
        )
        self._task.progressChanged.connect(self._on_progress)
        self._task.taskCompleted.connect(self._on_task_completed)
        self._task.taskTerminated.connect(self._on_task_terminated)

        self._set_running(True)
        self.progress_bar.setValue(0)
        self.status_label.setText("Contacting Open-Meteo…")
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
        """Store the downloaded series in the repository."""
        task = self._task
        self._task = None
        self._set_running(False)

        if task is None or task.series is None:
            self._fail(task.error if task else "Download failed")
            return

        try:
            self._repository.add_station(task.build_station(), replace=True)
            for observation in task.build_observations():
                self._repository.add_observation(observation, replace=True)
            self._repository.update_metadata(task.metadata())
        except Exception as exc:  # noqa: BLE001 - report instead of crashing QGIS
            self._fail(f"Could not store the downloaded data: {exc}")
            return

        series = task.series
        self.progress_bar.setValue(100)
        self.export_button.setEnabled(True)
        self.chart_button.setEnabled(True)
        self.status_label.setText(
            f"Downloaded {len(series)} {series.interval.value} records for "
            f"{task.station_id} ({series.missing_count} missing)."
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
        """Toggle the controls between idle and running states.

        Focus is moved before the widgets change state: disabling the widget
        that currently holds focus makes Qt move focus to the next widget in
        the tab order, and a :class:`QScrollArea` scrolls to keep the newly
        focused widget visible. Setting focus on the topmost input first keeps
        the form scrolled to the top while a download runs.
        """
        if running:
            self.coordinate_input.setFocus()
        self.download_button.setEnabled(not running)
        self.cancel_button.setEnabled(running)
        self.export_button.setEnabled(not running and not self._repository.is_empty())
        self.chart_button.setEnabled(not running and not self._repository.is_empty())
        for widget in (
            self.coordinate_input,
            self.pick_button,
            self.start_date,
            self.end_date,
            self.model_combo,
            self.interval_combo,
            self.timezone_combo,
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

    # -- export -----------------------------------------------------------

    def _show_chart(self) -> None:
        """Open the rainfall chart for the repository contents."""
        if self._repository.is_empty():
            self._warn("There is nothing to plot yet.")
            return
        dialog = ChartDialog(
            self._repository.to_dataset(),
            title="Open-Meteo rainfall",
            parent=self,
        )
        dialog.exec()

    def _export_csv(self) -> None:
        """Export the repository contents to a CSV file."""
        if self._repository.is_empty():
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
            written = export_dataset_to_csv(self._repository.to_dataset(), path)
        except ExportError as exc:
            self._warn(str(exc))
            return

        self.status_label.setText(f"Exported to {written}")
