"""Repro: voronoi_cells + intersection with the smoke's two-box boundary."""

import datetime as dt

from qgis.core import QgsApplication

QgsApplication.setPrefixPath(r"D:\Program Files\QGIS\apps\qgis", True)
app = QgsApplication([], False)
app.initQgis()

from rainfall_tools.core.rainfall_model import (
    Observation,
    RainfallDataset,
    Station,
)
from rainfall_tools.processing import thiessen
from rainfall_tools.processing.dataset_bridge import station_values_for_date

ds = RainfallDataset()
ds.add_station(Station("S1", "Alpha", 106.8, -6.2))
ds.add_station(Station("S2", "Beta", 106.9, -6.3))
ds.add_observation(Observation("S1", dt.datetime(2024, 1, 1), 10.0))
ds.add_observation(Observation("S2", dt.datetime(2024, 1, 1), 30.0))
ds.add_observation(Observation("S1", dt.datetime(2024, 1, 2), 20.0))

vals = station_values_for_date(ds, dt.date(2024, 1, 1), "EPSG:32748")
print("values:", [(v.station_id, round(v.x, 3), round(v.y, 3)) for v in vals])

cells = thiessen.voronoi_cells(vals)
for s, c in cells:
    print("cell", s.station_id, c.geom_type, f"area={c.area:.1f}", c.bounds)

from shapely import wkt as shapely_wkt

parts = ", ".join(
    "(({0} {1}, {2} {1}, {2} {3}, {0} {3}, {0} {1}))".format(
        v.x - 50.0, v.y - 50.0, v.x + 50.0, v.y + 50.0
    )
    for v in vals
)
boundary = shapely_wkt.loads(f"MULTIPOLYGON ({parts})")
print("boundary:", boundary.geom_type, f"area={boundary.area:.1f}")

for s, c in cells:
    inter = c.intersection(boundary)
    print(
        "clipped", s.station_id, inter.geom_type,
        f"area={inter.area:.1f}", inter.is_empty,
    )

print("DONE")
