"""Background download task for Open-Meteo rainfall.

The task runs on a QGIS worker thread so the GUI stays responsive. It never
touches the repository or any widget from the worker thread: the result is stored
on the task object and the widget reads it from the ``taskCompleted`` signal,
which is delivered on the main thread.
"""

from __future__ import annotations

import datetime as _dt
from typing import Optional

from qgis.core import QgsTask

from ..core.rainfall_model import Observation, ObservationInterval, QualityFlag, Station
from ..services.openmeteo_service import (
    OpenMeteoError,
    RainfallSeries,
    fetch_archive_rainfall,
)

#: Station identifier prefix used for downloaded locations.
STATION_ID_PREFIX = "OM"


class DownloadTask(QgsTask):
    """Download one location's historical rainfall from Open-Meteo.

    :param latitude: Latitude in WGS84 degrees.
    :param longitude: Longitude in WGS84 degrees.
    :param start_date: First day of the requested period.
    :param end_date: Last day of the requested period.
    :param model: ``"era5"`` or ``"era5_land"``.
    :param interval: ``"daily"``, ``"hourly"`` or ``"monthly"``.
    :param timezone: IANA timezone name.
    :param station_id: Identifier to assign to the resulting station.
    :param station_name: Human readable name for the resulting station.
    """

    def __init__(
        self,
        latitude: float,
        longitude: float,
        start_date: _dt.date,
        end_date: _dt.date,
        model: str = "era5",
        interval: str = "daily",
        timezone: str = "Asia/Jakarta",
        station_id: str = "",
        station_name: str = "",
    ) -> None:
        super().__init__(
            f"Download rainfall from Open-Meteo ({model}, {interval})",
            QgsTask.Flag.CanCancel,
        )
        self.latitude = float(latitude)
        self.longitude = float(longitude)
        self.start_date = start_date
        self.end_date = end_date
        self.model = model
        self.interval = interval
        self.timezone = timezone
        self.station_id = station_id or self._default_station_id()
        self.station_name = station_name or self.station_id

        #: Populated on success.
        self.series: Optional[RainfallSeries] = None
        #: Populated on failure.
        self.error: Optional[str] = None

    # -- QgsTask interface ------------------------------------------------

    def run(self) -> bool:
        """Perform the download. Executed on a worker thread."""
        try:
            self.setProgress(5.0)
            self.series = fetch_archive_rainfall(
                self.latitude,
                self.longitude,
                self.start_date,
                self.end_date,
                model=self.model,
                interval=self.interval,
                timezone=self.timezone,
                cancel_check=self.isCanceled,
            )
        except OpenMeteoError as exc:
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
        """Return the :class:`Station` for the downloaded location."""
        return Station(
            station_id=self.station_id,
            station_name=self.station_name,
            x=self.longitude,
            y=self.latitude,
            crs_authid="EPSG:4326",
            source="open-meteo",
        )

    def build_observations(self) -> list[Observation]:
        """Return observations for the downloaded series.

        :raises OpenMeteoError: when the task has no successful result.
        """
        if self.series is None:
            raise OpenMeteoError(self.error or "Download did not produce any data")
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

    # -- helpers ----------------------------------------------------------

    def _default_station_id(self) -> str:
        """Build a stable identifier from the coordinates."""
        lat = f"{abs(self.latitude):.4f}{'N' if self.latitude >= 0 else 'S'}"
        lon = f"{abs(self.longitude):.4f}{'E' if self.longitude >= 0 else 'W'}"
        return f"{STATION_ID_PREFIX}_{lat}_{lon}"
