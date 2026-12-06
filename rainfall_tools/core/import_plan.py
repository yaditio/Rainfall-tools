"""Import planning objects: formats, column mappings and result statistics.

This module holds the Qt-free description of *what* an import should do. The
actual reading of files lives in :mod:`rainfall_tools.services.tabular_reader`
and the conversion into a dataset lives in
:mod:`rainfall_tools.services.import_service`.

Keeping the plan separate means the mapping heuristics and the completeness
rules can be unit tested without touching a file system or a GUI.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from .rainfall_model import ObservationInterval, RainfallDataset
from .validation import ValidationReport


class ImportFormat(str, Enum):
    """Layout of the source table."""

    WIDE = "wide"
    """One row per station; one column per date. ``Station | X | Y | 2024-01-01 | …``"""

    LONG = "long"
    """One row per observation. ``Station | X | Y | date | rainfall``"""


#: Header aliases used by :func:`guess_mapping`. Keys are canonical field names,
#: values are lowercase header fragments to look for. Indonesian spellings are
#: included because the plugin targets Indonesian datasets.
_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "station_id": (
        "station_id",
        "stationid",
        "station",
        "stasiun",
        "kode",
        "id",
        "pos",
    ),
    "station_name": ("station_name", "stationname", "name", "nama", "lokasi"),
    "x": ("x", "lon", "long", "longitude", "easting", "bujur", "utm_x"),
    "y": ("y", "lat", "latitude", "northing", "lintang", "utm_y"),
    "date": (
        "date",
        "tanggal",
        "time",
        "timestamp",
        "datetime",
        "waktu",
        "tgl",
        "hari",
    ),
    "rainfall": (
        "rainfall",
        "rain",
        "precip",
        "precipitation",
        "curah",
        "hujan",
        "ch",
        "mm",
        "value",
        "nilai",
        "depth",
    ),
    "interval": ("interval", "periode", "durasi"),
    "quality_flag": ("quality", "flag", "kualitas", "status"),
}


@dataclass
class ColumnMapping:
    """Which source column feeds which field.

    Columns are identified by zero-based index rather than by header text,
    because real spreadsheets contain duplicate and blank headers.

    :param date_columns: Wide format only. The columns holding rainfall values,
        one per date. The date itself comes from the header text.
    """

    station_id: Optional[int] = None
    station_name: Optional[int] = None
    x: Optional[int] = None
    y: Optional[int] = None
    date: Optional[int] = None
    rainfall: Optional[int] = None
    interval: Optional[int] = None
    quality_flag: Optional[int] = None
    date_columns: list[int] = field(default_factory=list)

    def missing_fields(self, fmt: ImportFormat) -> list[str]:
        """Return the canonical names of fields that still need a column.

        :param fmt: Layout being imported.
        """
        missing: list[str] = []
        if self.station_id is None:
            missing.append("station_id")
        if self.x is None:
            missing.append("x")
        if self.y is None:
            missing.append("y")
        if fmt is ImportFormat.LONG:
            if self.date is None:
                missing.append("date")
            if self.rainfall is None:
                missing.append("rainfall")
        elif not self.date_columns:
            missing.append("date_columns")
        return missing

    def is_complete(self, fmt: ImportFormat) -> bool:
        """``True`` when every required field has a column."""
        return not self.missing_fields(fmt)

    def mapped_columns(self) -> set[int]:
        """Return every column index referenced by this mapping."""
        used = {
            self.station_id,
            self.station_name,
            self.x,
            self.y,
            self.date,
            self.rainfall,
            self.interval,
            self.quality_flag,
        }
        used.discard(None)
        return {int(c) for c in used} | set(self.date_columns)


@dataclass
class ImportOptions:
    """Everything needed to turn a table into a dataset."""

    format: ImportFormat = ImportFormat.LONG
    mapping: ColumnMapping = field(default_factory=ColumnMapping)
    crs_authid: str = "EPSG:4326"
    decimal_separator: str = "."
    default_interval: ObservationInterval = ObservationInterval.DAILY
    source_label: str = "import"


@dataclass
class ImportStats:
    """Counters describing what an import did.

    A *record* is one observation slot: one row in long format, one row/date
    cell pair in wide format. Counting records rather than rows is what makes
    the numbers comparable between the two layouts.
    """

    rows_read: int = 0
    total_records: int = 0
    valid_records: int = 0
    invalid_records: int = 0
    duplicate_records: int = 0
    missing_values: int = 0
    stations_added: int = 0
    warnings: int = 0

    def summary(self) -> str:
        """Return a one-line human readable summary."""
        return (
            f"{self.total_records} record(s): "
            f"{self.valid_records} valid, "
            f"{self.invalid_records} invalid, "
            f"{self.duplicate_records} duplicate, "
            f"{self.missing_values} missing value(s), "
            f"{self.warnings} warning(s)"
        )


@dataclass
class ImportResult:
    """Outcome of an import attempt.

    :param skipped: ``(row_number, reason)`` pairs for every row that could not
        be used. Invalid records are never discarded silently.
    """

    dataset: RainfallDataset = field(default_factory=RainfallDataset)
    report: ValidationReport = field(default_factory=ValidationReport)
    stats: ImportStats = field(default_factory=ImportStats)
    skipped: list[tuple[int, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """``True`` when no error level issue was recorded."""
        return not self.report.has_errors

    def summary(self) -> str:
        """Return a multi-line summary suitable for a dialog."""
        lines = [self.stats.summary()]
        if self.skipped:
            lines.append(f"{len(self.skipped)} row(s) skipped:")
            for row, reason in self.skipped[:10]:
                lines.append(f"  row {row}: {reason}")
            if len(self.skipped) > 10:
                lines.append(f"  … and {len(self.skipped) - 10} more")
        return "\n".join(lines)


def _normalise_header(text: Any) -> str:
    """Lowercase a header and collapse separators to single underscores."""
    raw = str(text or "").strip().lower()
    for char in (" ", "-", ".", "/", "\\", "(", ")", "[", "]"):
        raw = raw.replace(char, "_")
    while "__" in raw:
        raw = raw.replace("__", "_")
    return raw.strip("_")


def guess_mapping(headers: list[Any]) -> ColumnMapping:
    """Guess a column mapping from header text.

    Matching is exact-first, then substring. A column is never assigned to two
    fields, so the result is always a valid (if possibly incomplete) mapping.

    :param headers: Header cells, in column order.
    :returns: A best-effort :class:`ColumnMapping`.
    """
    normalised = [_normalise_header(h) for h in headers]
    mapping = ColumnMapping()
    taken: set[int] = set()

    for field_name, aliases in _HEADER_ALIASES.items():
        index = _find_column(normalised, aliases, taken)
        if index is None:
            continue
        setattr(mapping, field_name, index)
        taken.add(index)

    return mapping


def _find_column(
    normalised: list[str], aliases: tuple[str, ...], taken: set[int]
) -> Optional[int]:
    """Return the first unused column matching one of *aliases*."""
    for alias in aliases:
        for index, header in enumerate(normalised):
            if index in taken or not header:
                continue
            if header == alias:
                return index
    for alias in aliases:
        for index, header in enumerate(normalised):
            if index in taken or not header:
                continue
            if alias in header:
                return index
    return None


def detect_format(headers: list[Any], mapping: Optional[ColumnMapping] = None) -> ImportFormat:
    """Decide whether a table looks wide or long.

    A table is long when it has both a date column and a rainfall column. It is
    wide when it has coordinates and at least one column whose header parses as
    a date. Anything else defaults to long, which is the safer assumption
    because it produces a clear "missing column" message instead of silently
    treating every column as a date.

    :param headers: Header cells, in column order.
    :param mapping: Pre-computed mapping; guessed when omitted.
    """
    from .date_utils import parse_datetime

    if mapping is None:
        mapping = guess_mapping(headers)

    if mapping.date is not None and mapping.rainfall is not None:
        return ImportFormat.LONG

    date_like = 0
    for index, header in enumerate(headers):
        if index in mapping.mapped_columns():
            continue
        try:
            if parse_datetime(header) is not None:
                date_like += 1
        except (ValueError, TypeError):
            continue
    if date_like and mapping.x is not None and mapping.y is not None:
        return ImportFormat.WIDE

    return ImportFormat.LONG


def find_date_columns(
    headers: list[Any], mapping: ColumnMapping
) -> list[int]:
    """Return the indices of columns whose header parses as a date.

    Columns already claimed by another field are excluded.

    :param headers: Header cells, in column order.
    :param mapping: Mapping whose claimed columns are skipped.
    """
    from .date_utils import parse_datetime

    claimed = mapping.mapped_columns()
    found: list[int] = []
    for index, header in enumerate(headers):
        if index in claimed:
            continue
        try:
            if parse_datetime(header) is not None:
                found.append(index)
        except (ValueError, TypeError):
            continue
    return found


def header_date(headers: list[Any], column: int) -> Optional[_dt.date]:
    """Return the date encoded in a wide-format header, or ``None``."""
    from .date_utils import parse_date

    if not 0 <= column < len(headers):
        return None
    try:
        return parse_date(headers[column])
    except (ValueError, TypeError):
        return None
