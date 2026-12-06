"""Rainfall repository: storage-independent data access.

The repository is the single source of truth for stations and observations. The
interface is intentionally narrow so that the in-memory implementation can later
be swapped for a SQLite or GeoPackage backed implementation without touching the
GUI or the interpolation code.
"""

from __future__ import annotations

import datetime as _dt
from abc import ABC, abstractmethod
from typing import Any, Iterable, Mapping, Optional

from .rainfall_model import (
    DuplicateStationError,
    Observation,
    RainfallDataset,
    Station,
    UnknownStationError,
    ValidationError,
)


class RainfallRepository(ABC):
    """Abstract storage interface for rainfall data.

    Implementations must guarantee:

    * Station identifiers are unique.
    * An observation always references an existing station.
    * At most one observation exists per ``(station_id, timestamp)`` pair.
    * Rainfall values are in millimetres and missing values are ``None``.
    """

    # -- stations ---------------------------------------------------------

    @abstractmethod
    def add_station(self, station: Station, *, replace: bool = False) -> None:
        """Add a station.

        :param station: Station to add.
        :param replace: When ``True`` an existing station with the same
            identifier is overwritten. When ``False`` a duplicate raises
            :class:`DuplicateStationError`.
        """

    @abstractmethod
    def get_station(self, station_id: str) -> Optional[Station]:
        """Return a station by identifier, or ``None`` if absent."""

    @abstractmethod
    def stations(self) -> list[Station]:
        """Return all stations in insertion order."""

    @abstractmethod
    def remove_station(self, station_id: str) -> bool:
        """Remove a station and all of its observations.

        :returns: ``True`` if the station existed.
        """

    # -- observations -----------------------------------------------------

    @abstractmethod
    def add_observation(self, observation: Observation, *, replace: bool = False) -> None:
        """Add an observation.

        :param observation: Observation to add.
        :param replace: When ``True`` an existing observation for the same
            station and timestamp is overwritten. When ``False`` a duplicate
            raises :class:`ValidationError`.
        :raises UnknownStationError: if the station does not exist.
        """

    @abstractmethod
    def observations(
        self,
        station_id: Optional[str] = None,
        start: Optional[_dt.datetime] = None,
        end: Optional[_dt.datetime] = None,
    ) -> list[Observation]:
        """Return observations, optionally filtered.

        :param station_id: Restrict to one station.
        :param start: Inclusive lower bound on timestamp.
        :param end: Inclusive upper bound on timestamp.
        """

    @abstractmethod
    def remove_observations(self, station_id: str) -> int:
        """Remove all observations for a station.

        :returns: Number of observations removed.
        """

    # -- dataset level ----------------------------------------------------

    @abstractmethod
    def clear(self) -> None:
        """Remove all stations and observations."""

    @abstractmethod
    def replace_all(self, dataset: RainfallDataset) -> None:
        """Replace the entire contents with ``dataset``."""

    @abstractmethod
    def append_dataset(self, dataset: RainfallDataset) -> None:
        """Append ``dataset`` to the existing contents.

        Stations with an existing identifier are merged: coordinates must agree,
        otherwise :class:`ValidationError` is raised. Observations that already
        exist for the same station and timestamp are skipped.
        """

    @abstractmethod
    def to_dataset(self) -> RainfallDataset:
        """Return a snapshot of the current contents as a dataset."""

    # -- metadata ---------------------------------------------------------

    @abstractmethod
    def metadata(self) -> dict[str, Any]:
        """Return the provenance metadata attached to the stored data."""

    @abstractmethod
    def update_metadata(self, values: Mapping[str, Any]) -> None:
        """Merge ``values`` into the provenance metadata."""

    # -- convenience ------------------------------------------------------

    def station_count(self) -> int:
        """Return the number of stations."""
        return len(self.stations())

    def observation_count(self) -> int:
        """Return the number of observations."""
        return len(self.observations())

    def is_empty(self) -> bool:
        """``True`` when the repository holds no data."""
        return self.station_count() == 0 and self.observation_count() == 0


