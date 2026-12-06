"""Manual rainfall entry tab.

The table model, the view, row/column management, clipboard copy/paste, undo,
validation indicators, CSV/Excel import and CSV export are fully functional.
"""

from __future__ import annotations

import datetime as _dt
from typing import Optional

from qgis.PyQt.QtCore import QDate, Qt
from qgis.PyQt.QtGui import QColor, QKeySequence, QPainter, QShortcut
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDateEdit,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStyle,
    QStyledItemDelegate,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..core.rainfall_repository import RainfallRepository
from ..services.export_service import (
    ExportError,
    default_export_name,
    export_dataset_to_csv,
)
from .chart_widget import ChartDialog
from .import_dialog import MODE_APPEND, ImportDialog
from .station_rainfall_dialog import StationRainfallDialog
from .table_model import COL_DATES, RainfallTableModel
from .widgets import CrsSelector


class DatesButtonDelegate(QStyledItemDelegate):
    """Paints the Dates column as a clickable button per row."""

    def paint(self, painter, option, index) -> None:
        if index.column() == COL_DATES:
            painter.save()
            if option.state & QStyle.StateFlag.State_Selected:
                painter.fillRect(option.rect, option.palette.highlight())
            painter.restore()
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#0d6efd"))
            rect = option.rect.adjusted(4, 3, -4, -3)
            painter.drawRoundedRect(rect, 4, 4)
            painter.setPen(QColor("white"))
            painter.drawText(
                rect, Qt.AlignmentFlag.AlignCenter, "Dates…"
            )
            painter.restore()
            return
        super().paint(painter, option, index)

    def editorEvent(self, event, model, option, index) -> bool:
        if index.column() != COL_DATES:
            return False
        from qgis.PyQt.QtCore import QEvent

        if event.type() not in (
            QEvent.Type.MouseButtonRelease,
            QEvent.Type.MouseButtonDblClick,
        ):
            return False
        widget = self.parent()
        if not hasattr(widget, "_open_station_editor"):
            view = option.widget
            widget = view.parent() if view is not None else None
        if widget is None or not hasattr(widget, "_open_station_editor"):
            return False
        widget._open_station_editor(index.row())
        return True


