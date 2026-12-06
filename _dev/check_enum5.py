"""Verify Qgis.GeometryOperationResult.Success comparison works."""
from qgis.core import Qgis

print("Success:", Qgis.GeometryOperationResult.Success)
print("int:", int(Qgis.GeometryOperationResult.Success))
