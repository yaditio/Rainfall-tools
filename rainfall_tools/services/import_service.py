"""Convert a raw table into a validated rainfall dataset.

The service is Qt-free so the whole import path can be unit tested. It never
discards a record silently: every row that cannot be used is recorded in
:attr:`ImportResult.skipped` with a reason, and every soft problem is recorded
in :attr:`ImportResult.report`.

The specification's central rule is enforced here: *missing rainfall must be
NULL, not zero*, and *a rainfall value of 0.0 is valid*.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Optional

from ..core.date_utils import parse_datetime
from ..core.import_plan import (
    ImportFormat,
    ImportOptions,
    ImportResult,
    ImportStats,
    find_date_columns,
    header_date,
)
from ..core.rainfall_model import (
    Observation,
    ObservationInterval,
    QualityFlag,
    RainfallDataset,
    Station,
    ValidationError,
)
from ..core.validation import validate_coordinates
from .tabular_reader import Table


def import_table(table: Table, options: ImportOptions) -> ImportResult:
    """Convert *table* into a dataset using *options*.

    :param table: Raw table read from a CSV or Excel file.
    :param options: Format, column mapping, CRS and parsing preferences.
    :returns: An :class:`ImportResult` holding the dataset, the validation
        report, the statistics and the list of skipped rows.
    """
    if options.format is ImportFormat.WIDE:
        return _import_wide(table, options)
    return _import_long(table, options)


# ---------------------------------------------------------------------------
# Long format: one row per observation
# ---------------------------------------------------------------------------

def _import_long(table: Table, options: ImportOptions) -> ImportResult:
    """Import a long-format table."""
    result = ImportResult()
    mapping = options.mapping
    result.dataset.metadata.update(_metadata(table, options))

    stations: dict[str, Station] = {}
    seen: set[tuple[str, _dt.datetime]] = set()
    station_rows: dict[str, int] = {}

    for offset, row in enumerate(table.rows):
        row_number = offset + 1
        result.stats.rows_read += 1

        station_id = _text(table.cell(offset, mapping.station_id))
        if not station_id:
            result.stats.invalid_records += 1
            result.report.error(
                "missing_station_id",
                "Row has no station identifier",
                row=row_number,
            )
            result.skipped.append((row_number, "missing station identifier"))
            continue

        x = _number(table.cell(offset, mapping.x), options.decimal_separator)
        y = _number(table.cell(offset, mapping.y), options.decimal_separator)
        if x is None or y is None:
            result.stats.invalid_records += 1
            result.report.error(
                "missing_coordinates",
                f"Station {station_id!r} has missing or non-numeric coordinates",
                station_id=station_id,
                row=row_number,
            )
            result.skipped.append((row_number, "missing or non-numeric coordinates"))
            continue

        coordinate_report = validate_coordinates(
            x, y, options.crs_authid, station_id=station_id, row=row_number
        )
        if coordinate_report.has_errors:
            result.stats.invalid_records += 1
            result.report.extend(coordinate_report)
            result.skipped.append((row_number, "coordinates out of range"))
            continue
        result.report.extend(coordinate_report)

        station_name = _text(table.cell(offset, mapping.station_name)) or station_id
        station = _station(
            station_id, station_name, x, y, options, stations, result, row_number
        )
        if station is None:
            continue

        raw_date = table.cell(offset, mapping.date)
        try:
            moment = parse_datetime(raw_date)
        except (ValueError, TypeError):
            moment = None
        if moment is None:
            result.stats.invalid_records += 1
            result.report.error(
                "invalid_date",
                f"Unrecognised date {raw_date!r}",
                station_id=station_id,
                row=row_number,
            )
            result.skipped.append((row_number, f"invalid date {raw_date!r}"))
            continue

        result.stats.total_records += 1
        timestamp = moment.replace(tzinfo=_dt.timezone.utc)

        raw_rainfall = table.cell(offset, mapping.rainfall)
        rainfall, problem = _rainfall(raw_rainfall, options.decimal_separator)
        if problem is not None:
            result.stats.invalid_records += 1
            result.report.error(
                "invalid_rainfall",
                f"{problem} (value {raw_rainfall!r})",
                station_id=station_id,
                timestamp=timestamp,
                row=row_number,
            )
            result.skipped.append((row_number, problem))
            continue

        if rainfall is None:
            result.stats.missing_values += 1
            result.report.info(
                "missing_rainfall",
                "Rainfall value is missing (NULL)",
                station_id=station_id,
                timestamp=timestamp,
                row=row_number,
            )
            continue

        key = (station_id, timestamp)
        if key in seen:
            result.stats.duplicate_records += 1
            result.report.warning(
                "duplicate_observation",
                "Duplicate station/date record; the first value was kept",
                station_id=station_id,
                timestamp=timestamp,
                row=row_number,
            )
            continue

        seen.add(key)
        result.stats.valid_records += 1
        result.dataset.add_observation(
            Observation(
                station_id=station_id,
                timestamp=timestamp,
                rainfall_mm=rainfall,
                interval=_interval(table.cell(offset, mapping.interval), options),
                quality_flag=_quality(table.cell(offset, mapping.quality_flag)),
            )
        )

    result.stats.stations_added = len(result.dataset.stations)
    result.stats.warnings = len(result.report.warnings)
    return result


# ---------------------------------------------------------------------------
# Wide format: one row per station, one column per date
# ---------------------------------------------------------------------------

def _import_wide(table: Table, options: ImportOptions) -> ImportResult:
    """Import a wide-format table."""
    result = ImportResult()
    mapping = options.mapping
    result.dataset.metadata.update(_metadata(table, options))

    date_columns = list(mapping.date_columns) or find_date_columns(
        table.headers, mapping
    )
    if not date_columns:
        result.report.error(
            "no_date_columns",
            "No column header could be read as a date, so there is nothing to "
            "import. Check the header row or switch to long format.",
        )
        return result

    stations: dict[str, Station] = {}
    seen: set[tuple[str, _dt.datetime]] = set()

    for offset, row in enumerate(table.rows):
        row_number = offset + 1
        result.stats.rows_read += 1

        station_id = _text(table.cell(offset, mapping.station_id))
        if not station_id:
            result.stats.invalid_records += 1
            result.report.error(
                "missing_station_id",
                "Row has no station identifier",
                row=row_number,
            )
            result.skipped.append((row_number, "missing station identifier"))
            continue

        x = _number(table.cell(offset, mapping.x), options.decimal_separator)
        y = _number(table.cell(offset, mapping.y), options.decimal_separator)
        if x is None or y is None:
            result.stats.invalid_records += 1
            result.report.error(
                "missing_coordinates",
                f"Station {station_id!r} has missing or non-numeric coordinates",
                station_id=station_id,
                row=row_number,
            )
            result.skipped.append((row_number, "missing or non-numeric coordinates"))
            continue

        coordinate_report = validate_coordinates(
            x, y, options.crs_authid, station_id=station_id, row=row_number
        )
        if coordinate_report.has_errors:
            result.stats.invalid_records += 1
            result.report.extend(coordinate_report)
            result.skipped.append((row_number, "coordinates out of range"))
            continue
        result.report.extend(coordinate_report)

        station_name = _text(table.cell(offset, mapping.station_name)) or station_id
        station = _station(
            station_id, station_name, x, y, options, stations, result, row_number
        )
        if station is None:
            continue

        for column in date_columns:
            date = header_date(table.headers, column)
            if date is None:
                continue
            result.stats.total_records += 1
            timestamp = _dt.datetime.combine(
                date, _dt.time(0, 0), tzinfo=_dt.timezone.utc
            )

            raw_rainfall = table.cell(offset, column)
            rainfall, problem = _rainfall(raw_rainfall, options.decimal_separator)
            if problem is not None:
                result.stats.invalid_records += 1
                result.report.error(
                    "invalid_rainfall",
                    f"{problem} (value {raw_rainfall!r})",
                    station_id=station_id,
                    timestamp=timestamp,
                    row=row_number,
                )
                result.skipped.append(
                    (row_number, f"{problem} in column {table.column_label(column)}")
                )
                continue

            if rainfall is None:
                result.stats.missing_values += 1
                continue

            key = (station_id, timestamp)
            if key in seen:
                result.stats.duplicate_records += 1
                result.report.warning(
                    "duplicate_observation",
                    "Duplicate station/date record; the first value was kept",
                    station_id=station_id,
                    timestamp=timestamp,
                    row=row_number,
                )
                continue

            seen.add(key)
            result.stats.valid_records += 1
            result.dataset.add_observation(
                Observation(
                    station_id=station_id,
                    timestamp=timestamp,
                    rainfall_mm=rainfall,
                    interval=options.default_interval,
                )
            )

    result.stats.stations_added = len(result.dataset.stations)
    result.stats.warnings = len(result.report.warnings)
    return result


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _station(
    station_id: str,
    station_name: str,
    x: float,
    y: float,
    options: ImportOptions,
    stations: dict[str, Station],
    result: ImportResult,
    row_number: int,
) -> Optional[Station]:
    """Register a station, reporting conflicting coordinates.

    :returns: The station, or ``None`` when the row must be skipped.
    """
    existing = stations.get(station_id)
    if existing is not None:
        if abs(existing.x - x) > 1e-9 or abs(existing.y - y) > 1e-9:
            result.stats.invalid_records += 1
            result.report.error(
                "conflicting_coordinates",
                f"Station {station_id!r} appears with different coordinates: "
                f"({existing.x}, {existing.y}) versus ({x}, {y})",
                station_id=station_id,
                row=row_number,
            )
            result.skipped.append(
                (row_number, f"conflicting coordinates for {station_id!r}")
            )
            return None
        return existing

    try:
        station = Station(
            station_id=station_id,
            station_name=station_name,
            x=x,
            y=y,
            crs_authid=options.crs_authid,
            source=options.source_label,
        )
    except ValidationError as exc:
        result.stats.invalid_records += 1
        result.report.error(
            "invalid_station", str(exc), station_id=station_id, row=row_number
        )
        result.skipped.append((row_number, str(exc)))
        return None

    stations[station_id] = station
    result.dataset.add_station(station)
    return station


def _rainfall(value: Any, decimal_separator: str) -> tuple[Optional[float], Optional[str]]:
    """Parse a rainfall cell.

    :returns: ``(value, problem)``. ``value`` is ``None`` for a missing
        measurement, which is not a problem. ``problem`` is a message when the
        cell holds something that cannot be a rainfall depth.
    """
    if value is None:
        return None, None
    if isinstance(value, bool):
        return None, "Boolean is not a valid rainfall value"
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip()
        if not text:
            return None, None
        if decimal_separator and decimal_separator != ".":
            text = text.replace(decimal_separator, ".")
        elif decimal_separator == "." and "," in text and "." not in text:
            # Tolerate a comma decimal separator even when '.' was requested.
            text = text.replace(",", ".")
        text = text.replace(" ", "")
        try:
            number = float(text)
        except ValueError:
            return None, "Non-numeric rainfall value"

    if number != number:
        return None, None
    if number < 0.0:
        return None, "Negative rainfall value"
    return number, None


def _number(value: Any, decimal_separator: str) -> Optional[float]:
    """Parse a coordinate cell, returning ``None`` when unusable."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip()
        if not text:
            return None
        if decimal_separator and decimal_separator != ".":
            text = text.replace(decimal_separator, ".")
        text = text.replace(" ", "")
        try:
            number = float(text)
        except ValueError:
            return None
    if number != number:
        return None
    return number


def _text(value: Any) -> str:
    """Return a trimmed string, or an empty string for blank cells."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _interval(value: Any, options: ImportOptions) -> ObservationInterval:
    """Resolve an interval cell, falling back to the configured default."""
    if value is None or not str(value).strip():
        return options.default_interval
    parsed = ObservationInterval.from_value(value)
    return options.default_interval if parsed is ObservationInterval.UNKNOWN else parsed


def _quality(value: Any) -> QualityFlag:
    """Resolve a quality flag cell."""
    return QualityFlag.from_value(value)


def _metadata(table: Table, options: ImportOptions) -> dict[str, Any]:
    """Build provenance metadata for an imported dataset."""
    return {
        "source": options.source_label,
        "source_file": table.source,
        "import_format": options.format.value,
        "crs_authid": options.crs_authid,
        "imported_at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
    }
