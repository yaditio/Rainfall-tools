"""Import dialog: pick a file, map columns, preview, validate, confirm.

The dialog follows the workflow in the specification:

1. Select file.
2. Select worksheet, if Excel.
3. Detect available columns.
4. Map station ID/name, X, Y, date and rainfall fields.
5. Select coordinate reference system.
6. Preview imported data.
7. Validate data.
8. Choose replace or append.
9. Confirm import.

Invalid records are never discarded silently: the preview runs the real import
and reports every skipped row with its reason.
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Any, Optional

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.import_plan import (
    ColumnMapping,
    ImportFormat,
    ImportOptions,
    ImportResult,
    detect_format,
    guess_mapping,
)
from ..core.rainfall_model import ObservationInterval
from ..services.import_service import import_table
from ..services.tabular_reader import (
    ImportReadError,
    Table,
    list_sheets,
    read_table,
)
from .widgets import CrsSelector

#: Import mode: replace the repository contents.
MODE_REPLACE = "replace"
#: Import mode: append to the repository contents.
MODE_APPEND = "append"

#: Maximum number of records shown in the preview table.
PREVIEW_ROWS = 50

#: Mapping fields shown in the dialog, in display order.
_FIELD_LABELS: tuple[tuple[str, str], ...] = (
    ("station_id", "Station ID *"),
    ("station_name", "Station name"),
    ("x", "X coordinate *"),
    ("y", "Y coordinate *"),
    ("date", "Date (long format) *"),
    ("rainfall", "Rainfall mm (long format) *"),
    ("interval", "Interval"),
    ("quality_flag", "Quality flag"),
)

#: Delimiter choices offered for CSV files.
_DELIMITERS: tuple[tuple[str, Optional[str]], ...] = (
    ("Detect automatically", None),
    ("Comma  ,", ","),
    ("Semicolon  ;", ";"),
    ("Tab", "\t"),
    ("Pipe  |", "|"),
)

#: Decimal separator choices.
_DECIMALS: tuple[tuple[str, str], ...] = (
    ("Point  1.5", "."),
    ("Comma  1,5", ","),
)

#: Interval assumed for rows whose interval column is blank or unrecognised.
_INTERVALS: tuple[tuple[str, ObservationInterval], ...] = (
    ("Daily total", ObservationInterval.DAILY),
    ("Monthly (max daily)", ObservationInterval.MONTHLY),
    ("Hourly", ObservationInterval.HOURLY),
)


class ImportDialog(QDialog):
    """Column-mapping and preview dialog for CSV and Excel imports.

    Args:
        parent: Optional Qt parent.
    """

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Import rainfall data")
        self.setMinimumSize(940, 720)

        self._table: Optional[Table] = None
        self._result: Optional[ImportResult] = None
        self._loading = False
        self._field_combos: dict[str, QComboBox] = {}

        layout = QVBoxLayout(self)
        layout.addWidget(self._build_source_group())
        layout.addWidget(self._build_mapping_group())
        layout.addWidget(self._build_preview_group(), 1)
        layout.addWidget(self._build_footer())

        self._refresh_state()

    # -- construction -----------------------------------------------------

    def _build_source_group(self) -> QGroupBox:
        group = QGroupBox("1. Source file")
        outer = QVBoxLayout(group)

        file_row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setReadOnly(True)
        self.path_edit.setPlaceholderText("No file selected")
        file_row.addWidget(self.path_edit, 1)
        self.browse_button = QPushButton("Browse…")
        file_row.addWidget(self.browse_button)
        outer.addLayout(file_row)

        form = QFormLayout()
        self.sheet_combo = QComboBox()
        self.sheet_combo.setEnabled(False)
        form.addRow("Worksheet:", self.sheet_combo)

        self.header_row_spin = QSpinBox()
        self.header_row_spin.setRange(1, 1000)
        self.header_row_spin.setValue(1)
        self.header_row_spin.setToolTip(
            "Which row of the file holds the column names."
        )
        form.addRow("Header row:", self.header_row_spin)

        self.delimiter_combo = QComboBox()
        for label, value in _DELIMITERS:
            self.delimiter_combo.addItem(label, value)
        form.addRow("Delimiter:", self.delimiter_combo)

        self.decimal_combo = QComboBox()
        for label, value in _DECIMALS:
            self.decimal_combo.addItem(label, value)
        form.addRow("Decimal separator:", self.decimal_combo)

        self.format_combo = QComboBox()
        self.format_combo.addItem("Wide — one row per station", ImportFormat.WIDE)
        self.format_combo.addItem("Long — one row per observation", ImportFormat.LONG)
        form.addRow("Layout:", self.format_combo)

        self.interval_combo = QComboBox()
        for label, value in _INTERVALS:
            self.interval_combo.addItem(label, value)
        self.interval_combo.setToolTip(
            "Interval assumed for rows whose interval column is blank.\n"
            "Monthly means each row holds the maximum daily rainfall of a month."
        )
        form.addRow("Default interval:", self.interval_combo)

        self.crs_selector = CrsSelector()
        form.addRow("Coordinate reference system:", self.crs_selector)

        outer.addLayout(form)
        return group

    def _build_mapping_group(self) -> QGroupBox:
        group = QGroupBox("2. Column mapping")
        outer = QVBoxLayout(group)

        form = QFormLayout()
        for field_name, label in _FIELD_LABELS:
            combo = QComboBox()
            combo.setMinimumWidth(240)
            self._field_combos[field_name] = combo
            form.addRow(label, combo)
        outer.addLayout(form)

        self.date_columns_label = QLabel("Date columns (wide format):")
        outer.addWidget(self.date_columns_label)

        self.date_columns_list = QListWidget()
        self.date_columns_list.setMaximumHeight(110)
        self.date_columns_list.setSelectionMode(
            QAbstractItemView.SelectionMode.NoSelection
        )
        outer.addWidget(self.date_columns_list)

        return group

    def _build_preview_group(self) -> QGroupBox:
        group = QGroupBox("3. Preview and validation")
        outer = QVBoxLayout(group)

        self.summary_label = QLabel("Select a file to begin.")
        self.summary_label.setWordWrap(True)
        self.summary_label.setStyleSheet(
            "QLabel { background: #f2f2f2; border: 1px solid #cccccc; "
            "padding: 6px; border-radius: 4px; }"
        )
        outer.addWidget(self.summary_label)

        self.preview_table = QTableWidget(0, 8)
        self.preview_table.setHorizontalHeaderLabels(
            [
                "Station ID",
                "Name",
                "X",
                "Y",
                "Date",
                "Rainfall (mm)",
                "Interval",
                "Flag",
            ]
        )
        self.preview_table.verticalHeader().setVisible(False)
        self.preview_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.preview_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )
        self.preview_table.horizontalHeader().setStretchLastSection(True)
        outer.addWidget(self.preview_table, 1)

        return group

    def _build_footer(self) -> QWidget:
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)

        layout.addWidget(QLabel("Import mode:"))
        self.replace_radio = QRadioButton("Replace existing dataset")
        self.replace_radio.setChecked(True)
        self.append_radio = QRadioButton("Append to existing dataset")
        self.mode_group = QButtonGroup(self)
        self.mode_group.addButton(self.replace_radio)
        self.mode_group.addButton(self.append_radio)
        layout.addWidget(self.replace_radio)
        layout.addWidget(self.append_radio)
        layout.addStretch(1)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Import")
        layout.addWidget(self.buttons)

        self.browse_button.clicked.connect(self._on_browse)
        self.sheet_combo.currentIndexChanged.connect(self._on_sheet_changed)
        self.header_row_spin.valueChanged.connect(self._on_header_row_changed)
        self.delimiter_combo.currentIndexChanged.connect(self._on_reload)
        self.decimal_combo.currentIndexChanged.connect(self._refresh_preview)
        self.format_combo.currentIndexChanged.connect(self._on_format_changed)
        self.crs_selector.crsChanged.connect(self._refresh_preview)
        self.date_columns_list.itemChanged.connect(self._refresh_preview)
        for combo in self._field_combos.values():
            combo.currentIndexChanged.connect(self._on_mapping_changed)
        self.buttons.accepted.connect(self._on_accept)
        self.buttons.rejected.connect(self.reject)

        return container

    # -- file loading -----------------------------------------------------

    def _on_browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select rainfall data file",
            "",
            "Tabular data (*.csv *.txt *.xlsx *.xlsm);;All files (*)",
        )
        if not path:
            return
        self.path_edit.setText(path)
        self._load_file()

    def _on_reload(self) -> None:
        if self._table is not None:
            self._load_file()

    def _on_sheet_changed(self) -> None:
        if self._loading or self._table is None:
            return
        self._load_file()

    def _on_header_row_changed(self) -> None:
        if self._loading or self._table is None:
            return
        self._load_file()

    def _load_file(self) -> None:
        """Read the selected file and rebuild the mapping controls."""
        path = self.path_edit.text().strip()
        if not path:
            return

        self._loading = True
        try:
            sheets = list_sheets(path)
            self.sheet_combo.clear()
            if sheets:
                self.sheet_combo.addItems(sheets)
                self.sheet_combo.setEnabled(True)
            else:
                self.sheet_combo.setEnabled(False)

            delimiter = self.delimiter_combo.currentData()
            sheet = self.sheet_combo.currentText() if sheets else None
            table = read_table(
                path,
                sheet=sheet or None,
                delimiter=delimiter,
                header_row=self.header_row_spin.value() - 1,
            )
        except ImportReadError as exc:
            self._table = None
            self._result = None
            self._set_summary(f"<b>Cannot read file.</b> {exc}", error=True)
            self.preview_table.setRowCount(0)
            self._loading = False
            self._refresh_state()
            return
        finally:
            self._loading = False

        self._table = table
        self._populate_mapping(table)
        self._refresh_preview()

    def _populate_mapping(self, table: Table) -> None:
        """Fill the mapping combos from the table headers."""
        self._loading = True
        try:
            guessed = guess_mapping(table.headers)
            fmt = detect_format(table.headers, guessed)

            for field_name, combo in self._field_combos.items():
                combo.clear()
                combo.addItem("— not mapped —", None)
                for index in range(table.column_count):
                    combo.addItem(table.column_label(index), index)
                self._select_column(combo, getattr(guessed, field_name))

            index = self.format_combo.findData(fmt)
            if index >= 0:
                self.format_combo.setCurrentIndex(index)

            decimal_index = self.decimal_combo.findData(table.decimal_separator)
            if decimal_index >= 0:
                self.decimal_combo.setCurrentIndex(decimal_index)

            self._rebuild_date_columns(table, guessed)
        finally:
            self._loading = False

    def _rebuild_date_columns(
        self, table: Table, mapping: ColumnMapping
    ) -> None:
        """Rebuild the checkable date-column list for wide format."""
        from ..core.date_utils import parse_datetime

        claimed = mapping.mapped_columns()
        previously_checked = self._checked_date_columns()

        self.date_columns_list.clear()
        for index in range(table.column_count):
            if index in claimed:
                continue
            item = QListWidgetItem(table.column_label(index))
            item.setData(Qt.ItemDataRole.UserRole, index)
            try:
                is_date = parse_datetime(table.headers[index]) is not None
            except (ValueError, TypeError):
                is_date = False
            if index in previously_checked:
                is_date = True
            item.setCheckState(
                Qt.CheckState.Checked if is_date else Qt.CheckState.Unchecked
            )
            self.date_columns_list.addItem(item)

    def _checked_date_columns(self) -> set[int]:
        """Return the column indices currently ticked as date columns."""
        checked: set[int] = set()
        for row in range(self.date_columns_list.count()):
            item = self.date_columns_list.item(row)
            if item.checkState() == Qt.CheckState.Checked:
                checked.add(int(item.data(Qt.ItemDataRole.UserRole)))
        return checked

    @staticmethod
    def _select_column(combo: QComboBox, column: Optional[int]) -> None:
        """Select the entry whose data equals *column*."""
        index = combo.findData(column)
        combo.setCurrentIndex(index if index >= 0 else 0)

    # -- mapping changes --------------------------------------------------

    def _on_format_changed(self) -> None:
        if self._loading:
            return
        self._refresh_state()
        self._refresh_preview()

    def _on_mapping_changed(self) -> None:
        if self._loading or self._table is None:
            return
        self._loading = True
        try:
            self._rebuild_date_columns(self._table, self._current_mapping())
        finally:
            self._loading = False
        self._refresh_preview()

    def _current_mapping(self) -> ColumnMapping:
        """Build a :class:`ColumnMapping` from the current combo state."""
        mapping = ColumnMapping()
        for field_name, combo in self._field_combos.items():
            setattr(mapping, field_name, combo.currentData())
        mapping.date_columns = sorted(self._checked_date_columns())
        return mapping

    def _current_format(self) -> ImportFormat:
        """Return the selected layout."""
        value = self.format_combo.currentData()
        return value if isinstance(value, ImportFormat) else ImportFormat.LONG

    def _current_options(self) -> ImportOptions:
        """Build the :class:`ImportOptions` from the current dialog state."""
        return ImportOptions(
            format=self._current_format(),
            mapping=self._current_mapping(),
            crs_authid=self.crs_selector.authid() or "EPSG:4326",
            decimal_separator=self.decimal_combo.currentData() or ".",
            default_interval=self.selected_interval(),
            source_label="import",
        )

    def selected_interval(self) -> ObservationInterval:
        """Return the interval assumed for rows without an interval value."""
        value = self.interval_combo.currentData()
        return value if isinstance(value, ObservationInterval) else ObservationInterval.DAILY

    # -- preview ----------------------------------------------------------

    def _refresh_preview(self) -> None:
        """Re-run the import and refresh the preview table and summary."""
        if self._loading:
            return
        if self._table is None:
            self._refresh_state()
            return

        options = self._current_options()
        missing = options.mapping.missing_fields(options.format)
        if missing:
            self._result = None
            self.preview_table.setRowCount(0)
            self._set_summary(
                "<b>Mapping incomplete.</b> Still needed: "
                + ", ".join(missing)
                + ".",
                error=True,
            )
            self._refresh_state()
            return

        result = import_table(self._table, options)
        self._result = result
        self._fill_preview(result)
        self._set_summary(self._summary_html(result), error=not result.ok)
        self._refresh_state()

    def _fill_preview(self, result: ImportResult) -> None:
        """Show the first :data:`PREVIEW_ROWS` imported observations."""
        observations = result.dataset.observations[:PREVIEW_ROWS]
        self.preview_table.setRowCount(len(observations))
        for row, observation in enumerate(observations):
            station = result.dataset.stations.get(observation.station_id)
            values = [
                observation.station_id,
                station.station_name if station else "",
                f"{station.x:g}" if station else "",
                f"{station.y:g}" if station else "",
                observation.timestamp.date().isoformat(),
                "" if observation.rainfall_mm is None
                else f"{observation.rainfall_mm:g}",
                observation.interval.value,
                observation.quality_flag.value,
            ]
            for column, text in enumerate(values):
                self.preview_table.setItem(row, column, QTableWidgetItem(str(text)))

    def _summary_html(self, result: ImportResult) -> str:
        """Build the validation summary shown above the preview."""
        stats = result.stats
        parts = [
            f"<b>{stats.total_records}</b> record(s) found",
            f"<b>{stats.valid_records}</b> valid",
            f"<b>{stats.invalid_records}</b> invalid",
            f"<b>{stats.duplicate_records}</b> duplicate",
            f"<b>{stats.missing_values}</b> missing value(s)",
            f"<b>{stats.stations_added}</b> station(s)",
        ]
        lines = [" · ".join(parts)]
        if result.skipped:
            lines.append(f"{len(result.skipped)} row(s) skipped:")
            for row_number, reason in result.skipped[:5]:
                lines.append(f"&nbsp;&nbsp;row {row_number}: {reason}")
            if len(result.skipped) > 5:
                lines.append(f"&nbsp;&nbsp;… and {len(result.skipped) - 5} more")
        if result.report.has_errors:
            lines.append(
                f"<span style='color:#b00020'>{len(result.report.errors)} "
                f"error(s)</span>"
            )
        if result.report.warnings:
            lines.append(
                f"<span style='color:#a06000'>{len(result.report.warnings)} "
                f"warning(s)</span>"
            )
        return "<br>".join(lines)

    def _set_summary(self, html: str, *, error: bool = False) -> None:
        """Set the summary label text and colour."""
        self.summary_label.setText(html)
        border = "#b00020" if error else "#cccccc"
        background = "#fdecec" if error else "#f2f2f2"
        self.summary_label.setStyleSheet(
            f"QLabel {{ background: {background}; border: 1px solid {border}; "
            "padding: 6px; border-radius: 4px; }"
        )

    def _refresh_state(self) -> None:
        """Enable or disable controls according to the selected layout."""
        fmt = self._current_format()
        wide = fmt is ImportFormat.WIDE

        self._field_combos["date"].setEnabled(not wide)
        self._field_combos["rainfall"].setEnabled(not wide)
        self.date_columns_label.setVisible(wide)
        self.date_columns_list.setVisible(wide)

        ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok_button.setEnabled(self._result is not None and self._result.ok)

    # -- result -----------------------------------------------------------

    def _on_accept(self) -> None:
        """Confirm the import, warning when records were skipped."""
        if self._result is None:
            return
        if self._result.skipped:
            answer = QMessageBox.question(
                self,
                "Import rainfall data",
                f"{len(self._result.skipped)} row(s) could not be imported and "
                "will be skipped. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.accept()

    def result_data(self) -> Optional[ImportResult]:
        """Return the previewed import result, or ``None``."""
        return self._result

    def mode(self) -> str:
        """Return :data:`MODE_REPLACE` or :data:`MODE_APPEND`."""
        return MODE_APPEND if self.append_radio.isChecked() else MODE_REPLACE

    def crs_authid(self) -> str:
        """Return the selected CRS authority id."""
        return self.crs_selector.authid() or "EPSG:4326"

    def source_path(self) -> str:
        """Return the selected file path."""
        return self.path_edit.text().strip()

    # -- test helpers -----------------------------------------------------

    def load_path(self, path: str) -> None:
        """Load *path* without opening a file dialog. Used by tests."""
        self.path_edit.setText(str(Path(path)))
        self._load_file()

    def set_mapping(self, **columns: Optional[int]) -> None:
        """Set mapping combos by field name. Used by tests."""
        self._loading = True
        try:
            for field_name, column in columns.items():
                combo = self._field_combos.get(field_name)
                if combo is not None:
                    self._select_column(combo, column)
        finally:
            self._loading = False
        self._refresh_preview()

    def set_format(self, fmt: ImportFormat) -> None:
        """Select a layout. Used by tests."""
        index = self.format_combo.findData(fmt)
        if index >= 0:
            self.format_combo.setCurrentIndex(index)

    def set_interval(self, interval: ObservationInterval) -> None:
        """Select the default interval. Used by tests."""
        index = self.interval_combo.findData(interval)
        if index >= 0:
            self.interval_combo.setCurrentIndex(index)

    def set_date_columns(self, columns: list[int]) -> None:
        """Tick exactly *columns* as date columns. Used by tests."""
        wanted = set(columns)
        self._loading = True
        try:
            for row in range(self.date_columns_list.count()):
                item = self.date_columns_list.item(row)
                index = int(item.data(Qt.ItemDataRole.UserRole))
                item.setCheckState(
                    Qt.CheckState.Checked
                    if index in wanted
                    else Qt.CheckState.Unchecked
                )
        finally:
            self._loading = False
        self._refresh_preview()

    def preview_row_count(self) -> int:
        """Number of rows currently shown in the preview table."""
        return self.preview_table.rowCount()

    def summary_text(self) -> str:
        """Plain text of the summary label, for assertions."""
        return self.summary_label.text()
