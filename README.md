# Rainfall Tools — QGIS Plugin

Download, edit and spatially interpolate rainfall data inside QGIS.

**Status: complete — version 1.0.0.** The plugin loads, the three tabs are
accessible, the data layer is fully implemented and tested, historical rainfall
can be downloaded from the Open-Meteo archive API in the background and
exported to CSV, the Manual Rainfall tab is a fully editable table with station
names, validation indicators, undo, Excel copy/paste, CSV/Excel import with
column mapping, preview and validation, and CSV export, both tabs can plot
their data as a chart, and the Interpolation tab computes catchment average
rainfall with three methods (arithmetic mean, Thiessen polygons, inverse
distance weighting) clipped to a boundary chosen by ticking any subset of the
boundary layer's polygons (the union of the ticked polygons is used, and its
total area is shown), writing GeoPackage and GeoTIFF outputs. The Manual
Rainfall tab can clear the shared repository with one button and draw its
stations on the map. A built-in help dialog covers all three tabs, and the
plugin packages into an installable zip.

## Requirements

- QGIS 4.0 or newer (developed against QGIS 4.2.3, Qt 6.11, Python 3.12)
- `requests` (bundled with QGIS)
- Network access for the Open-Meteo downloader

## Data source and attribution

Historical rainfall is downloaded from
[Open-Meteo](https://open-meteo.com). Open-Meteo data is provided under the
[Attribution 4.0 International licence (CC BY 4.0)](https://open-meteo.com/en/licence);
exports produced by this plugin keep a provenance header naming Open-Meteo
as the source. No API key is required.

## License

This plugin is free software: you can redistribute it and/or modify it under
the terms of the **GNU Affero General Public License, version 3 (AGPL-3.0)**,
as published by the Free Software Foundation. See the [LICENSE](LICENSE) file
or <https://www.gnu.org/licenses/>.

## Installation

Copy the `rainfall_tools` folder into your QGIS profile plugin directory:

```
%APPDATA%\QGIS\QGIS4\profiles\default\python\plugins\rainfall_tools
```

Then enable **Rainfall Tools** in *Plugins → Manage and Install Plugins →
Installed*. A toolbar button and a *Plugins → Rainfall Tools* menu entry appear.

Alternatively, install the packaged zip (see *Packaging* below) through
*Plugins → Manage and Install Plugins → Install from ZIP*.

## What works today

| Area | State |
| --- | --- |
| Plugin loads, toolbar action, dock widget | Working |
| Three tabs (Open-Meteo, Manual Rainfall, Interpolation) | Working |
| Core data model (`Station`, `Observation`, `RainfallDataset`) | Working, 33 tests |
| Repository interface + in-memory implementation | Working, 28 tests |
| Validation rules and reports | Working, 33 tests |
| Wide-format table model with Excel paste | Working, 57 tests |
| Manual Rainfall tab (rows, date columns, CRS, push/pull) | Working |
| Station name column (separate from station ID) | Working |
| Validation indicators (red = bad coordinates, amber = missing) | Working |
| Undo (button + Ctrl+Z, 50 steps) | Working |
| Clear repository button (Manual tab, with confirmation) | Working |
| Clipboard copy/paste (Ctrl+C / Ctrl+V, Excel-compatible) | Working |
| Per-station rainfall editor (Dates… button per row) | Working |
| Open-Meteo archive download (ERA5 / ERA5-Land, daily / hourly / monthly) | Working, 23 tests |
| Monthly interval (maximum daily rainfall per calendar month) | Working |
| Background download task with progress and cancel | Working |
| CSV export with provenance metadata | Working, 14 tests |
| CSV import (comma, semicolon, tab, pipe; UTF-8 / cp1252) | Working, 34 tests |
| Excel import (.xlsx / .xlsm, worksheet selection) | Working |
| Column mapping dialog with header guessing | Working, 21 tests |
| Wide and long format detection and import | Working, 32 tests |
| Import preview, validation summary and skipped-row report | Working |
| Replace and append import modes | Working |
| Default interval selector for imported rows (daily / monthly / hourly) | Working |
| Rainfall chart per station (Open-Meteo and Manual tabs) | Working, 22 tests |
| Interpolation tab (date, boundary, CRS, method, parameters) | Working |
| Boundary = checkbox list of the layer's polygons (any subset or all) | Working |
| Check all / uncheck all buttons for the boundary list | Working |
| Total checked area readout (multipolygon area = sum of parts) | Working |
| Draw Thiessen polygons button (Voronoi cells as a new map layer) | Working |
| Drawn boundary layer = checked features clipped by the Voronoi cells | Working |
| Manual tab "Draw stations" button (one hull polygon around the stations) | Working |
| Drawn Thiessen layers render at 50% opacity by default | Working |
| Output folder box for the drawn Thiessen GeoPackage | Working |
| Arithmetic mean catchment rainfall | Working, 4 tests |
| Thiessen polygons (shapely Voronoi, boundary clipping) | Working, 8 tests |
| Inverse distance weighting (block-wise numpy grid) | Working, 11 tests |
| Dataset bridge (date window, CRS transform, missing handling) | Working, 4 tests |
| Background interpolation task with progress and cancel | Working |
| GeoPackage output (stations + Thiessen cells) | Working |
| GeoTIFF output (IDW grid, nodata −9999) | Working |
| Manual tab "Export CSV…" button (long-format CSV with provenance header) | Working |
| Interpolate all dates (series of catchment averages, one value per date) | Working, 6 tests |
| Series export to CSV / Excel (per-date averages) | Working, 2 tests |
| Series chart dialog (catchment-average line over all dates) | Working |
| Chart "Save image…" button (PNG / JPG export) | Working |
| Help button on the dock + non-modal help dialog | Working |
| *Plugins → Rainfall Tools → Rainfall Tools Help* menu entry | Working |
| Installable zip packaging (`_dev/package.py` → `dist/`) | Working |
| Plugin finalisation (help, docs, packaging) | Working |

## Architecture

```
rainfall_tools/
├── __init__.py              QGIS entry point (classFactory)
├── plugin.py                Toolbar action, menu entry, dock lifecycle
├── metadata.txt             QGIS plugin metadata
├── core/                    No Qt, no QGIS — testable standalone
│   ├── rainfall_model.py    Station, Observation, RainfallDataset
│   ├── rainfall_repository.py  Abstract repository + in-memory implementation
│   ├── validation.py        Validation rules and reports
│   ├── date_utils.py        Date parsing, Excel serials, ranges
│   ├── import_plan.py       Import formats, column mapping, statistics
│   └── coordinate_utils.py  CRS helpers (PyQGIS)
├── gui/                     Qt widgets
│   ├── main_dialog.py       Dock widget hosting the three tabs
│   ├── openmeteo_widget.py  Download form, progress, cancel, CSV export
│   ├── manual_rainfall_widget.py  Table tab
│   ├── import_dialog.py     Import wizard: file, mapping, preview, mode
│   ├── station_rainfall_dialog.py Per-station rainfall editor
│   ├── chart_widget.py      Rainfall chart (matplotlib) and its dialog
│   ├── interpolation_widget.py    Interpolation form (date, boundary, method)
│   ├── table_model.py       QAbstractTableModel, wide format
│   └── widgets.py           Shared CRS / coordinate / timezone widgets
├── processing/              Interpolation kernels and writers
│   ├── interpolation_base.py  StationValue, InterpolationResult, errors
│   ├── arithmetic_mean.py   Unweighted mean of valid stations
│   ├── thiessen.py          Voronoi polygons + area-weighted average
│   ├── idw.py               Block-wise numpy IDW grid
│   ├── dataset_bridge.py    Dataset → station values for a date
│   └── raster_writer.py     GeoPackage / GeoTIFF writers
├── services/                No Qt, no QGIS — testable standalone
│   ├── openmeteo_service.py Open-Meteo archive API client
│   ├── tabular_reader.py    CSV / Excel reader with encoding detection
│   ├── import_service.py    Table to validated dataset conversion
│   └── export_service.py    CSV export
├── tasks/
│   ├── download_task.py     QgsTask wrapper for background downloads
│   └── interpolation_task.py  QgsTask wrapper for background interpolation
├── resources/icon.svg       Toolbar icon
└── tests/                   unittest suites
```

The `core` package deliberately imports nothing from Qt or QGIS (except
`coordinate_utils`, which needs CRS handling), so the data layer can be tested
without a running QGIS application.

### Key design decisions

- **Missing is not zero.** A missing measurement is `None` and is never stored
  as `0.0`. `0.0` is a valid measurement and is preserved through every
  conversion. In the table, a missing cell is tinted amber while a `0.0` cell is
  left plain, so the two are never confused.
- **Undo is a snapshot stack.** Every mutating edit pushes a shallow copy of the
  station list, date list and value map before it changes anything. The stack is
  capped at 50 entries, so memory stays bounded no matter how long a session runs.
- **Column layout is symbolic.** `COL_STATION`, `COL_NAME`, `COL_X`, `COL_Y`,
  `COL_DATES` and `FIRST_DATE_COLUMN` are module constants. Adding the station
  name column shifted every date column by one, so nothing may hardcode an index.
- **Repository pattern.** `RainfallRepository` is an abstract interface with an
  in-memory implementation. A GeoPackage-backed implementation can be added
  later without touching the GUI.
- **Frozen value objects.** `Station` and `Observation` are immutable
  dataclasses, so they are safe to pass between threads.
- **UI built in Python.** No `.ui` files and no `pyuic` build step.
- **Provenance is data.** `RainfallDataset.metadata` and the repository carry the
  API endpoint, model, variable, unit, timezone, date range and download time, so
  exported files can always be traced back to their source.
- **Downloads never block the GUI.** The HTTP request runs inside a `QgsTask` on a
  worker thread. The task only stores its result; the widget reads it from the
  `taskCompleted` signal on the main thread.
- **Retries are bounded and honest.** Connection errors, timeouts and HTTP 5xx are
  retried up to three times with backoff. HTTP 4xx is not retried, because
  repeating the request cannot succeed; the API's `reason` field is surfaced to
  the user instead.
- **Import is planned before it runs.** `core/import_plan.py` holds the Qt-free
  description of an import (format, column mapping, options, statistics). The
  reader and the converter are separate services, so the mapping heuristics and
  the conversion rules are unit tested without a file system or a GUI.
- **Invalid records are never discarded silently.** Every row that cannot be used
  is recorded in `ImportResult.skipped` with a row number and a reason, and the
  dialog warns before importing when rows will be skipped.
- **Encoding and delimiter are detected, not assumed.** CSV files are tried as
  UTF-8 with BOM, UTF-8, Windows-1252 and Latin-1, and the delimiter is chosen by
  scoring column-count consistency. A semicolon-delimited file implies a comma
  decimal separator, which is the common Indonesian and European export shape.
- **Monthly is derived, not requested.** Open-Meteo has no monthly endpoint, so
  the plugin asks for daily data and reduces it client-side. The monthly value is
  the **maximum daily rainfall of the calendar month**, not the monthly total,
  because the maximum is what design storms and IDF analysis need. Days with no
  data are excluded from the maximum; a month with no data at all stays `None`.
- **Months are cut on local dates.** The aggregation runs *before* the UTC
  conversion, so a month boundary follows the requested timezone. Aggregating
  after conversion would push a 1 January 00:00 WIB reading into December.
- **Charts use matplotlib, not Qt Charts.** Qt Charts is not shipped with this
  QGIS build, and matplotlib is already present, so no new dependency is added.
  Missing values are plotted as gaps, never as zero.
- **Interpolation kernels are Qt-free.** `processing/` works on plain
  `StationValue` tuples and floats; only the writers and the task import QGIS.
  The kernels are unit tested against hand-computed cases without a running
  QGIS.
- **Missing rainfall never interpolates.** Stations without a value for the
  selected date are excluded from every method and counted in the report, never
  treated as 0.0. If no station has a value the task fails with
  `InsufficientStationsError`.
- **Everything happens in a projected CRS.** The widget picks the analysis CRS
  (default EPSG:32748); station coordinates and the boundary feature are
  transformed into it before any distance or area is computed, so IDW distances
  and Thiessen areas are in metres, not degrees.
- **Thiessen uses shapely Voronoi with a 100× envelope.** The envelope factor
  keeps outer cells finite; each cell is matched to its seed by minimum distance
  and intersected with the boundary, so cells never extend outside it.
- **IDW is computed block-wise.** The grid is processed in 256-row blocks with
  numpy broadcasting, so a large grid never allocates one distance tensor for
  every cell at once. An exact station hit (distance < 1e-9) returns the station
  value directly instead of dividing by zero. Cells whose centre lies outside
  the selected boundary are masked to nodata, so the GeoTIFF only covers the
  boundary instead of its whole bounding rectangle, and the catchment average
  is the mean of the in-boundary cells only.
- **The boundary is the union of the ticked polygons.** The widget lists every
  feature of the polygon layer as a checkbox (labelled by feature id, or the
  first text field when one exists). Any subset can be ticked; the union of the
  ticked features is transformed into the analysis CRS and passed to the task as
  WKT, so a multipolygon's Thiessen area is the sum of its parts and IDW
  clipping covers every ticked polygon. Thiessen requires at least one ticked
  feature; IDW uses the union to clip the grid extent and mask cells outside
  it. A label under the list shows the total checked area in square map units.
  Broken features no longer vanish silently: each feature is transformed and
  checked individually, and if the union comes out empty the error lists every
  skipped feature id with the reason (no geometry, transform failed, empty
  after transform). If GEOS cannot union the parts, the parts are combined
  sequentially as a fallback.
- **Draw Thiessen polygons is independent of the task.** The button builds raw
  Voronoi cells from the added station coordinates (every station in the
  repository counts; rainfall values and the selected date are not needed),
  adds them to the map as a "Thiessen (Voronoi)" layer, then adds a second
  "Thiessen boundary (clipped)" layer: the checked boundary features
  intersected with the cells, so the pieces reassemble exactly into the
  checked union. At least three stations must be added; fewer shows a
  "not enough stations" notification. The drawn "Thiessen (Voronoi)" layer is
  clipped to a padded box around the stations (half the station spread) so it
  stays at map scale — the raw Voronoi envelope is 100× the spread and would
  render as a continent-sized polygon. When an output folder is given, both
  layers are also written into ``thiessen_voronoi.gpkg`` there (layers
  ``voronoi`` and ``boundary_clipped``). Drawn Thiessen layers render at 50%
  opacity by default so overlapping cells and the basemap stay visible.
- **Manual tab has a "Draw stations" button.** It adds one "Rainfall
  stations" polygon to the map: the hull that connects the outer stations
  station-to-station and envelopes every station in the table, built from
  the stations' X and Y coordinates in the tab's CRS selector (use a
  projected CRS so the polygon has real-world size). At least three
  non-collinear stations are required; fewer shows a notification instead of
  adding a layer.
- **"Interpolate all dates" runs the whole dataset.** Next to "Run
  interpolation" (one date) the Interpolation tab has a series button that
  runs the Thiessen method once per dataset date and collects one
  catchment-average value per date. Dataset interpolation is Thiessen-only:
  selecting another method shows a notification instead of running. The
  result is listed in the result box
  and can be exported with "Export series CSV/Excel…" (CSV or ``.xlsx``,
  columns ``date,average_mm``, missing values blank, skipped dates listed as
  ``# skipped:`` lines / a second worksheet) or plotted with "Chart series…"
  (a catchment-average line over all dates, with its own Save image button).
- **GeoTIFF nodata is −9999.** Cells outside the boundary or with no valid
  stations are written as −9999 with a nodata tag, so QGIS renders them as
  transparent.
- **`writeAsVectorFormatV3` returns a 4-tuple.** In this QGIS build the return
  value is `(WriterError, errorMessage, newFilename, newLayerName)`; comparing
  it directly to `WriterError.NoError` always fails. The writer unpacks it and
  raises with the message only on a real error.

## Running the tests

All tests run inside the QGIS Python environment:

```powershell
_dev\qgis_python.ps1 -Script "_dev\run_tests.py"
```

Individual suites:

```powershell
_dev\qgis_python.ps1 -Script "rainfall_tools\tests\test_openmeteo_service.py"
```

End-to-end checks:

```powershell
_dev\qgis_python.ps1 -Script "_dev\smoke_gui.py"
_dev\qgis_python.ps1 -Script "_dev\verify_plugin_load.py"
_dev\qgis_python.ps1 -Script "_dev\live_download_check.py"   # needs network
```

## Packaging

Build the installable zip:

```powershell
_dev\qgis_python.ps1 -Script "_dev\package.py"
```

This writes `dist/rainfall_tools-<version>.zip` (version read from
`metadata.txt`). The zip contains only the plugin package — `*.py`,
`metadata.txt` and `resources/icon.svg` — with the `tests/` folder and
`__pycache__` directories excluded. Install it through *Plugins → Manage and
Install Plugins → Install from ZIP*.

## Help

The dock has a **Help…** button that opens a non-modal help dialog summarising
the three tabs, the missing-data rule and the default CRS. The same dialog is
available from *Plugins → Rainfall Tools → Rainfall Tools Help*.

## Development notes

- QGIS 4 uses **PyQt6**. All enums are scoped, e.g.
  `Qt.ItemDataRole.DisplayRole`, `Qt.Orientation.Horizontal`.
- `QgsMapCanvas` lives in `qgis.gui`, not `qgis.core`.
- `QgsVectorLayer.updateFields()` must be called after `addAttributes()`.
- The `_dev/qgis_python.ps1` harness loads `qgis-bin.env` and strips empty
  `PATH` entries, which otherwise break `os.add_dll_directory` on Windows.
- Test modules that import plugin code must add the *plugin parent* folder to
  `sys.path` and import through the `rainfall_tools` package, because the plugin
  uses relative imports internally.
- Never call `dialog.exec()` in a headless test: the modal loop blocks forever
  with no user to dismiss it.
- `ImportDialog` exposes test helpers (`load_path`, `set_mapping`, `set_format`,
  `set_date_columns`, `preview_row_count`, `summary_text`) so the whole import
  workflow can be driven without a file dialog or a modal loop.

## Open-Meteo notes

- Endpoint: `https://archive-api.open-meteo.com/v1/archive`.
- Daily requests use `daily=precipitation_sum`; hourly requests use
  `hourly=precipitation`.
- There is **no** `monthly` parameter. A monthly request is sent as a daily
  request and aggregated by the plugin (see the design notes above).
- `models=era5` covers 1940 onwards; `models=era5_land` covers 1950 onwards.
- The API returns timestamps in the requested timezone. They are converted to UTC
  using the response's `utc_offset_seconds` before being stored.
- A `timezone` parameter is required for daily requests.
- The API itself warns that summing precipitation to monthly totals can differ
  slightly from the reported total. Taking the maximum daily value avoids that
  class of inconsistency entirely.
