"""Read CSV and Excel files into a plain table.

The reader's only job is to turn a file into ``headers`` plus ``rows`` of raw
cell values. It performs no rainfall-specific interpretation, so it can be
tested with tiny fixtures and reused by any future importer.

Encoding and delimiter detection are deliberately conservative: the plugin
targets Indonesian and European exports, where semicolons and Windows-1252 are
common, so both are detected rather than assumed.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Union

from ..core.rainfall_model import RainfallError

#: Encodings tried in order when reading a CSV file.
CANDIDATE_ENCODINGS: tuple[str, ...] = (
    "utf-8-sig",
    "utf-8",
    "cp1252",
    "latin-1",
)

#: Delimiters tried in order when sniffing a CSV file.
CANDIDATE_DELIMITERS: tuple[str, ...] = (",", ";", "\t", "|")

#: Excel file extensions handled by :func:`read_table`.
EXCEL_SUFFIXES: tuple[str, ...] = (".xlsx", ".xlsm")


class ImportReadError(RainfallError):
    """Raised when a source file cannot be read at all."""


@dataclass
class Table:
    """A raw tabular file: one header row plus data rows.

    :param headers: Header cells, in column order. May contain ``None``.
    :param rows: Data rows. Rows shorter than ``headers`` are padded with
        ``None`` when read, so every row has the same length.
    :param sheet_names: Worksheet names, for Excel files.
    :param source: Path the table came from, for provenance.
    :param decimal_separator: Decimal mark detected in the file, ``"."`` or
        ``","``. Used to preselect the dialog's decimal separator.
    """

    headers: list[Any] = field(default_factory=list)
    rows: list[list[Any]] = field(default_factory=list)
    sheet_names: list[str] = field(default_factory=list)
    source: str = ""
    decimal_separator: str = "."

    @property
    def column_count(self) -> int:
        """Number of columns, taken from the header row."""
        return len(self.headers)

    @property
    def row_count(self) -> int:
        """Number of data rows."""
        return len(self.rows)

    def column_label(self, index: int) -> str:
        """Return a display label for a column, never empty."""
        if 0 <= index < len(self.headers):
            text = str(self.headers[index] or "").strip()
            if text:
                return text
        return f"Column {index + 1}"

    def cell(self, row: int, column: Any) -> Any:
        """Return a cell value, or ``None`` when out of range.

        A ``None`` column means "not mapped" and also yields ``None``, so
        callers can pass an optional mapping index straight through.
        """
        if column is None or not 0 <= row < len(self.rows):
            return None
        values = self.rows[row]
        if not 0 <= column < len(values):
            return None
        return values[column]


def read_table(
    path: Union[str, Path],
    *,
    sheet: Optional[str] = None,
    delimiter: Optional[str] = None,
    encoding: Optional[str] = None,
    header_row: int = 0,
) -> Table:
    """Read a CSV or Excel file into a :class:`Table`.

    The format is chosen from the file extension.

    :param path: File to read.
    :param sheet: Worksheet name, Excel only. Defaults to the first sheet.
    :param delimiter: CSV delimiter. Detected when omitted.
    :param encoding: CSV encoding. Detected when omitted.
    :param header_row: Zero-based index of the header row.
    :raises ImportReadError: when the file is missing, unreadable, or empty.
    """
    source = Path(path)
    if not source.exists():
        raise ImportReadError(f"File not found: {source}")
    if not source.is_file():
        raise ImportReadError(f"Not a file: {source}")

    suffix = source.suffix.lower()
    if suffix in EXCEL_SUFFIXES:
        return read_excel(source, sheet=sheet, header_row=header_row)
    if suffix == ".xls":
        raise ImportReadError(
            "Legacy .xls files are not supported. Save the workbook as .xlsx "
            "and import it again."
        )
    return read_csv(
        source,
        delimiter=delimiter,
        encoding=encoding,
        header_row=header_row,
    )


def read_csv(
    path: Union[str, Path],
    *,
    delimiter: Optional[str] = None,
    encoding: Optional[str] = None,
    header_row: int = 0,
) -> Table:
    """Read a delimited text file into a :class:`Table`.

    :param path: File to read.
    :param delimiter: Field delimiter. Sniffed when omitted.
    :param encoding: Text encoding. Sniffed when omitted.
    :param header_row: Zero-based index of the header row.
    :raises ImportReadError: when the file cannot be decoded or is empty.
    """
    source = Path(path)
    try:
        raw = source.read_bytes()
    except OSError as exc:
        raise ImportReadError(f"Cannot read {source}: {exc}") from exc

    if not raw.strip():
        raise ImportReadError(f"File is empty: {source}")

    text, used_encoding = _decode(raw, encoding)
    used_delimiter = delimiter or _sniff_delimiter(text)

    try:
        parsed = list(csv.reader(io.StringIO(text), delimiter=used_delimiter))
    except csv.Error as exc:
        raise ImportReadError(f"Cannot parse {source}: {exc}") from exc

    parsed = [row for row in parsed if any(str(c).strip() for c in row)]
    if not parsed:
        raise ImportReadError(f"File has no data rows: {source}")

    if header_row >= len(parsed):
        raise ImportReadError(
            f"Header row {header_row + 1} is beyond the end of {source}"
        )

    headers = [str(c).strip() for c in parsed[header_row]]
    body = parsed[header_row + 1 :]
    width = len(headers)
    rows = [_pad(row, width) for row in body]

    return Table(
        headers=headers,
        rows=rows,
        source=str(source),
        sheet_names=[],
        decimal_separator=detect_decimal_separator(text, used_delimiter),
    )


def read_excel(
    path: Union[str, Path],
    *,
    sheet: Optional[str] = None,
    header_row: int = 0,
) -> Table:
    """Read an ``.xlsx`` worksheet into a :class:`Table`.

    :param path: Workbook to read.
    :param sheet: Worksheet name. Defaults to the active sheet.
    :param header_row: Zero-based index of the header row.
    :raises ImportReadError: when openpyxl is unavailable or the sheet is empty.
    """
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - openpyxl ships with QGIS
        raise ImportReadError(
            "openpyxl is required to import Excel files but is not installed."
        ) from exc

    source = Path(path)
    try:
        workbook = load_workbook(
            filename=str(source), read_only=True, data_only=True
        )
    except Exception as exc:  # noqa: BLE001 - openpyxl raises many types
        raise ImportReadError(f"Cannot open {source}: {exc}") from exc

    try:
        names = list(workbook.sheetnames)
        if sheet is not None:
            if sheet not in names:
                raise ImportReadError(
                    f"Worksheet {sheet!r} not found. Available: {', '.join(names)}"
                )
            worksheet = workbook[sheet]
        else:
            worksheet = workbook[names[0]] if names else None
        if worksheet is None:
            raise ImportReadError(f"Workbook has no worksheets: {source}")

        raw_rows = [
            list(row)
            for row in worksheet.iter_rows(values_only=True)
        ]
    finally:
        workbook.close()

    raw_rows = [row for row in raw_rows if any(_has_value(c) for c in row)]
    if not raw_rows:
        raise ImportReadError(f"Worksheet is empty: {source}")

    if header_row >= len(raw_rows):
        raise ImportReadError(
            f"Header row {header_row + 1} is beyond the end of the worksheet"
        )

    headers = ["" if c is None else str(c).strip() for c in raw_rows[header_row]]
    body = raw_rows[header_row + 1 :]
    width = len(headers)
    rows = [_pad(row, width) for row in body]

    return Table(
        headers=headers,
        rows=rows,
        source=str(source),
        sheet_names=names,
    )


def detect_decimal_separator(text: str, delimiter: str = ",") -> str:
    """Guess whether numbers in *text* use a comma or a point decimal mark.

    A semicolon-delimited file almost always uses commas as decimal marks,
    because a comma would otherwise be ambiguous with the delimiter. Otherwise
    the two patterns are counted and the more frequent one wins.

    :param text: Raw file text.
    :param delimiter: Delimiter already chosen for the file.
    :returns: ``","`` or ``"."``.
    """
    if delimiter == ";":
        return ","
    sample = "\n".join(text.splitlines()[:50])
    commas = len(re.findall(r"\d,\d", sample))
    points = len(re.findall(r"\d\.\d", sample))
    return "," if commas > points else "."


def list_sheets(path: Union[str, Path]) -> list[str]:
    """Return the worksheet names in an Excel workbook.

    :returns: Worksheet names, or an empty list for non-Excel files.
    """
    source = Path(path)
    if source.suffix.lower() not in EXCEL_SUFFIXES:
        return []
    try:
        from openpyxl import load_workbook
    except ImportError:  # pragma: no cover - openpyxl ships with QGIS
        return []
    try:
        workbook = load_workbook(filename=str(source), read_only=True)
    except Exception:  # noqa: BLE001 - openpyxl raises many types
        return []
    try:
        return list(workbook.sheetnames)
    finally:
        workbook.close()


def _decode(raw: bytes, encoding: Optional[str]) -> tuple[str, str]:
    """Decode bytes using *encoding*, or the first candidate that works."""
    candidates = (encoding,) if encoding else CANDIDATE_ENCODINGS
    for candidate in candidates:
        if not candidate:
            continue
        try:
            return raw.decode(candidate), candidate
        except (UnicodeDecodeError, LookupError):
            continue
    # latin-1 never fails, so this is only reached for an unknown encoding name.
    return raw.decode("latin-1", errors="replace"), "latin-1"


def _sniff_delimiter(text: str) -> str:
    """Return the delimiter that yields the most consistent column count."""
    sample = "\n".join(text.splitlines()[:20])
    best = ","
    best_score = -1
    for candidate in CANDIDATE_DELIMITERS:
        counts = [line.count(candidate) for line in sample.splitlines() if line.strip()]
        if not counts:
            continue
        first = counts[0]
        if first == 0:
            continue
        consistent = sum(1 for c in counts if c == first)
        score = first * 100 + consistent
        if score > best_score:
            best_score = score
            best = candidate
    return best


def _pad(row: list[Any], width: int) -> list[Any]:
    """Return *row* padded or truncated to *width* cells."""
    if len(row) == width:
        return list(row)
    if len(row) < width:
        return list(row) + [None] * (width - len(row))
    return list(row[:width])


def _has_value(cell: Any) -> bool:
    """``True`` when a cell holds something other than blank."""
    if cell is None:
        return False
    return bool(str(cell).strip())
