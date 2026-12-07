"""Background download task for Meteostat rainfall.

The task runs on a QGIS worker thread so the GUI stays responsive. It never
touches the repository or any widget from the worker thread: the result is
stored on the task object and the widget reads it from the ``taskCompleted``
signal, which is delivered on the main thread.
"""

from __future__ import annotations

import datetime as _dt
from typing import Optional

from qgis.core import QgsTask

from ..core.rainfall_model import Observation, ObservationInterval, QualityFlag, Station
from ..services.meteostat_service import (
    MeteostatError,
    RainfallSeries,
    StationInfo,
    city_stations,
    fetch_meteostat_rainfall,
)

#: Station identifier prefix used for Meteostat stations.
STATION_ID_PREFIX = "MS"

class MeteostatTask(QgsTask):
    """Download one station's historical rainfall from Meteostat.

    :param station_id: Meteostat station identifier, e.g. ``"10382"``.
    :param start_date: First day of the requested period.
    :param end_date: Last day of the requested period.
    :param interval: ``"daily"`` or ``"hourly"``.
    :param latitude: Station latitude in WGS84 degrees.
    :param longitude: Station longitude in WGS84 degrees.
    :param station_name: Human readable name for the resulting station.
    """

    def __init__(
        self,
        station_id: str,
        start_date: _dt.date,
        end_date: _dt.date,
        interval: str = "daily",
        latitude: float = 0.0,
        longitude: float = 0.0,
        station_name: str = "",
    ) -> None:
        super().__init__(
            f"Download rainfall from Meteostat ({interval})",
            QgsTask.Flag.CanCancel,
        )
        self.meteostat_station_id = str(station_id).strip()
        self.start_date = start_date
        self.end_date = end_date
        self.interval = interval
        self.latitude = float(latitude)
        self.longitude = float(longitude)
        self.station_name = station_name or self.meteostat_station_id

        #: Identifier of the station stored in the repository.
        self.station_id = f"{STATION_ID_PREFIX}_{self.meteostat_station_id}"

        #: Populated on success.
        self.series: Optional[RainfallSeries] = None
        #: Populated on failure.
        self.error: Optional[str] = None

    # -- QgsTask interface ------------------------------------------------

    def run(self) -> bool:
        """Perform the download. Executed on a worker thread."""
        try:
            self.setProgress(5.0)
            self.series = fetch_meteostat_rainfall(
                self.meteostat_station_id,
                self.start_date,
                self.end_date,
                self.interval,
                cancel_check=self.isCanceled,
            )
        except MeteostatError as exc:
            self.error = str(exc)
            return False
        except Exception as exc:  # noqa: BLE001 - surface anything unexpected
            self.error = f"Unexpected error while downloading: {exc}"
            return False

        if self.isCanceled():
            self.error = "Download cancelled"
            return False

        self.setProgress(100.0)
        return True

    def finished(self, result: bool) -> None:
        """Called on the main thread once :meth:`run` returns."""
        # The widget reacts to taskCompleted/taskTerminated; nothing to do here.

    # -- results ----------------------------------------------------------

    def build_station(self) -> Station:
        """Return the :class:`Station` for the downloaded station."""
        return Station(
            station_id=self.station_id,
            station_name=self.station_name,
            x=self.longitude,
            y=self.latitude,
            crs_authid="EPSG:4326",
            source="meteostat",
        )

    def build_observations(self) -> list[Observation]:
        """Return observations for the downloaded series.

        :raises MeteostatError: when the task has no successful result.
        """
        if self.series is None:
            raise MeteostatError(self.error or "Download did not produce any data")
        interval = ObservationInterval.from_value(self.interval)
        return [
            Observation(
                station_id=self.station_id,
                timestamp=timestamp,
                rainfall_mm=value,
                interval=interval,
                quality_flag=QualityFlag.GOOD if value is not None else QualityFlag.MISSING,
            )
            for timestamp, value in zip(self.series.timestamps, self.series.values)
        ]

    def metadata(self) -> dict:
        """Return provenance metadata for the downloaded series."""
        if self.series is None:
            return {}
        return dict(self.series.metadata)

class CityStationsTask(QgsTask):
    """List the Meteostat stations of one country and admin1 region.

    The first run downloads the station database (~66 MB) and caches it on
    disk; later runs read the cached file.

    :param country_code: ISO 3166-1 alpha-2 country code.
    :param admin1_code: GeoNames admin1 code of the selected city's region.
    :param limit: Maximum number of stations to return.
    """

    def __init__(
        self,
        country_code: str,
        admin1_code: str = "",
        limit: int = 200,
    ) -> None:
        super().__init__(
            f"Find Meteostat stations in {country_code}",
            QgsTask.Flag.CanCancel,
        )
        self.country_code = country_code
        self.admin1_code = admin1_code
        self.limit = limit

        #: Populated on success.
        self.stations: list[StationInfo] = []
        #: Populated on failure.
        self.error: Optional[str] = None

    def run(self) -> bool:
        """Perform the lookup. Executed on a worker thread."""
        try:
            self.setProgress(5.0)
            self.stations = city_stations(
                self.country_code,
                self.admin1_code,
                self.limit,
                cancel_check=self.isCanceled,
            )
        except MeteostatError as exc:
            self.error = str(exc)
            return False
        except Exception as exc:  # noqa: BLE001 - surface anything unexpected
            self.error = f"Unexpected error while finding stations: {exc}"
            return False

        if self.isCanceled():
            self.error = "Station lookup cancelled"
            return False

        self.setProgress(100.0)
        return True

    def finished(self, result: bool) -> None:
        """Called on the main thread once :meth:`run` returns."""
        # The widget reacts to taskCompleted/taskTerminated; nothing to do here.
