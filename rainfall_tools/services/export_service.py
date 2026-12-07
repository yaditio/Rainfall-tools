"""Export services: write rainfall data to files.

Phase 2 covers CSV only. GeoPackage and GeoTIFF outputs belong to later phases
(see the development plan, Phase 6).

The module is free of QGIS and Qt imports so it can be unit tested directly.
"""

from __future__ import annotations

import csv
import datetime as _dt
from pathlib import Path
from typing import Any, Iterable, Optional, Union

from ..core.rainfall_model import RainfallDataset, RainfallError

#: Column order of the exported long-format CSV.
CSV_COLUMNS: tuple[str, ...] = (
    "station_id",
    "station_name",
    "x",
    "y",
    "crs_authid",
    "timestamp",
    "rainfall_mm",
    "interval",
    "quality_flag",
)

#: Prefix used for provenance lines written above the header row.
METADATA_PREFIX = "# "


class ExportError(RainfallError):
    """Raised when data cannot be written to the requested file."""


def export_dataset_to_csv(
    dataset: RainfallDataset,
    path: Union[str, Path],
    *,
    delimiter: str = ",",
    include_metadata: bool = True,
) -> Path:
    """Write a dataset to a long-format CSV file.

    One row is written per observation. Missing rainfall is written as an empty
    field, never as ``0``. Provenance metadata is written as ``#`` comment lines
    above the header so the file stays readable by spreadsheet software while
    still carrying its origin.

    :param dataset: Data to write.
    :param path: Destination file path. Parent directories are created.
    :param delimiter: Field delimiter.
    :param include_metadata: Write the ``#`` provenance block.
    :returns: The resolved destination path.
    :raises ExportError: when the file cannot be written.
    """
    destination = Path(path)
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ExportError(f"Cannot create folder {destination.parent}: {exc}") from exc

    try:
        with destination.open("w", encoding="utf-8", newline="") as handle:
            if include_metadata:
                for line in _metadata_lines(dataset):
                    handle.write(line + "\n")
            writer = csv.writer(handle, delimiter=delimiter)
            writer.writerow(CSV_COLUMNS)
            for observation in dataset.observations:
                station = dataset.stations.get(observation.station_id)
                writer.writerow(
                    [
                        observation.station_id,
                        station.station_name if station else "",
                        station.x if station else "",
                        station.y if station else "",
                        station.crs_authid if station else "",
                        observation.timestamp.isoformat(),
                        "" if observation.rainfall_mm is None else observation.rainfall_mm,
                        observation.interval.value,
                        observation.quality_flag.value,
                    ]
                )
    except OSError as exc:
        raise ExportError(f"Cannot write {destination}: {exc}") from exc

    return destination


def export_dataset_to_excel(
    dataset: RainfallDataset,
    path: Union[str, Path],
    *,
    include_metadata: bool = True,
) -> Path:
    """Write a dataset to a long-format Excel workbook.

    The ``rainfall`` worksheet mirrors :func:`export_dataset_to_csv`: one row
    per observation, the same column order, missing rainfall as an empty cell.
    Provenance metadata is written to a separate ``metadata`` worksheet so the
    data sheet stays machine readable.

    :param dataset: Data to write.
    :param path: Destination file path. Parent directories are created.
    :param include_metadata: Write the ``metadata`` worksheet.
    :returns: The resolved destination path.
    :raises ExportError: when the file cannot be written.
    """
    try:
        from openpyxl import Workbook
    except ImportError as exc:  # pragma: no cover - openpyxl ships with QGIS
        raise ExportError(f"openpyxl is not available: {exc}") from exc

    destination = Path(path)
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "rainfall"
        sheet.append(list(CSV_COLUMNS))
        for observation in dataset.observations:
            station = dataset.stations.get(observation.station_id)
            sheet.append(
                [
                    observation.station_id,
                    station.station_name if station else "",
                    station.x if station else None,
                    station.y if station else None,
                    station.crs_authid if station else "",
                    observation.timestamp.isoformat(),
                    observation.rainfall_mm,
                    observation.interval.value,
                    observation.quality_flag.value,
                ]
            )
        if include_metadata:
            meta_sheet = workbook.create_sheet("metadata")
            meta_sheet.append(["key", "value"])
            for line in _metadata_lines(dataset):
                text = line[len(METADATA_PREFIX):]
                if ": " in text:
                    key, value = text.split(": ", 1)
                    meta_sheet.append([key, value])
                else:
                    meta_sheet.append([text, ""])
        workbook.save(str(destination))
    except OSError as exc:
        raise ExportError(f"Cannot write {destination}: {exc}") from exc

    return destination