class ManualRainfallWidget(QWidget):
    """Wide-format table for entering rainfall measurements by hand."""

    def __init__(
        self,
        repository: RainfallRepository,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._repository = repository
        self._model = RainfallTableModel(self)
        self._build_ui()
        self._connect_signals()
        self._refresh_summary()

    # -- construction -----------------------------------------------------

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        notice = QLabel(
            "<b>Manual entry:</b> each station row has a <i>Dates…</i> button "
            "that opens a per-station rainfall editor. Excel copy-paste works. "
            "Red cells are invalid coordinates; amber cells are missing "
            "measurements. <b>Import CSV/Excel</b> loads an existing dataset; "
            "<b>Export CSV</b> writes the table to a file."
        )
        notice.setWordWrap(True)
        notice.setStyleSheet(
            "QLabel { background: #fff4d6; border: 1px solid #e0c068; "
            "padding: 8px; border-radius: 4px; }"
        )
        layout.addWidget(notice)

        layout.addWidget(self._build_toolbar())
        layout.addWidget(self._build_table(), 1)
        layout.addWidget(self._build_summary())

    def _build_toolbar(self) -> QGroupBox:
        group = QGroupBox("Table")
        outer = QVBoxLayout(group)

        row1 = QHBoxLayout()
        self.add_station_button = QPushButton("Add station")
        self.remove_station_button = QPushButton("Remove station")
        self.clear_button = QPushButton("Clear all")
        self.undo_button = QPushButton("Undo")
        self.undo_button.setEnabled(False)
        self.import_button = QPushButton("Import CSV/Excel…")
        self.import_button.setToolTip(
            "Import a wide- or long-format CSV or Excel file, with column "
            "mapping, preview and validation."
        )
        self.chart_button = QPushButton("Chart…")
        self.chart_button.setToolTip(
            "Plot the table contents over time, one line per station."
        )
        self.draw_stations_button = QPushButton("Draw stations")
        self.draw_stations_button.setToolTip(
            "Add a hull polygon to the map that connects the outer stations "
            "station-to-station, enveloping every station in the table. "
            "Needs at least three stations and a projected CRS so the "
            "polygon has real-world size."
        )
        row1.addWidget(self.add_station_button)
        row1.addWidget(self.remove_station_button)
        row1.addWidget(self.clear_button)
        row1.addWidget(self.undo_button)
        row1.addWidget(self.import_button)
        row1.addWidget(self.chart_button)
        row1.addWidget(self.draw_stations_button)
        row1.addStretch(1)

        row1.addWidget(QLabel("CRS:"))
        self.crs_selector = CrsSelector()
        self.crs_selector.setMaximumWidth(220)
        row1.addWidget(self.crs_selector)
        outer.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Add dates from:"))
        self.date_start = QDateEdit()
        self.date_start.setCalendarPopup(True)
        self.date_start.setDisplayFormat("yyyy-MM-dd")
        self.date_start.setDate(QDate.currentDate())
        row2.addWidget(self.date_start)

        row2.addWidget(QLabel("Count:"))
        self.date_count = QSpinBox()
        self.date_count.setRange(1, 3660)
        self.date_count.setValue(7)
        row2.addWidget(self.date_count)

        self.add_dates_button = QPushButton("Add date columns")
        row2.addWidget(self.add_dates_button)

        self.remove_date_button = QPushButton("Remove selected date column")
        row2.addWidget(self.remove_date_button)
        row2.addStretch(1)
        outer.addLayout(row2)

        return group

    def _build_table(self) -> QTableView:
        self.table_view = QTableView()
        self.table_view.setModel(self._model)
        self.table_view.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectItems
        )
        self.table_view.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.table_view.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.AnyKeyPressed
        )
        self.table_view.setAlternatingRowColors(True)
        self.table_view.setSortingEnabled(False)
        self.table_view.verticalHeader().setDefaultSectionSize(24)
        self.table_view.setItemDelegate(DatesButtonDelegate(self.table_view))

        header = self.table_view.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        self.table_view.setColumnWidth(0, 110)
        self.table_view.setColumnWidth(1, 140)
        self.table_view.setColumnWidth(2, 100)
        self.table_view.setColumnWidth(3, 100)
        self.table_view.setColumnWidth(COL_DATES, 90)
        return self.table_view

    def _build_summary(self) -> QWidget:
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)

        self.summary_label = QLabel()
        layout.addWidget(self.summary_label)
        layout.addStretch(1)

        self.push_button = QPushButton("Push to repository")
        self.push_button.setToolTip(
            "Copy the table contents into the shared in-memory repository."
        )
        layout.addWidget(self.push_button)

        self.pull_button = QPushButton("Load from repository")
        self.pull_button.setToolTip(
            "Replace the table contents with the shared repository contents."
        )
        layout.addWidget(self.pull_button)

        self.export_button = QPushButton("Export CSV…")
        self.export_button.setToolTip(
            "Write the table contents to a long-format CSV file with a "
            "provenance header."
        )
        layout.addWidget(self.export_button)

        self.clear_repository_button = QPushButton("Clear repository")
        self.clear_repository_button.setToolTip(
            "Delete every station and measurement held in the shared "
            "repository. The table is left untouched."
        )
        layout.addWidget(self.clear_repository_button)

        return container

    def _connect_signals(self) -> None:
        self.add_station_button.clicked.connect(self._on_add_station)
        self.remove_station_button.clicked.connect(self._on_remove_station)
        self.clear_button.clicked.connect(self._on_clear)
        self.undo_button.clicked.connect(self._on_undo)
        self.import_button.clicked.connect(self._on_import)
        self.chart_button.clicked.connect(self._on_chart)
        self.draw_stations_button.clicked.connect(self._on_draw_stations)
        self.add_dates_button.clicked.connect(self._on_add_dates)
        self.remove_date_button.clicked.connect(self._on_remove_date)
        self.crs_selector.crsChanged.connect(self._on_crs_changed)
        self.push_button.clicked.connect(self._on_push)
        self.pull_button.clicked.connect(self._on_pull)
        self.export_button.clicked.connect(self._on_export)
        self.clear_repository_button.clicked.connect(self._on_clear_repository)
        self._model.modelReset.connect(self._refresh_summary)
        self._model.rowsInserted.connect(self._refresh_summary)
        self._model.rowsRemoved.connect(self._refresh_summary)
        self._model.columnsInserted.connect(self._refresh_summary)
        self._model.columnsRemoved.connect(self._refresh_summary)
        self._model.dataChanged.connect(self._refresh_summary)

        QShortcut(QKeySequence.StandardKey.Copy, self.table_view, self._on_copy)
        QShortcut(QKeySequence.StandardKey.Paste, self.table_view, self._on_paste)
        QShortcut(QKeySequence.StandardKey.Undo, self.table_view, self._on_undo)

    # -- slots ------------------------------------------------------------

    def _on_add_station(self) -> None:
        row = self._model.rowCount()
        self._model.insertRows(row, 1)
        self.table_view.selectRow(row)

    def _on_remove_station(self) -> None:
        rows = sorted(
            {index.row() for index in self.table_view.selectionModel().selectedIndexes()},
            reverse=True,
        )
        if not rows:
            rows = [self._model.rowCount() - 1]
        for row in rows:
            if row >= 0:
                self._model.removeRows(row, 1)

    def _on_clear(self) -> None:
        self._model.clear()
        self._refresh_summary()

    def _on_undo(self) -> None:
        if not self._model.undo():
            return
        self._refresh_summary()

    def _on_import(self) -> None:
        """Open the import dialog and apply the result."""
        dialog = ImportDialog(parent=self)
        if not dialog.exec():
            return
        result = dialog.result_data()
        if result is None:
            return
        self.apply_import(result, mode=dialog.mode())

    def _on_chart(self) -> None:
        """Open the rainfall chart for the current table contents."""
        dataset = self._model.to_dataset()
        if dataset.is_empty:
            QMessageBox.information(
                self, "Rainfall Tools", "There is nothing to plot yet."
            )
            return
        dialog = ChartDialog(dataset, title="Manual rainfall", parent=self)
        dialog.exec()

    def apply_import(self, result, *, mode: str = "replace") -> None:
        """Apply an import result to the table and the repository.

        Args:
            result: An :class:`~rainfall_tools.core.import_plan.ImportResult`.
            mode: ``"append"`` merges into the current contents; anything else
                replaces them.
        """
        if mode == MODE_APPEND:
            merged = self._model.to_dataset()
            for station in result.dataset.stations.values():
                merged.add_station(station)
            merged.extend_observations(result.dataset.observations)
            merged.metadata.update(result.dataset.metadata)
            self._model.set_dataset(merged)
        else:
            self._model.set_dataset(result.dataset)
        self._refresh_summary()

    def _on_copy(self) -> None:
        selection = self.table_view.selectionModel()
        if selection is None or not selection.hasSelection():
            return
        indexes = selection.selectedIndexes()
        top_left = min(indexes, key=lambda i: (i.row(), i.column()))
        bottom_right = max(indexes, key=lambda i: (i.row(), i.column()))
        text = self._model.copy_text(top_left, bottom_right)
        if text:
            QApplication.clipboard().setText(text)

    def _on_paste(self) -> None:
        text = QApplication.clipboard().text()
        if not text.strip():
            return
        current = self.table_view.currentIndex()
        row = current.row() if current.isValid() else 0
        column = current.column() if current.isValid() else 0
        if not self._model.paste_text(text, row, column):
            QMessageBox.warning(
                self,
                "Paste failed",
                "No cell in the pasted block could be applied. Check that the "
                "values are valid numbers and dates.",
            )

    def _on_add_dates(self) -> None:
        start = self.date_start.date().toPyDate()
        count = self.date_count.value()
        self._model.add_date_columns(count, start_date=start)

    def _on_remove_date(self) -> None:
        indexes = self.table_view.selectionModel().selectedIndexes()
        columns = sorted({index.column() for index in indexes}, reverse=True)
        for column in columns:
            self._model.remove_date_column(column)

    def _on_crs_changed(self) -> None:
        authid = self.crs_selector.authid()
        if authid:
            self._model.set_crs_authid(authid)

    def _open_station_editor(self, row: int) -> None:
        """Open the per-station rainfall editor for *row*."""
        station = self._model.station_at(row)
        if station is None:
            return
        pairs = self._model.station_values(row)
        dialog = StationRainfallDialog(
            station.station_id, dict(pairs), parent=self
        )
        if dialog.exec():
            self._model.set_station_values(row, dialog.result_values())
            self._refresh_summary()

    def _on_push(self) -> None:
        dataset = self._model.to_dataset()
        self._repository.replace_all(dataset)
        self._refresh_summary()

    def _on_draw_stations(self) -> None:
        """Add a hull polygon around the table stations to the map."""
        from qgis.core import QgsProject

        from rainfall_tools.processing.dataset_bridge import station_points
        from rainfall_tools.processing.raster_writer import (
            station_hull_map_layer,
        )

        authid = self.crs_selector.authid()
        values = station_points(self._model.to_dataset(), authid)
        if len(values) < 3:
            QMessageBox.information(
                self,
                "Rainfall Tools",
                "Not enough stations to draw a hull polygon: add at least "
                f"three stations with X and Y coordinates (got {len(values)}).",
            )
            return
        try:
            layer = station_hull_map_layer("Rainfall stations", values, authid)
        except ValueError as error:
            QMessageBox.information(self, "Rainfall Tools", str(error))
            return
        QgsProject.instance().addMapLayer(layer)
        QMessageBox.information(
            self,
            "Rainfall Tools",
            f"Added a hull polygon around {len(values)} stations as the "
            "'Rainfall stations' map layer.",
        )

    def _on_pull(self) -> None:
        self._model.set_dataset(self._repository.to_dataset())
        self._refresh_summary()

    def _on_export(self) -> None:
        """Export the table contents to a CSV file."""
        dataset = self._model.to_dataset()
        if dataset.is_empty():
            QMessageBox.information(
                self, "Rainfall Tools", "There is nothing to export yet."
            )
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
            QMessageBox.warning(self, "Rainfall Tools", str(exc))
            return
        QMessageBox.information(self, "Rainfall Tools", f"Exported to {written}")

    def _on_clear_repository(self) -> None:
        """Empty the shared repository after a confirmation."""
        if self._repository.is_empty():
            QMessageBox.information(
                self, "Rainfall Tools", "The repository is already empty."
            )
            return
        answer = QMessageBox.question(
            self,
            "Clear repository",
            "Delete every station and measurement in the shared repository? "
            "The table contents are kept.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.clear_repository()

    def clear_repository(self) -> None:
        """Empty the shared repository without asking for confirmation."""
        self._repository.clear()
        self._refresh_summary()

    def _refresh_summary(self, *args) -> None:
        stations = self._model.rowCount()
        dates = len(self._model.dates)
        observations = self._model.observation_count()
        report = self._model.validation_report()

        parts = [
            f"{stations} station(s)",
            f"{dates} date(s)",
            f"{observations} measurement(s)",
        ]
        if report.has_errors:
            parts.append(f"<span style='color:#b00020'>{len(report.errors)} error(s)</span>")
        if report.warnings:
            parts.append(
                f"<span style='color:#a06000'>{len(report.warnings)} warning(s)</span>"
            )
        if not report.has_errors and not report.warnings:
            parts.append("<span style='color:#1b7f3b'>valid</span>")

        self.summary_label.setText(" · ".join(parts))
        self.undo_button.setEnabled(self._model.can_undo())

    # -- accessors --------------------------------------------------------

    @property
    def model(self) -> RainfallTableModel:
        """The underlying table model."""
        return self._model

    @property
    def table(self) -> QTableView:
        """The table view."""
        return self.table_view
