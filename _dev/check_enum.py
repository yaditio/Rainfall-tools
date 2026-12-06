"""Check Qgis.GeometryResult availability in QGIS 4."""
from qgis.core import Qgis

print("has GeometryResult:", hasattr(Qgis, "GeometryResult"))
try:
    print("Success value:", Qgis.GeometryResult.Success)
except AttributeError as error:
    print("no Success member:", error)
print("members:", [m for m in dir(Qgis.GeometryResult) if not m.startswith("_")])
