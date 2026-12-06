"""Repro: boundary union transform (bug 1) + drawn cell size (bug 2)."""

import datetime as dt

from qgis.core import (
    QgsApplication,
    QgsCoordinateTransform,
    QgsFeature,
    QgsGeometry,
    QgsProject,
    QgsVectorLayer,
)

QgsApplication.setPrefixPath(r"D:\Program Files\QGIS\apps\qgis", True)
app = QgsApplication([], False)
app.initQgis()

from rainfall_tools.core.rainfall_model import RainfallDataset, Station
from rainfall_tools.processing import thiessen
from rainfall_tools.processing.dataset_bridge import station_points


def make_layer(crs, wkts):
    layer = QgsVectorLayer(
        f"Polygon?crs={crs}&field=name:string", "b", "memory"
    )
    for wkt in wkts:
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        layer.dataProvider().addFeature(f)
    layer.updateExtents()
    return layer


def checked_union(layer, ids, analysis_authid):
    """Mirror of InterpolationWidget._checked_union."""
    transform = None
    if layer.crs().authid() != analysis_authid:
        transform = QgsCoordinateTransform(
            layer.crs(),
            QgsCoordinateReferenceSystem(analysis_authid),
            QgsProject.instance().transformContext(),
        )
    parts = []
    for fid in ids:
        feature = layer.getFeature(fid)
        print(f"  fid={fid} valid={feature.isValid()} "
              f"null={feature.geometry().isNull()}")
        if not feature.isValid() or feature.geometry().isNull():
            continue
        geometry = QgsGeometry(feature.geometry())
        if transform is not None:
            result = geometry.transform(transform)
            print(f"    transform -> {result} empty={geometry.isEmpty()} "
                  f"null={geometry.isNull()}")
        parts.append(geometry)
    if not parts:
        return None
    union = QgsGeometry.unaryUnion(parts)
    print(f"  union empty={union.isEmpty()} area={union.area():.4f}")
    return union


from qgis.core import QgsCoordinateReferenceSystem

print("A) EPSG:4326 Jakarta box -> union in EPSG:32748")
layer_a = make_layer(
    "EPSG:4326",
    ["POLYGON ((106.7 -6.3, 106.9 -6.3, 106.9 -6.1, 106.7 -6.1, 106.7 -6.3))"],
)
QgsProject.instance().addMapLayer(layer_a)
checked_union(layer_a, [1], "EPSG:32748")

print("B) EPSG:4326 world-spanning polygon -> union in EPSG:32748")
layer_b = make_layer(
    "EPSG:4326",
    [
        "POLYGON ((-170 -50, 170 -50, 170 50, -170 50, -170 -50))",
        "POLYGON ((106.7 -6.3, 106.9 -6.3, 106.9 -6.1, 106.7 -6.1, 106.7 -6.3))",
    ],
)
QgsProject.instance().addMapLayer(layer_b)
checked_union(layer_b, [1, 2], "EPSG:32748")

print("C) drawn cell size, analysis EPSG:32748 (current behaviour)")
ds = RainfallDataset()
ds.add_station(Station("S1", "Alpha", 106.8, -6.2))
ds.add_station(Station("S2", "Beta", 106.9, -6.3))
ds.add_station(Station("S3", "Gamma", 106.75, -6.35))
values = station_points(ds, "EPSG:32748")
cells = thiessen.voronoi_cells(values)
for s, c in cells:
    print(f"  cell {s.station_id} area={c.area:.3e} bounds={c.bounds}")

print("DONE")
