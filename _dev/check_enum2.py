"""Check QgsGeometry.transform return value in QGIS 4."""
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
)

source = QgsCoordinateReferenceSystem("EPSG:4326")
target = QgsCoordinateReferenceSystem("EPSG:32748")
transform = QgsCoordinateTransform(
    source, target, QgsProject.instance().transformContext()
)
geometry = QgsGeometry.fromPointXY(QgsPointXY(106.8, -6.2))
result = geometry.transform(transform)
print("result:", repr(result))
print("bool:", bool(result))
print("type:", type(result))
print("wkt:", geometry.asWkt()[:60])
