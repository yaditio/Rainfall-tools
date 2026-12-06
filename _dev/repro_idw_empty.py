"""Repro: IDW raster empty after boundary masking?

Scenario A (control): projected CRS EPSG:32748, boundary 0..44 x, cell 10.
Scenario B: geographic CRS EPSG:4326, Jakarta stations, default cell 100
    (map units = degrees there) -> suspect every cell centre falls outside
    the boundary and the whole raster becomes nodata.
"""

import datetime as dt
import os
import tempfile

from osgeo import gdal
from shapely.geometry import box

from rainfall_tools.core.rainfall_model import Observation, RainfallDataset, Station
from rainfall_tools.tasks.interpolation_task import InterpolationTask


def build_dataset(authid):
    dataset = RainfallDataset()
    coords = [(106.80, -6.20), (106.90, -6.30), (106.75, -6.35)]
    if authid == "EPSG:32748":
        coords = [(25.0, 50.0), (75.0, 50.0)]
    for index, (x, y) in enumerate(coords):
        station = Station(f"S{index}", f"Station {index}", x, y, crs_authid=authid)
        dataset.add_station(station)
        dataset.add_observation(
            Observation(f"S{index}", dt.datetime(2024, 1, 1), 10.0 + index)
        )
    return dataset


def report(tag, authid, boundary, cell_size):
    dataset = build_dataset(authid)
    with tempfile.TemporaryDirectory() as tmp:
        tif = os.path.join(tmp, "idw.tif")
        task = InterpolationTask(
            dataset,
            dt.date(2024, 1, 1),
            "idw",
            authid,
            boundary.wkt,
            cell_size=cell_size,
            raster_path=tif,
        )
        ok = task.run()
        print(f"[{tag}] run={ok} error={task.error}")
        if not ok:
            return
        raster = gdal.Open(tif)
        band = raster.GetRasterBand(1)
        array = band.ReadAsArray()
        nodata = band.GetNoDataValue()
        valid = array[array != nodata]
        print(
            f"[{tag}] shape={array.shape} nodata={nodata} "
            f"valid_cells={valid.size} "
            f"min={valid.min() if valid.size else None} "
            f"max={valid.max() if valid.size else None} "
            f"avg={task.result.value_mm}"
        )
        raster = None


report("A projected", "EPSG:32748", box(0.0, 0.0, 44.0, 100.0), 10.0)
report(
    "B geographic",
    "EPSG:4326",
    box(106.70, -6.40, 106.95, -6.15),
    100.0,
)
report(
    "C geographic small cell",
    "EPSG:4326",
    box(106.70, -6.40, 106.95, -6.15),
    0.01,
)
