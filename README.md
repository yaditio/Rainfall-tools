# Rainfall Tools — QGIS Plugin

Download, edit and spatially interpolate rainfall data inside QGIS.

The plugin loads, the four tabs are accessible, the data layer is fully implemented and tested, historical rainfall can be downloaded from the Open-Meteo archive API in the background and exported to CSV, the Meteostat tab downloads station observations by country, city and weather station, the Manual Rainfall tab is a fully editable table with station names, validation indicators, undo, Excel copy/paste, CSV/Excel import with column mapping, preview and validation, and CSV export, both download tabs and the Manual Rainfall tab can plot their data as a chart, and the Interpolation tab computes catchment average rainfall with three methods (arithmetic mean, Thiessen polygons, inverse distance weighting) clipped to a boundary chosen by ticking any subset of the boundary layer's polygons (the union of the ticked polygons is used, and its total area is shown), writing GeoPackage and GeoTIFF outputs. The Manual Rainfall tab can clear the shared repository with one button and draw its stations on the map. A built-in help dialog covers all tabs, and the plugin packages into an installable zip.

## Requirements

- QGIS 4.0 or newer (developed against QGIS 4.2.3, Qt 6.11, Python 3.12)
- `requests` (bundled with QGIS)
- Network access for the Open-Meteo and Meteostat downloaders

## Data sources and attribution

Historical rainfall is downloaded from
[Open-Meteo](https://open-meteo.com). Open-Meteo data is provided under the
[Attribution 4.0 International licence (CC BY 4.0)](https://open-meteo.com/en/licence);
exports produced by this plugin keep a provenance header naming Open-Meteo
as the source. No API key is required.

The Meteostat tab downloads station observations from
[Meteostat](https://meteostat.net) (bulk data served from
<https://data.meteostat.net>). Meteostat data is provided under the
[Attribution 4.0 International licence (CC BY 4.0)](https://meteostat.net/terms/license);
exports produced by this plugin keep a provenance header naming Meteostat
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
│   ├── main_dialog.py       Dock widget hosting the four tabs
│   ├── openmeteo_widget.py  Download form, progress, cancel, CSV export
│   ├── meteostat_widget.py  Country/city/station download form, CSV/Excel export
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
│   ├── meteostat_service.py Meteostat bulk client (stations, daily data)
│   ├── geonames.py          Country and city catalog (GeoNames dump)
│   ├── tabular_reader.py    CSV / Excel reader with encoding detection
│   ├── import_service.py    Table to validated dataset conversion
│   └── export_service.py    CSV export
├── tasks/
│   ├── download_task.py     QgsTask wrapper for background downloads
│   ├── meteostat_task.py    QgsTask wrappers for station lookup and download
│   └── interpolation_task.py  QgsTask wrapper for background interpolation
├── resources/icon.svg       Toolbar icon
└── tests/                   unittest suites
```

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

## Meteostat notes

- The tab works in three steps: pick a country, pick a city, pick a weather
  station, then set a date range and download.
- The country and city lists come from the GeoNames `countries.txt` and
  `cities500.txt` dumps, downloaded once and cached in the system temporary
  directory.
- The station list comes from the Meteostat bulk station database
  (`stations.db`, about 66 MB), also downloaded once and cached. The list is
  filtered to the selected city's region; when the region has no stations,
  every station of the country is listed instead, because GeoNames and
  Meteostat do not always use the same region codes.
- Daily observations are fetched per station and year from
  `https://data.meteostat.net/daily/{year}/{station_id}.csv.gz` and converted
  to the same dataset format as Open-Meteo, so downloads land in the shared
  repository and load in the Manual Rainfall tab.
- Downloads can be exported to CSV or Excel next to the download button.
