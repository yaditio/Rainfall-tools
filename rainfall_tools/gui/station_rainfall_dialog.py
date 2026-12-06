"""Per-station rainfall editor, opened from the Dates button in each row.

The Manual tab shows one row per station with a *Dates…* button instead of one
column per date. This dialog is what the button opens: a compact date/value
editor for a single station.
"""

from __future__ import annotations

import datetime as _dt
from typing import Optional

from qgis.PyQt.QtCore import QDate, Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.date_utils import format_iso_date
from ..core.rainfall_model import _normalise_rainfall

_MISSING_TEXT = ""


class StationRainfallDialog(QDialog):
    """Edit one station's daily rainfall values.

    Args:
        station_id: Identifier shown in the dialog title.
        values: ``{date: value or None}`` pairs to edit.
        parent: Optional Qt parent.
    """

    COL_DATE = 0
    COL_RAIN = 1

    def __init__(
        self,
        station_id: str,
        values: dict[_dt.date, Optional[float]],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Rainfall — {station_id}")
        self.setMinimumSize(360, 420)
        self._dates: list[_dt.date] = sorted(values)
        self._values: dict[_dt.date, Optional[float]] = dict(values)

        layout = QVBoxLayout(self)

        self.summary_label = QLabel()
        layout.addWidget(self.summary_label)

        self.table = QTableWidget(len(self._dates), 2, self)
        self.table.setHorizontalHeaderLabels(["Date", "Rainfall (mm)"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)

        add_row = QHBoxLayout()
        add_row.addWidget(QLabel("Add date:"))
        self.new_date = QDateEdit()
        self.new_date.setCalendarPopup(True)
        self.new_date.setDisplayFormat("yyyy-MM-dd")
        if self._dates:
            last = self._dates[-1]
            self.new_date.setDate(QDate(last.year, last.month, last.day))
        else:
            self.new_date.setDate(QDate.currentDate())
        add_row.addWidget(self.new_date, 1)
        add_row.addWidget(QLabel("Days:"))
        self.new_count = QSpinBox()
        self.new_count.setRange(1, 3660)
        self.new_count.setValue(7)
        add_row.addWidget(self.new_count)
        self.add_button = QPushButton("Add")
        add_row.addWidget(self.add_button)
        add_row.addStretch(1)
        layout.addLayout(add_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.add_button.clicked.connect(self._on_add_dates)
        self.table.cellChanged.connect(self._on_cell_changed)

        self._populate()
        self._refresh_summary()

    # -- construction helpers ---------------------------------------------

    def _populate(self) -> None:
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._dates))
        for row, date in enumerate(self._dates):
            date_item = QTableWidgetItem(format_iso_date(date))
            date_item.setFlags(
                date_item.flags() & ~Qt.ItemFlag.ItemIsEditable
            )
            self.table.setItem(row, self.COL_DATE, date_item)

            value = self._values.get(date)
            text = _MISSING_TEXT if value is None else _fmt(value)
            rain_item = QTableWidgetItem(text)
            rain_item.setTextAlignment(
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            )
            if value is None:
                rain_item.setBackground(QColor(255, 244, 214))
            self.table.setItem(row, self.COL_RAIN, rain_item)
        self.table.blockSignals(False)

    # -- slots -------------------------------------------------------------

    def _on_cell_changed(self, row: int, column: int) -> None:
        if column != self.COL_RAIN or not 0 <= row < len(self._dates):
            return
        date = self._dates[row]
        text = self.table.item(row, column).text().strip()
        try:
            parsed = _normalise_rainfall(text if text else None)
        except Exception:  # noqa: BLE001 - invalid input stays flagged, not fatal
            parsed = False  # sentinel: invalid
        if parsed is False:
            self.table.item(row, column).setBackground(QColor(255, 200, 200))
            return

        item = self.table.item(row, column)
        item.setBackground(
            QColor(255, 244, 214) if parsed is None else QColor(255, 255, 255)
        )
        self._values[date] = parsed
        self._refresh_summary()

    def _on_add_dates(self) -> None:
        start = self.new_date.date().toPyDate()
        count = self.new_count.value()
        existing = set(self._dates)
        added = 0
        for offset in range(count):
            date = start + _dt.timedelta(days=offset)
            if date not in existing:
                self._dates.append(date)
                self._values.setdefault(date, None)
                added += 1
        if added:
            self._dates.sort()
            self._populate()
            self._refresh_summary()

    # -- results -----------------------------------------------------------

    def result_values(self) -> dict[_dt.date, Optional[float]]:
        """The edited ``{date: value or None}`` mapping."""
        return dict(self._values)

    def _refresh_summary(self) -> None:
        total = len(self._dates)
        filled = sum(1 for v in self._values.values() if v is not None)
        missing = total - filled
        self.summary_label.setText(
            f"{filled} of {total} days filled · {missing} missing"
        )


def _fmt(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text or "0"


__all__ = ["StationRainfallDialog"]