class InMemoryRainfallRepository(RainfallRepository):
    """In-memory implementation of :class:`RainfallRepository`.

    Observations are stored in a dictionary keyed by ``(station_id, timestamp)``
    which gives O(1) duplicate detection while preserving insertion order.
    """

    def __init__(self) -> None:
        self._stations: dict[str, Station] = {}
        self._observations: dict[tuple[str, _dt.datetime], Observation] = {}
        self._metadata: dict[str, Any] = {}

    # -- stations ---------------------------------------------------------

    def add_station(self, station: Station, *, replace: bool = False) -> None:
        if not isinstance(station, Station):
            raise ValidationError("add_station expects a Station instance")
        if station.station_id in self._stations and not replace:
            raise DuplicateStationError(
                f"Station {station.station_id!r} already exists"
            )
        self._stations[station.station_id] = station

    def get_station(self, station_id: str) -> Optional[Station]:
        return self._stations.get(str(station_id).strip())

    def stations(self) -> list[Station]:
        return list(self._stations.values())

    def remove_station(self, station_id: str) -> bool:
        key = str(station_id).strip()
        if key not in self._stations:
            return False
        del self._stations[key]
        for obs_key in [k for k in self._observations if k[0] == key]:
            del self._observations[obs_key]
        return True

    # -- observations -----------------------------------------------------

    def add_observation(self, observation: Observation, *, replace: bool = False) -> None:
        if not isinstance(observation, Observation):
            raise ValidationError("add_observation expects an Observation instance")
        if observation.station_id not in self._stations:
            raise UnknownStationError(
                f"Observation references unknown station {observation.station_id!r}"
            )
        if observation.key in self._observations and not replace:
            raise ValidationError(
                "Duplicate observation for station "
                f"{observation.station_id!r} at {observation.timestamp.isoformat()}"
            )
        self._observations[observation.key] = observation

    def observations(
        self,
        station_id: Optional[str] = None,
        start: Optional[_dt.datetime] = None,
        end: Optional[_dt.datetime] = None,
    ) -> list[Observation]:
        result = list(self._observations.values())
        if station_id is not None:
            key = str(station_id).strip()
            result = [o for o in result if o.station_id == key]
        if start is not None:
            result = [o for o in result if o.timestamp >= start]
        if end is not None:
            result = [o for o in result if o.timestamp <= end]
        result.sort(key=lambda o: (o.station_id, o.timestamp))
        return result

    def remove_observations(self, station_id: str) -> int:
        key = str(station_id).strip()
        doomed = [k for k in self._observations if k[0] == key]
        for obs_key in doomed:
            del self._observations[obs_key]
        return len(doomed)

    # -- dataset level ----------------------------------------------------

    def clear(self) -> None:
        self._stations.clear()
        self._observations.clear()
        self._metadata.clear()

    def replace_all(self, dataset: RainfallDataset) -> None:
        self.clear()
        self.append_dataset(dataset)

    def append_dataset(self, dataset: RainfallDataset) -> None:
        for station in dataset.stations.values():
            existing = self._stations.get(station.station_id)
            if existing is None:
                self._stations[station.station_id] = station
                continue
            if not _coordinates_match(existing, station):
                raise ValidationError(
                    f"Station {station.station_id!r} already exists with different "
                    f"coordinates ({existing.x}, {existing.y} in {existing.crs_authid}) "
                    f"versus ({station.x}, {station.y} in {station.crs_authid})"
                )
        for observation in dataset.observations:
            if observation.station_id not in self._stations:
                raise UnknownStationError(
                    f"Observation references unknown station "
                    f"{observation.station_id!r}"
                )
            # Skip duplicates rather than failing the whole import.
            self._observations.setdefault(observation.key, observation)
        self._metadata.update(dataset.metadata)

    def to_dataset(self) -> RainfallDataset:
        dataset = RainfallDataset()
        for station in self._stations.values():
            dataset.add_station(station)
        dataset.extend_observations(self.observations())
        dataset.metadata.update(self._metadata)
        return dataset

    # -- metadata ---------------------------------------------------------

    def metadata(self) -> dict[str, Any]:
        return dict(self._metadata)

    def update_metadata(self, values: Mapping[str, Any]) -> None:
        self._metadata.update(values)


def _coordinates_match(a: Station, b: Station, tolerance: float = 1e-9) -> bool:
    """Return ``True`` when two stations describe the same location.

    Coordinates are compared in their own CRS. Comparing across different CRSes
    is intentionally not attempted here; callers should normalise first.
    """
    if a.crs_authid.upper() != b.crs_authid.upper():
        return False
    return abs(a.x - b.x) <= tolerance and abs(a.y - b.y) <= tolerance
