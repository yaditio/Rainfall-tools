"""Find the transform result enum location in this QGIS build."""
import qgis.core
import qgis

candidates = [
    name
    for name in dir(qgis.core)
    if "Geometry" in name and ("Result" in name or "Operation" in name)
]
print("qgis.core candidates:", candidates)

from qgis.core import QgsGeometry

geometry = QgsGeometry()
result = geometry.transform
print("method doc:", QgsGeometry.transform.__doc__)
