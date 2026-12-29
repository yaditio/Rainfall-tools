"""Check enum compatibility in QGIS 4."""
from qgis.core import Qgis, QgsMapLayerProxyModel

print("has GeometryResult:", hasattr(Qgis, "GeometryResult"))
try:
    print("Success value:", Qgis.GeometryResult.Success)
except AttributeError as error:
    print("no Success member:", error)
if hasattr(Qgis, "GeometryResult"):
    print("geometry members:", [m for m in dir(Qgis.GeometryResult) if not m.startswith("_")])
print("proxy Filter:", getattr(QgsMapLayerProxyModel, "Filter", None))
print("proxy PolygonLayer direct:", getattr(QgsMapLayerProxyModel, "PolygonLayer", None))
print("proxy PolygonLayer nested:", getattr(getattr(QgsMapLayerProxyModel, "Filter", None), "PolygonLayer", None))
