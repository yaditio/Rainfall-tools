"""Wide-format table model for manual rainfall entry.

Layout (one row per station, one column per date)::

    | Station | X | Y | 2024-01-01 | 2024-01-02 | ... |

The model is the single source of truth for the Manual Rainfall tab. It stores
values in a sparse dictionary keyed by ``(station_id, date)`` so that a missing
measurement is genuinely absent rather than a misleading ``0.0``.

The model deliberately has no dependency on the repository: callers convert to
and from :class:`~..core.rainfall_model.RainfallDataset` explicitly.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Iterable, Optional

from qgis.PyQt.QtCore import QAbstractTableModel, QModelIndex, Qt
from qgis.PyQt.QtGui import QColor

from ..core.date_utils import format_iso_date
from ..core.rainfall_model import (
    Observation,
    ObservationInterval,
    RainfallDataset,
    Station,
    ValidationError,
    _normalise_rainfall,
)
from ..core.validation import (
    ValidationReport,
    validate_coordinates,
    validate_dataset,
)

#: Column indices for the fixed (non-date) columns.
COL_STATION = 0
COL_NAME = 1
COL_X = 2
COL_Y = 3
#: Index of the per-row "Dates" button column shown in the Manual tab.
COL_DATES = 4
#: Index of the first date column. Date columns exist in the model (so paste
#: and dataset conversion keep working) but are hidden in the view; the
#: per-row Dates editor is the editing surface for rainfall values.
FIRST_DATE_COLUMN = 5

#: MIME type used for internal drag and drop.
MIME_TYPE = "text/plain"


class RainfallTableModel(QAbstractTableModel):
    """Editable wide-format rainfall table.

    Args:
        parent: Optional Qt parent.
    """

    def __init__(self, parent: Optional[Any] = None) -> None:
        super().__init__(parent)
        self._stations: list[Station] = []
        self._dates: list[_dt.date] = []
        self._values: dict[tuple[str, _dt.date], Optional[float]] = {}
        self._crs_authid = "EPSG:4326"
        self._undo_stack: list[dict[str, Any]] = []

    # -- Qt model interface ----------------------------------------------

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        if parent.isValid():
            return 0
        return len(self._stations)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        if parent.isValid():
            return 0
        return FIRST_DATE_COLUMN + len(self._dates)

    def headerData(  # noqa: N802
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if role != Qt.ItemDataRole.DisplayRole:
            return None

        if orientation == Qt.Orientation.Horizontal:
            if section == COL_STATION:
                return "Station"
            if section == COL_NAME:
                return "Name"
            if section == COL_X:
                return "X"
            if section == COL_Y:
                return "Y"
            if section == COL_DATES:
                return "Dates"
            date_index = section - FIRST_DATE_COLUMN
            if 0 <= date_index < len(self._dates):
                return format_iso_date(self._dates[date_index])
            return None

        if 0 <= section < len(self._stations):
            return section + 1
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.ItemIsDropEnabled
        if index.column() == COL_DATES:
            # The button column is not editable and not a paste target.
            return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        return (
            Qt.ItemFlag.ItemIsEnabled
            | Qt.ItemFlag.ItemIsSelectable
            | Qt.ItemFlag.ItemIsEditable
            | Qt.ItemFlag.ItemIsDragEnabled
        )

    def data(
        self,
        index: QModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid():
            return None

        row, column = index.row(), index.column()
        if not 0 <= row < len(self._stations):
            return None
        station = self._stations[row]

        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            if column == COL_STATION:
                return station.station_id
            if column == COL_NAME:
                return station.station_name
            if column == COL_X:
                return _format_coordinate(station.x)
            if column == COL_Y:
                return _format_coordinate(station.y)
            if column == COL_DATES:
                return "Dates…"
            value = self._value_at(row, column)
            if value is None:
                return "" if role == Qt.ItemDataRole.EditRole else None
            return _format_rainfall(value)

        if role == Qt.ItemDataRole.BackgroundRole:
            # Validation indicators: red for invalid coordinates, amber for
            # missing measurements. Zero rainfall is valid and stays white.
            if column in (COL_X, COL_Y):
                report = validate_coordinates(
                    station.x, station.y, station.crs_authid
                )
                if report.has_errors:
                    return QColor(255, 200, 200)
            elif column >= FIRST_DATE_COLUMN:
                if self._value_at(row, column) is None:
                    return QColor(255, 244, 214)
            return None

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if column >= FIRST_DATE_COLUMN or column == COL_DATES:
                return int(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
            if column in (COL_X, COL_Y):
                return int(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
            return int(
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )

        if role == Qt.ItemDataRole.ToolTipRole:
            if column == COL_DATES:
                return "Open the rainfall editor for this station"
            if column >= FIRST_DATE_COLUMN:
                date = self._date_at(column)
                if date is None:
                    return None
                value = self._value_at(row, column)
                if value is None:
                    return f"{station.station_id} — {format_iso_date(date)}: no data"
                return (
                    f"{station.station_id} — {format_iso_date(date)}: "
                    f"{_format_rainfall(value)} mm"
                )
            if column == COL_STATION:
                return f"Station id: {station.station_id}"
            if column == COL_NAME:
                return f"Station name: {station.station_name}"
            if column == COL_X:
                return f"X coordinate ({station.crs_authid})"
            if column == COL_Y:
                return f"Y coordinate ({station.crs_authid})"
            return None

        return None

    def setData(  # noqa: N802
        self,
        index: QModelIndex,
        value: Any,
        role: int = Qt.ItemDataRole.EditRole,
    ) -> bool:
        if not index.isValid() or role != Qt.ItemDataRole.EditRole:
            return False

        row, column = index.row(), index.column()
        if not 0 <= row < len(self._stations):
            return False
        station = self._stations[row]

        if column == COL_DATES:
            return False  # button column is not editable

        try:
            if column == COL_STATION:
                new_id = str(value).strip()
                if not new_id:
                    return False
                if new_id == station.station_id:
                    return False
                if any(s.station_id == new_id for s in self._stations):
                    return False
                self._push_undo()
                self._rename_station(row, new_id)
            elif column == COL_NAME:
                new_name = str(value).strip()
                if new_name == station.station_name:
                    return False
                self._push_undo()
                self._stations[row] = Station(
                    station_id=station.station_id,
                    station_name=new_name or station.station_id,
                    x=station.x,
                    y=station.y,
                    crs_authid=station.crs_authid,
                    source=station.source,
                )
            elif column == COL_X:
                self._push_undo()
                self._stations[row] = Station(
                    station_id=station.station_id,
                    station_name=station.station_name,
                    x=float(value),
                    y=station.y,
                    crs_authid=station.crs_authid,
                    source=station.source,
                )
            elif column == COL_Y:
                self._push_undo()
                self._stations[row] = Station(
                    station_id=station.station_id,
                    station_name=station.station_name,
                    x=station.x,
                    y=float(value),
                    crs_authid=station.crs_authid,
                    source=station.source,
                )
            else:
                date = self._date_at(column)
                if date is None:
                    return False
                parsed = _normalise_rainfall(value)
                key = (station.station_id, date)
                if parsed is None:
                    if key in self._values:
                        self._push_undo()
                        del self._values[key]
                    self.dataChanged.emit(
                        index,
                        index,
                        [Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole],
                    )
                    return True
                self._push_undo()
                self._values[key] = parsed
        except (ValidationError, TypeError, ValueError):
            return False

        self.dataChanged.emit(
            index,
            index,
            [Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole],
        )
        return True

    def insertRows(  # noqa: N802
        self,
        row: int,
        count: int,
        parent: QModelIndex = QModelIndex(),
    ) -> bool:
        if parent.isValid() or count <= 0:
            return False
        row = max(0, min(row, len(self._stations)))

        self.beginInsertRows(QModelIndex(), row, row + count - 1)
        for offset in range(count):
            self._stations.insert(row + offset, self._make_station(row + offset))
        self.endInsertRows()
        return True

    def removeRows(  # noqa: N802
        self,
        row: int,
        count: int,
        parent: QModelIndex = QModelIndex(),
    ) -> bool:
        if parent.isValid() or count <= 0:
            return False
        if row < 0 or row + count > len(self._stations):
            return False

        self.beginRemoveRows(QModelIndex(), row, row + count - 1)
        removed = self._stations[row : row + count]
        del self._stations[row : row + count]
        for station in removed:
            for key in [k for k in self._values if k[0] == station.station_id]:
                del self._values[key]
        self.endRemoveRows()
        return True

    # -- drag and drop (Excel paste) --------------------------------------

    def supportedDropActions(self) -> Qt.DropAction:  # noqa: N802
        return Qt.DropAction.CopyAction

    def mimeTypes(self) -> list[str]:  # noqa: N802
        return [MIME_TYPE]

    def dropMimeData(  # noqa: N802
        self,
        data: Any,
        action: Qt.DropAction,
        row: int,
        column: int,
        parent: QModelIndex,
    ) -> bool:
        if action == Qt.DropAction.IgnoreAction:
            return True
        if not data.hasText():
            return False

        text = data.text()
        if not text.strip():
            return False

        if parent.isValid():
            start_row, start_column = parent.row(), parent.column()
        else:
            start_row = row if row >= 0 else len(self._stations)
            start_column = column if column >= 0 else 0

        return self.paste_text(text, start_row, start_column)

    # -- bulk operations --------------------------------------------------

    def paste_text(self, text: str, start_row: int, start_column: int) -> bool:
        """Paste tab- or newline-separated text starting at a cell.

        This is what Excel and LibreOffice put on the clipboard, so it makes
        copy-paste from a spreadsheet work without any file round-trip.

        Args:
            text: Clipboard payload.
            start_row: First target row.
            start_column: First target column.

        Returns:
            ``True`` if at least one cell was written.
        """
        rows = [line for line in text.replace("\r\n", "\n").split("\n")]
        while rows and not rows[-1].strip():
            rows.pop()
        if not rows:
            return False

        # Grow the table so the paste fits. A paste that starts at or before
        # the button column shifts one column right past COL_DATES, so a row
        # copied as "Station, X, Y, value1, value2, ..." still lands its
        # values on consecutive date columns.
        needed_rows = start_row + len(rows)
        if needed_rows > len(self._stations):
            self.insertRows(len(self._stations), needed_rows - len(self._stations))

        shift = 1 if start_column <= COL_DATES else 0

        max_columns = max(len(line.split("\t")) for line in rows)
        last_target = start_column + max_columns - 1 + shift
        needed_dates = last_target - FIRST_DATE_COLUMN + 1
        if needed_dates > len(self._dates):
            self.add_date_columns(needed_dates - len(self._dates))

        written = False
        for row_offset, line in enumerate(rows):
            cells = line.split("\t")
            for column_offset, cell in enumerate(cells):
                target_row = start_row + row_offset
                target_column = start_column + column_offset
                if shift and target_column >= COL_DATES:
                    target_column += 1  # step over the button column
                if target_row >= len(self._stations):
                    continue
                if target_column >= self.columnCount():
                    continue
                index = self.index(target_row, target_column)
                if self.setData(index, cell.strip(), Qt.ItemDataRole.EditRole):
                    written = True
        return written

    def add_station(self, station: Station) -> int:
        """Append a station and return its row index."""
        row = len(self._stations)
        self.beginInsertRows(QModelIndex(), row, row)
        self._stations.append(station)
        self.endInsertRows()
        return row

    def add_date_column(self, date: _dt.date) -> int:
        """Append a date column and return its column index."""
        return self.add_date_columns(1, start_date=date)[0]

    def add_date_columns(
        self,
        count: int,
        start_date: Optional[_dt.date] = None,
    ) -> list[int]:
        """Append ``count`` consecutive date columns.

        Args:
            count: Number of columns to add.
            start_date: First date; defaults to the day after the last column.

        Returns:
            The new column indices.
        """
        if count <= 0:
            return []

        if start_date is None:
            if self._dates:
                start_date = self._dates[-1] + _dt.timedelta(days=1)
            else:
                start_date = _dt.date.today()

        first = self.columnCount()
        self.beginInsertColumns(QModelIndex(), first, first + count - 1)
        for offset in range(count):
            self._dates.append(start_date + _dt.timedelta(days=offset))
        self.endInsertColumns()
        return list(range(first, first + count))

    def remove_date_column(self, column: int) -> bool:
        """Remove a single date column."""
        date = self._date_at(column)
        if date is None:
            return False

        self.beginRemoveColumns(QModelIndex(), column, column)
        self._dates.remove(date)
        for key in [k for k in self._values if k[1] == date]:
            del self._values[key]
        self.endRemoveColumns()
        return True

    def clear(self) -> None:
        """Remove every station, date and value."""
        self.beginResetModel()
        self._stations.clear()
        self._dates.clear()
        self._values.clear()
        self._undo_stack.clear()
        self.endResetModel()

    # -- undo and clipboard ------------------------------------------------

    def _push_undo(self) -> None:
        """Snapshot the table state before a mutation."""
        self._undo_stack.append(
            {
                "stations": list(self._stations),
                "dates": list(self._dates),
                "values": dict(self._values),
                "crs_authid": self._crs_authid,
            }
        )
        if len(self._undo_stack) > 50:
            self._undo_stack.pop(0)

    def can_undo(self) -> bool:
        """``True`` when there is at least one snapshot to restore."""
        return bool(self._undo_stack)

    def undo(self) -> bool:
        """Restore the most recent snapshot.

        Returns ``False`` when the stack is empty.
        """
        if not self._undo_stack:
            return False
        snapshot = self._undo_stack.pop()
        self.beginResetModel()
        self._stations = snapshot["stations"]
        self._dates = snapshot["dates"]
        self._values = snapshot["values"]
        self._crs_authid = snapshot["crs_authid"]
        self.endResetModel()
        return True

    def copy_text(self, top_left: Any, bottom_right: Any) -> str:
        """Return a tab-separated block for the given index range.

        Missing cells become empty strings, matching what a spreadsheet
        round-trip expects.
        """
        if top_left is None or bottom_right is None:
            return ""
        rows = []
        for row in range(top_left.row(), bottom_right.row() + 1):
            cells = []
            for column in range(top_left.column(), bottom_right.column() + 1):
                text = self.data(
                    self.index(row, column), Qt.ItemDataRole.DisplayRole
                )
                cells.append("" if text is None else str(text))
            rows.append("\t".join(cells))
        return "\n".join(rows)

    # -- dataset conversion ----------------------------------------------

    def set_dataset(self, dataset: RainfallDataset) -> None:
        """Replace the table contents with a dataset.

        Stations become rows; the union of all observation timestamps becomes
        the date columns. Hourly observations are reduced to their date, which
        is the only granularity the wide layout can represent.
        """
        self._push_undo()
        self.beginResetModel()
        self._stations = list(dataset.stations.values())
        self._values = {}

        dates: set[_dt.date] = set()
        for observation in dataset.observations:
            dates.add(observation.timestamp.date())
        self._dates = sorted(dates)

        for observation in dataset.observations:
            key = (observation.station_id, observation.timestamp.date())
            self._values[key] = observation.rainfall_mm

        if self._stations:
            self._crs_authid = self._stations[0].crs_authid
        self.endResetModel()

    def to_dataset(self) -> RainfallDataset:
        """Build a dataset from the current table contents."""
        dataset = RainfallDataset()
        for station in self._stations:
            dataset.add_station(station)

        for (station_id, date), value in self._values.items():
            if value is None:
                continue
            if station_id not in dataset.stations:
                continue
            dataset.add_observation(
                Observation(
                    station_id=station_id,
                    timestamp=_dt.datetime.combine(
                        date, _dt.time(0, 0), tzinfo=_dt.timezone.utc
                    ),
                    rainfall_mm=value,
                    interval=ObservationInterval.DAILY,
                )
            )
        return dataset

    def validation_report(self) -> ValidationReport:
        """Validate the current table contents."""
        return validate_dataset(self.to_dataset())

    # -- accessors --------------------------------------------------------

    @property
    def dates(self) -> list[_dt.date]:
        """The date columns, in order."""
        return list(self._dates)

    @property
    def stations(self) -> list[Station]:
        """The station rows, in order."""
        return list(self._stations)

    @property
    def crs_authid(self) -> str:
        """CRS applied to newly created stations."""
        return self._crs_authid

    def set_crs_authid(self, authid: str) -> None:
        """Set the CRS used for new stations and re-label existing ones."""
        authid = str(authid).strip()
        if not authid:
            return
        self._crs_authid = authid
        if not self._stations:
            return
        self._stations = [
            Station(
                station_id=s.station_id,
                station_name=s.station_name,
                x=s.x,
                y=s.y,
                crs_authid=authid,
                source=s.source,
            )
            for s in self._stations
        ]
        if self._stations:
            top_left = self.index(0, COL_X)
            bottom_right = self.index(len(self._stations) - 1, COL_Y)
            self.dataChanged.emit(top_left, bottom_right)

    def value_at(self, row: int, date: _dt.date) -> Optional[float]:
        """Return the stored rainfall for a row and date, or ``None``."""
        if not 0 <= row < len(self._stations):
            return None
        return self._values.get((self._stations[row].station_id, date))

    def set_value(self, row: int, date: _dt.date, value: Optional[float]) -> bool:
        """Store a rainfall value for a row and date."""
        column = self.column_for_date(date)
        if column is None:
            return False
        return self.setData(
            self.index(row, column), "" if value is None else value
        )

    def column_for_date(self, date: _dt.date) -> Optional[int]:
        """Return the column index for a date, or ``None``."""
        try:
            return FIRST_DATE_COLUMN + self._dates.index(date)
        except ValueError:
            return None

    def date_for_column(self, column: int) -> Optional[_dt.date]:
        """Return the date for a column index, or ``None``."""
        return self._date_at(column)

    def station_at(self, row: int) -> Optional[Station]:
        """Return the station for a row, or ``None``."""
        if 0 <= row < len(self._stations):
            return self._stations[row]
        return None

    def observation_count(self) -> int:
        """Number of stored (non-missing) measurements."""
        return sum(1 for value in self._values.values() if value is not None)

    def station_values(self, row: int) -> list[tuple[_dt.date, Optional[float]]]:
        """Return ``(date, value)`` pairs for a station row, dates in order.

        Missing measurements are ``None``; this is the data behind the
        per-row rainfall editor.
        """
        if not 0 <= row < len(self._stations):
            return []
        station_id = self._stations[row].station_id
        return [(d, self._values.get((station_id, d))) for d in self._dates]

    def set_station_values(
        self,
        row: int,
        values: dict[_dt.date, Optional[float]],
    ) -> None:
        """Replace the rainfall values of one station row.

        Dates absent from *values* keep their stored value; a ``None`` entry
        clears the measurement for that date.
        """
        if not 0 <= row < len(self._stations):
            return
        station_id = self._stations[row].station_id
        self._push_undo()
        for date, value in values.items():
            key = (station_id, date)
            if value is None:
                self._values.pop(key, None)
            else:
                self._values[key] = value
        if self._dates:
            top_left = self.index(row, FIRST_DATE_COLUMN)
            bottom_right = self.index(row, self.columnCount() - 1)
            self.dataChanged.emit(
                top_left,
                bottom_right,
                [Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole],
            )

    # -- internals --------------------------------------------------------

    def _date_at(self, column: int) -> Optional[_dt.date]:
        index = column - FIRST_DATE_COLUMN
        if 0 <= index < len(self._dates):
            return self._dates[index]
        return None

    def _value_at(self, row: int, column: int) -> Optional[float]:
        date = self._date_at(column)
        if date is None:
            return None
        if not 0 <= row < len(self._stations):
            return None
        return self._values.get((self._stations[row].station_id, date))

    def _make_station(self, row: int) -> Station:
        existing = {s.station_id for s in self._stations}
        counter = row + 1
        while f"ST{counter:03d}" in existing:
            counter += 1
        return Station(
            station_id=f"ST{counter:03d}",
            station_name=f"ST{counter:03d}",
            x=0.0,
            y=0.0,
            crs_authid=self._crs_authid,
        )

    def _rename_station(self, row: int, new_id: str) -> None:
        station = self._stations[row]
        old_id = station.station_id
        self._stations[row] = Station(
            station_id=new_id,
            station_name=station.station_name,
            x=station.x,
            y=station.y,
            crs_authid=station.crs_authid,
            source=station.source,
        )
        for key in [k for k in self._values if k[0] == old_id]:
            self._values[(new_id, key[1])] = self._values.pop(key)


def _format_coordinate(value: float) -> str:
    """Format a coordinate without trailing zeros."""
    text = f"{value:.8f}".rstrip("0").rstrip(".")
    return text or "0"


def _format_rainfall(value: float) -> str:
    """Format a rainfall amount without trailing zeros."""
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text or "0"


def build_model_from_rows(
    rows: Iterable[Iterable[Any]],
    dates: Iterable[_dt.date],
    crs_authid: str = "EPSG:4326",
) -> RainfallTableModel:
    """Convenience helper to build a model from plain Python rows.

    Args:
        rows: Iterables of ``(station_id, x, y, value1, value2, ...)``.
        dates: Date columns, in order.
        crs_authid: CRS for the stations.

    Returns:
        A populated :class:`RainfallTableModel`.
    """
    model = RainfallTableModel()
    model.set_crs_authid(crs_authid)
    date_list = list(dates)
    if date_list:
        model.add_date_columns(len(date_list), start_date=date_list[0])

    for row in rows:
        values = list(row)
        if len(values) < 3:
            continue
        station_id, x, y = values[0], values[1], values[2]
        model.add_station(
            Station(
                station_id=str(station_id),
                station_name=str(station_id),
                x=float(x),
                y=float(y),
                crs_authid=crs_authid,
            )
        )
        row_index = model.rowCount() - 1
        for offset, raw in enumerate(values[3:]):
            if offset >= len(date_list):
                break
            model.set_value(row_index, date_list[offset], _normalise_rainfall(raw))
    return model
