"""Bridge between the rainfall dataset and the interpolation kernels.

Transforms station coordinates into the analysis CRS and extracts one date's
values. Qt-free except for the CRS transform, which uses
:mod:`rainfall_tools.core.coordinate_utils`.
"""

from __future__ import annotations

import datetime as _dt

from ..core.coordinate_utils import transform_point
from ..core.rainfall_model import RainfallDataset
from .interpolation_base import InsufficientStationsError, StationValue


def station_values_for_date(
    dataset: RainfallDataset,
    date: _dt.date,
    target_authid: str,
    context=None,
) -> list[StationValue]:
    """Collect one date's station values in the analysis CRS.

    :param dataset: The dataset to read.
    :param date: Calendar date whose observations are used. A station
        contributes at most one value; the first observation on that date wins.
    :param target_authid: Analysis CRS authority id (should be projected).
    :param context: Optional transform context for :func:`transform_point`.
    :returns: One :class:`StationValue` per station that has an observation on
        ``date``. Stations without an observation are omitted entirely.
    :raises InsufficientStationsError: if no station has an observation.
    """
    start = _dt.datetime(date.year, date.month, date.day, tzinfo=_dt.timezone.utc)
    end = start + _dt.timedelta(days=1)

    values: list[StationValue] = []
    for station in dataset.stations.values():
        observation = next(
            (
                o
                for o in dataset.observations_for(station.station_id)
                if start <= o.timestamp < end
            ),
            None,
        )
        if observation is None:
            continue
        x, y = transform_point(
            station.x, station.y, station.crs_authid, target_authid, context
        )
        values.append(
            StationValue(
                station_id=station.station_id,
                station_name=station.station_name,
                x=x,
                y=y,
                rainfall_mm=observation.rainfall_mm,
            )
        )

    if not values:
        raise InsufficientStationsError(
            f"No station has an observation on {date.isoformat()}"
        )
    return values


def station_points(
    dataset: RainfallDataset,
    target_authid: str,
    context=None,
) -> list[StationValue]:
    """Collect every added station's location in the analysis CRS.

    Unlike :func:`station_values_for_date` this ignores observations
    entirely: the draw-Thiessen feature only needs the station coordinates.
    ``rainfall_mm`` is ``None`` for every returned value.

    :param dataset: The dataset to read.
    :param target_authid: Analysis CRS authority id (should be projected).
    :param context: Optional transform context for :func:`transform_point`.
    :returns: One :class:`StationValue` per added station, in station order.
    """
    values: list[StationValue] = []
    for station in dataset.stations.values():
        x, y = transform_point(
            station.x, station.y, station.crs_authid, target_authid, context
        )
        values.append(
            StationValue(
                station_id=station.station_id,
                station_name=station.station_name,
                x=x,
                y=y,
                rainfall_mm=None,
            )
        )
    return values


def available_dates(dataset: RainfallDataset) -> list[_dt.date]:
    """Return the sorted distinct observation dates in the dataset."""
    return sorted({o.timestamp.date() for o in dataset.observations})


def station_series(
    dataset: RainfallDataset,
    target_authid: str,
    context=None,
) -> dict[str, list[StationValue]]:
    """Collect every station's full observation series in the analysis CRS.

    Unlike :func:`station_values_for_date` this returns *all* dates at once,
    one entry per date that has at least one observation. Used by the
    whole-dataset interpolation, which runs the selected method once per date.

    :param dataset: The dataset to read.
    :param target_authid: Analysis CRS authority id (should be projected).
    :param context: Optional transform context for :func:`transform_point`.
    :returns: Mapping of ISO date string to that date's station values, in
        :func:`available_dates` order. Dates with no observation are absent.
    """
    by_date: dict[_dt.date, list[StationValue]] = {}
    for station in dataset.stations.values():
        x, y = transform_point(
            station.x, station.y, station.crs_authid, target_authid, context
        )
        for observation in dataset.observations_for(station.station_id):
            if observation.rainfall_mm is None:
                continue
            by_date.setdefault(observation.timestamp.date(), []).append(
                StationValue(
                    station_id=station.station_id,
                    station_name=station.station_name,
                    x=x,
                    y=y,
                    rainfall_mm=observation.rainfall_mm,
                )
            )
    return {
        date.isoformat(): by_date[date] for date in sorted(by_date)
    }
