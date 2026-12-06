"""Writers for interpolation outputs: GeoPackage layers and GeoTIFF rasters.

All functions take plain data (coordinates, values, paths) plus CRS authority
ids, so they can be exercised without a live map canvas. A
:class:`QgsCoordinateTransformContext` may be supplied by the caller; tests pass
a default-constructed one.
"""

from __future__ import annotations

import json
import os
from typing import Optional, Sequence

import numpy as np
from osgeo import gdal, osr
from qgis.core import (
    QgsCoordinateTransformContext,
    QgsFeature,
    QgsField,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QMetaType

from .interpolation_base import StationValue

#: WKB type name for the polygon layer written by :func:`write_thiessen_layer`.
#: MultiPolygon is used so cells clipped against a multipolygon boundary fit;
#: single polygons are accepted by a MultiPolygon layer as well.
POLYGON_WKB = "MultiPolygon"
#: WKB type name for point layers written by :func:`write_station_layer`.
POINT_WKB = "Point"


def write_station_layer(
    path: str,
    stations: Sequence[StationValue],
    crs_authid: str,
    *,
    metadata: Optional[dict] = None,
    context: Optional[QgsCoordinateTransformContext] = None,
) -> str:
    """Write the station points to a GeoPackage point layer.

    :param path: Target ``.gpkg`` path (overwritten).
    :param stations: Stations in ``crs_authid`` coordinates.
    :param crs_authid: CRS of the station coordinates.
    :param metadata: Optional provenance written to the layer's ``metadata``
        field as JSON text.
    :param context: Optional transform context.
    :returns: The layer name written into the GeoPackage.
    """
    layer = QgsVectorLayer(f"{POINT_WKB}?crs={crs_authid}", "stations", "memory")
    provider = layer.dataProvider()
    provider.addAttributes(
        [
            QgsField("station_id", QMetaType.Type.QString),
            QgsField("station_name", QMetaType.Type.QString),
            QgsField("rainfall_mm", QMetaType.Type.Double),
            QgsField("metadata", QMetaType.Type.QString),
        ]
    )
    layer.updateFields()

    features = []
    for station in stations:
        record = QgsFeature(layer.fields())
        record.setGeometry(
            QgsGeometry.fromPointXY(QgsPointXY(station.x, station.y))
        )
        record.setAttribute("station_id", station.station_id)
        record.setAttribute("station_name", station.station_name)
        if station.rainfall_mm is None:
            record.setAttribute("rainfall_mm", None)
        else:
            record.setAttribute("rainfall_mm", float(station.rainfall_mm))
        record.setAttribute(
            "metadata", json.dumps(metadata or {}, default=str)
        )
        features.append(record)
    provider.addFeatures(features)

    return _save_layer(layer, path, "stations", crs_authid, context)


def write_thiessen_layer(
    path: str,
    cells: Sequence[tuple[StationValue, object]],
    crs_authid: str,
    *,
    layer_name: str = "thiessen",
    context: Optional[QgsCoordinateTransformContext] = None,
) -> str:
    """Write clipped Thiessen cells to a GeoPackage polygon layer.

    :param path: Target ``.gpkg`` path (overwritten).
    :param cells: ``(station, shapely_polygon)`` pairs from
        :func:`rainfall_tools.processing.thiessen.thiessen_polygons`.
    :param crs_authid: CRS of the polygon coordinates.
    :param layer_name: Name of the layer written into the GeoPackage.
    :param context: Optional transform context.
    :returns: The layer name written into the GeoPackage.
    """
    layer = QgsVectorLayer(
        f"{POLYGON_WKB}?crs={crs_authid}", layer_name, "memory"
    )
    provider = layer.dataProvider()
    provider.addAttributes(
        [
            QgsField("station_id", QMetaType.Type.QString),
            QgsField("station_name", QMetaType.Type.QString),
            QgsField("rainfall_mm", QMetaType.Type.Double),
            QgsField("area", QMetaType.Type.Double),
        ]
    )
    layer.updateFields()

    features = []
    for station, polygon in cells:
        record = QgsFeature(layer.fields())
        if polygon is None or polygon.is_empty:
            continue
        record.setGeometry(_shapely_to_qgis(polygon))
        record.setAttribute("station_id", station.station_id)
        record.setAttribute("station_name", station.station_name)
        if station.rainfall_mm is None:
            record.setAttribute("rainfall_mm", None)
        else:
            record.setAttribute("rainfall_mm", float(station.rainfall_mm))
        record.setAttribute("area", float(polygon.area))
        features.append(record)
    provider.addFeatures(features)

    return _save_layer(layer, path, layer_name, crs_authid, context)


def thiessen_map_layer(
    name: str,
    cells: Sequence[tuple[StationValue, object]],
    crs_authid: str,
    *,
    opacity: float = 0.5,
) -> QgsVectorLayer:
    """Build an in-memory polygon layer from Thiessen cells (not saved).

    :param name: Layer name shown in the QGIS legend.
    :param cells: ``(station, shapely_polygon)`` pairs; empty polygons are
        skipped.
    :param crs_authid: CRS of the polygon coordinates.
    :param opacity: Layer opacity in ``[0, 1]``; the default ``0.5`` renders
        drawn Thiessen polygons 50% transparent so the map underneath stays
        visible.
    :returns: A memory layer ready for :meth:`QgsProject.addMapLayer`.
    """
    layer = QgsVectorLayer(f"{POLYGON_WKB}?crs={crs_authid}", name, "memory")
    provider = layer.dataProvider()
    provider.addAttributes(
        [
            QgsField("station_id", QMetaType.Type.QString),
            QgsField("station_name", QMetaType.Type.QString),
            QgsField("rainfall_mm", QMetaType.Type.Double),
            QgsField("area", QMetaType.Type.Double),
        ]
    )
    layer.updateFields()

    features = []
    for station, polygon in cells:
        if polygon is None or polygon.is_empty:
            continue
        record = QgsFeature(layer.fields())
        record.setGeometry(_shapely_to_qgis(polygon))
        record.setAttribute("station_id", station.station_id)
        record.setAttribute("station_name", station.station_name)
        if station.rainfall_mm is None:
            record.setAttribute("rainfall_mm", None)
        else:
            record.setAttribute("rainfall_mm", float(station.rainfall_mm))
        record.setAttribute("area", float(polygon.area))
        features.append(record)
    provider.addFeatures(features)
    layer.setOpacity(opacity)
    return layer


def station_map_layer(
    name: str,
    stations: Sequence[StationValue],
    crs_authid: str,
) -> QgsVectorLayer:
    """Build an in-memory point layer from station coordinates (not saved).

    :param name: Layer name shown in the QGIS legend.
    :param stations: Stations in ``crs_authid`` coordinates.
    :param crs_authid: CRS of the station coordinates.
    :returns: A memory layer ready for :meth:`QgsProject.addMapLayer`.
    """
    layer = QgsVectorLayer(f"{POINT_WKB}?crs={crs_authid}", name, "memory")
    provider = layer.dataProvider()
    provider.addAttributes(
        [
            QgsField("station_id", QMetaType.Type.QString),
            QgsField("station_name", QMetaType.Type.QString),
            QgsField("rainfall_mm", QMetaType.Type.Double),
        ]
    )
    layer.updateFields()

    features = []
    for station in stations:
        record = QgsFeature(layer.fields())
        record.setGeometry(
            QgsGeometry.fromPointXY(QgsPointXY(station.x, station.y))
        )
        record.setAttribute("station_id", station.station_id)
        record.setAttribute("station_name", station.station_name)
        if station.rainfall_mm is None:
            record.setAttribute("rainfall_mm", None)
        else:
            record.setAttribute("rainfall_mm", float(station.rainfall_mm))
        features.append(record)
    provider.addFeatures(features)
    return layer


def station_hull_map_layer(
    name: str,
    stations: Sequence[StationValue],
    crs_authid: str,
) -> QgsVectorLayer:
    """Build an in-memory polygon layer: the hull around all stations.

    The polygon connects the outer stations station-to-station (their convex
    hull), so it envelopes every station. Coordinates must already be in a
    projected CRS for the shape to have real-world size.

    :param name: Layer name shown in the QGIS legend.
    :param stations: Stations in ``crs_authid`` coordinates.
    :param crs_authid: CRS of the station coordinates.
    :returns: A memory layer ready for :meth:`QgsProject.addMapLayer`.
    :raises ValueError: if fewer than three stations are given, or all of
        them lie on one straight line (no polygon is possible).
    """
    from shapely.geometry import MultiPoint

    hull = MultiPoint(
        [(float(station.x), float(station.y)) for station in stations]
    ).convex_hull
    if hull.geom_type != "Polygon":
        raise ValueError(
            "Drawing the station hull needs at least three stations that do "
            "not all lie on one straight line."
        )
    layer = QgsVectorLayer(f"{POLYGON_WKB}?crs={crs_authid}", name, "memory")
    provider = layer.dataProvider()
    provider.addAttributes([QgsField("station_count", QMetaType.Type.Int)])
    layer.updateFields()
    record = QgsFeature(layer.fields())
    record.setGeometry(_shapely_to_qgis(hull))
    record.setAttribute("station_count", len(stations))
    provider.addFeature(record)
    return layer


def _shapely_to_qgis(geometry) -> QgsGeometry:
    """Convert a shapely polygon or multipolygon to a :class:`QgsGeometry`."""
    polygons = (
        list(geometry.geoms)
        if geometry.geom_type == "MultiPolygon"
        else [geometry]
    )
    parts = []
    for polygon in polygons:
        rings = [
            [QgsPointXY(float(x), float(y)) for x, y in polygon.exterior.coords]
        ]
        for interior in polygon.interiors:
            rings.append(
                [QgsPointXY(float(x), float(y)) for x, y in interior.coords]
            )
        parts.append(rings)

    if len(parts) == 1:
        return QgsGeometry.fromPolygonXY(parts[0])
    return QgsGeometry.fromMultiPolygonXY(parts)


def _save_layer(
    layer: QgsVectorLayer,
    path: str,
    layer_name: str,
    crs_authid: str,
    context: Optional[QgsCoordinateTransformContext],
) -> str:
    """Write a memory layer to a GeoPackage and return the layer name."""
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GPKG"
    options.layerName = layer_name
    options.fileEncoding = "UTF-8"
    options.overwrite = True
    if os.path.exists(path):
        options.actionOnExistingFile = (
            QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
        )
    else:
        options.actionOnExistingFile = (
            QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile
        )

    error, message, _filename, _layername = (
        QgsVectorFileWriter.writeAsVectorFormatV3(
            layer, path, context or QgsProject.instance().transformContext(), options
        )
    )
    if error != QgsVectorFileWriter.WriterError.NoError:
        raise RuntimeError(f"Failed to write {path}: {error} {message}")
    return layer_name


def write_idw_raster(
    path: str,
    grid,
    min_x: float,
    max_y: float,
    cell_size: float,
    crs_authid: str,
    *,
    nodata: float = -9999.0,
) -> None:
    """Write an IDW grid to a GeoTIFF.

    :param path: Target ``.tif`` path (overwritten).
    :param grid: 2-D :class:`numpy.ndarray` from
        :func:`rainfall_tools.processing.idw.idw_grid`; ``np.nan`` becomes
        ``nodata``.
    :param min_x: Western edge of the raster.
    :param max_y: Northern edge of the raster.
    :param cell_size: Cell size in CRS units.
    :param crs_authid: CRS of the raster coordinates.
    :param nodata: Value written for missing cells.
    """
    rows, cols = grid.shape
    driver = gdal.GetDriverByName("GTiff")
    dataset = driver.Create(path, cols, rows, 1, gdal.GDT_Float64)
    if dataset is None:
        raise RuntimeError(f"Failed to create raster {path!r}")
    try:
        dataset.SetGeoTransform((min_x, cell_size, 0.0, max_y, 0.0, -cell_size))
        spatial_ref = osr.SpatialReference()
        spatial_ref.ImportFromEPSG(int(crs_authid.split(":")[1]))
        dataset.SetProjection(spatial_ref.ExportToWkt())

        band = dataset.GetRasterBand(1)
        filled = np.where(np.isnan(grid), nodata, grid)
        band.WriteArray(filled)
        band.SetNoDataValue(float(nodata))
        band.FlushCache()
    finally:
        dataset = None
