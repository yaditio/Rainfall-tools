"""Verify GeometryOperationResult import path."""
from qgis.core import GeometryOperationResult

print("ok:", GeometryOperationResult.Success, int(GeometryOperationResult.Success))