def _metadata_lines(dataset: RainfallDataset) -> list[str]:
    """Render the provenance block for a dataset."""
    lines = [
        f"{METADATA_PREFIX}Rainfall Tools export",
        f"{METADATA_PREFIX}exported_at: "
        f"{_dt.datetime.now(_dt.timezone.utc).isoformat()}",
        f"{METADATA_PREFIX}station_count: {len(dataset.stations)}",
        f"{METADATA_PREFIX}observation_count: {len(dataset.observations)}",
    ]
    for key in sorted(dataset.metadata):
        value = dataset.metadata[key]
        if value is None:
            continue
        lines.append(f"{METADATA_PREFIX}{key}: {_format_metadata_value(value)}")
    return lines


def _format_metadata_value(value: Any) -> str:
    """Render one metadata value on a single line."""
    text = str(value)
    return " ".join(text.split())


def export_observations_to_csv(
    observations: Iterable[Any],
    path: Union[str, Path],
    *,
    delimiter: str = ",",
) -> Path:
    """Write a bare list of observations to CSV without station columns.

    Useful for quick exports where only the time series matters.

    :param observations: Iterable of :class:`~rainfall_tools.core.rainfall_model.Observation`.
    :param path: Destination file path.
    :param delimiter: Field delimiter.
    :returns: The resolved destination path.
    """
    destination = Path(path)
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter=delimiter)
            writer.writerow(
                ["station_id", "timestamp", "rainfall_mm", "interval", "quality_flag"]
            )
            for observation in observations:
                writer.writerow(
                    [
                        observation.station_id,
                        observation.timestamp.isoformat(),
                        "" if observation.rainfall_mm is None else observation.rainfall_mm,
                        observation.interval.value,
                        observation.quality_flag.value,
                    ]
                )
    except OSError as exc:
        raise ExportError(f"Cannot write {destination}: {exc}") from exc
    return destination


def default_export_name(prefix: str = "rainfall", when: Optional[_dt.date] = None) -> str:
    """Return a timestamped default file name such as ``rainfall_2026-12-05.csv``."""
    stamp = (when or _dt.date.today()).isoformat()
    return f"{prefix}_{stamp}.csv"


#: Column order of the exported interpolation-series files.
SERIES_COLUMNS: tuple[str, ...] = ("date", "average_mm")


def export_series_to_csv(
    series: "dict[str, Optional[float]]",
    path: Union[str, Path],
    *,
    delimiter: str = ",",
    skipped: Optional["list[str]"] = None,
) -> Path:
    """Write an interpolation series (date → average mm) to a CSV file.

    :param series: Mapping of ISO date string to catchment-average rainfall.
    :param path: Destination file path. Parent directories are created.
    :param delimiter: Field delimiter.
    :param skipped: Optional list of dates that were skipped, written as
        ``#`` comment lines above the header.
    :returns: The resolved destination path.
    :raises ExportError: when the file cannot be written.
    """
    destination = Path(path)
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter=delimiter)
            writer.writerow(SERIES_COLUMNS)
            for date_text in sorted(series):
                value = series[date_text]
                writer.writerow(
                    [date_text, "" if value is None else value]
                )
            for date_text in skipped or []:
                handle.write(f"# skipped: {date_text}\n")
    except OSError as exc:
        raise ExportError(f"Cannot write {destination}: {exc}") from exc
    return destination


def export_series_to_excel(
    series: "dict[str, Optional[float]]",
    path: Union[str, Path],
    *,
    skipped: Optional["list[str]"] = None,
) -> Path:
    """Write an interpolation series (date → average mm) to an Excel file.

    :param series: Mapping of ISO date string to catchment-average rainfall.
    :param path: Destination file path. Parent directories are created.
    :param skipped: Optional list of dates that were skipped, written to a
        second worksheet.
    :returns: The resolved destination path.
    :raises ExportError: when the file cannot be written.
    """
    try:
        from openpyxl import Workbook
    except ImportError as exc:  # pragma: no cover - openpyxl ships with QGIS
        raise ExportError(f"openpyxl is not available: {exc}") from exc

    destination = Path(path)
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "interpolation"
        sheet.append(list(SERIES_COLUMNS))
        for date_text in sorted(series):
            value = series[date_text]
            sheet.append([date_text, value])
        if skipped:
            skip_sheet = workbook.create_sheet("skipped")
            skip_sheet.append(["date"])
            for date_text in skipped:
                skip_sheet.append([date_text])
        workbook.save(str(destination))
    except OSError as exc:
        raise ExportError(f"Cannot write {destination}: {exc}") from exc
    return destination
