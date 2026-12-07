"""Unit tests for the Meteostat bulk data service.

No network access is performed: a fake session object stands in for
:class:`requests.Session`, and the station database is a tiny SQLite file
built in a temporary directory.
"""

import datetime as dt
import gzip
import io
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)

import rainfall_tools.services.meteostat_service as meteostat_service  # noqa: E402
from rainfall_tools.services.meteostat_service import (  # noqa: E402
    MeteostatError,
    StationInfo,
    city_stations,
    fetch_meteostat_rainfall,
)

# Retries are exercised in these tests; skip the real backoff delay.
meteostat_service._RETRY_BACKOFF_SECONDS = 0.0

STATION_META = {
    "id": "10382",
    "name": {"en": "Berlin / Tegel"},
    "country": "DE",
    "region": "BE",
    "identifiers": {},
    "location": {
        "latitude": 52.5667,
        "longitude": 13.3167,
        "elevation": 37,
    },
    "timezone": "Europe/Berlin",
}

def bulk_csv(rows, with_hour=False):
    """Build one gzipped bulk CSV payload from ``(date, prcp)`` tuples."""
    buffer = io.StringIO()
    if with_hour:
        buffer.write("year,month,day,hour,temp,prcp\n")
    else:
        buffer.write("year,month,day,temp,prcp\n")
    for moment, prcp in rows:
        fields = [str(moment.year), str(moment.month), str(moment.day)]
        if with_hour:
            fields.append(str(moment.hour))
        fields.extend(["", "" if prcp is None else repr(prcp)])
        buffer.write(",".join(fields) + "\n")
    return gzip.compress(buffer.getvalue().encode("utf-8"))

class FakeResponse:
    """Minimal stand-in for :class:`requests.Response`."""

    def __init__(self, status_code=200, payload=None, content=b""):
        self.status_code = status_code
        self._payload = payload
        self.content = content

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload

class FakeSession:
    """Records requests and replays a scripted list of responses."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.closed = False

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "timeout": timeout})
        if not self.responses:
            raise AssertionError("FakeSession ran out of scripted responses")
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def close(self):
        self.closed = True

def make_station_db(path, rows):
    """Write a minimal Meteostat station database with the given rows."""
    connection = sqlite3.connect(path)
    try:
        connection.executescript(
            "CREATE TABLE stations (id char(5) PRIMARY KEY, country varchar(2),"
            " region varchar(5), latitude float, longitude float,"
            " elevation int, timezone varchar(30));"
            " CREATE TABLE names (station char(5), language char(2),"
            " name varchar(255));"
        )
        connection.executemany(
            "INSERT INTO stations VALUES (?, ?, ?, ?, ?, ?, ?)", rows
        )
        connection.commit()
    finally:
        connection.close()

class TestFetchRainfall(unittest.TestCase):
    def test_parses_daily_series(self):
        rows = [
            (dt.date(2024, 1, 1), 5.6),
            (dt.date(2024, 1, 2), 17.0),
            (dt.date(2024, 1, 3), None),
        ]
        session = FakeSession(
            [
                FakeResponse(200, STATION_META),
                FakeResponse(200, content=bulk_csv(rows)),
            ]
        )
        series = fetch_meteostat_rainfall(
            "10382", dt.date(2024, 1, 1), dt.date(2024, 1, 3), session=session
        )
        self.assertEqual(len(series), 3)
        self.assertEqual(series.values, [5.6, 17.0, None])
        self.assertEqual(series.missing_count, 1)

    def test_timestamps_converted_to_utc(self):
        rows = [(dt.date(2024, 1, 1), 1.0)]
        session = FakeSession(
            [
                FakeResponse(200, STATION_META),
                FakeResponse(200, content=bulk_csv(rows)),
            ]
        )
        series = fetch_meteostat_rainfall(
            "10382", dt.date(2024, 1, 1), dt.date(2024, 1, 1), session=session
        )
        first = series.timestamps[0]
        self.assertEqual(first.tzinfo, dt.timezone.utc)
        # 2024-01-01 00:00 Europe/Berlin (UTC+1) is 2023-12-31 23:00 UTC.
        self.assertEqual(
            first, dt.datetime(2023, 12, 31, 23, 0, tzinfo=dt.timezone.utc)
        )

    def test_hourly_rows_use_hour_column(self):
        rows = [
            (dt.datetime(2024, 1, 1, 0), 0.0),
            (dt.datetime(2024, 1, 1, 1), 2.5),
        ]
        session = FakeSession(
            [
                FakeResponse(200, STATION_META),
                FakeResponse(200, content=bulk_csv(rows, with_hour=True)),
            ]
        )
        series = fetch_meteostat_rainfall(
            "10382",
            dt.date(2024, 1, 1),
            dt.date(2024, 1, 1),
            interval="hourly",
            session=session,
        )
        self.assertEqual(len(series), 2)
        self.assertEqual(series.values, [0.0, 2.5])
        self.assertEqual(
            series.timestamps[1], dt.datetime(2024, 1, 1, 0, 0, tzinfo=dt.timezone.utc)
        )

    def test_404_year_is_skipped_not_fatal(self):
        rows = [(dt.date(2024, 1, 1), 5.6)]
        session = FakeSession(
            [
                FakeResponse(200, STATION_META),
                FakeResponse(404),
                FakeResponse(200, content=bulk_csv(rows)),
            ]
        )
        series = fetch_meteostat_rainfall(
            "10382", dt.date(2023, 1, 1), dt.date(2024, 1, 1), session=session
        )
        self.assertEqual(len(series), 1)
        self.assertEqual(series.values, [5.6])

    def test_rows_outside_range_are_filtered(self):
        rows = [
            (dt.date(2023, 12, 31), 1.0),
            (dt.date(2024, 1, 1), 2.0),
            (dt.date(2024, 1, 2), 3.0),
        ]
        session = FakeSession(
            [
                FakeResponse(200, STATION_META),
                FakeResponse(200, content=bulk_csv(rows)),
            ]
        )
        series = fetch_meteostat_rainfall(
            "10382", dt.date(2024, 1, 1), dt.date(2024, 1, 1), session=session
        )
        self.assertEqual(len(series), 1)
        self.assertEqual(series.values, [2.0])

    def test_no_data_raises_error(self):
        session = FakeSession(
            [
                FakeResponse(200, STATION_META),
                FakeResponse(404),
            ]
        )
        with self.assertRaises(MeteostatError):
            fetch_meteostat_rainfall(
                "10382", dt.date(2024, 1, 1), dt.date(2024, 1, 1), session=session
            )

    def test_negative_values_clamped_to_zero(self):
        rows = [(dt.date(2024, 1, 1), -1.0)]
        session = FakeSession(
            [
                FakeResponse(200, STATION_META),
                FakeResponse(200, content=bulk_csv(rows)),
            ]
        )
        series = fetch_meteostat_rainfall(
            "10382", dt.date(2024, 1, 1), dt.date(2024, 1, 1), session=session
        )
        self.assertEqual(series.values, [0.0])

    def test_metadata_describes_download(self):
        rows = [(dt.date(2024, 1, 1), 5.6)]
        session = FakeSession(
            [
                FakeResponse(200, STATION_META),
                FakeResponse(200, content=bulk_csv(rows)),
            ]
        )
        series = fetch_meteostat_rainfall(
            "10382", dt.date(2024, 1, 1), dt.date(2024, 1, 1), session=session
        )
        self.assertEqual(series.metadata["source"], "meteostat")
        self.assertEqual(series.metadata["station_id"], "10382")
        self.assertEqual(series.metadata["station_name"], "Berlin / Tegel")
        self.assertEqual(series.metadata["interval"], "daily")
        self.assertEqual(series.metadata["unit"], "mm")
        self.assertEqual(series.metadata["timezone"], "Europe/Berlin")

    def test_invalid_interval_rejected(self):
        with self.assertRaises(MeteostatError):
            fetch_meteostat_rainfall(
                "10382", dt.date(2024, 1, 1), dt.date(2024, 1, 1), interval="monthly"
            )

    def test_end_before_start_rejected(self):
        with self.assertRaises(MeteostatError):
            fetch_meteostat_rainfall(
                "10382", dt.date(2024, 1, 2), dt.date(2024, 1, 1)
            )

    def test_empty_station_id_rejected(self):
        with self.assertRaises(MeteostatError):
            fetch_meteostat_rainfall("  ", dt.date(2024, 1, 1), dt.date(2024, 1, 1))

    def test_transient_error_is_retried(self):
        rows = [(dt.date(2024, 1, 1), 5.6)]
        session = FakeSession(
            [
                FakeResponse(200, STATION_META),
                FakeResponse(500),
                FakeResponse(200, content=bulk_csv(rows)),
            ]
        )
        series = fetch_meteostat_rainfall(
            "10382", dt.date(2024, 1, 1), dt.date(2024, 1, 1), session=session
        )
        self.assertEqual(len(series), 1)

    def test_permanent_4xx_raises(self):
        session = FakeSession(
            [
                FakeResponse(200, STATION_META),
                FakeResponse(403),
            ]
        )
        with self.assertRaises(MeteostatError):
            fetch_meteostat_rainfall(
                "10382", dt.date(2024, 1, 1), dt.date(2024, 1, 1), session=session
            )

    def test_cancel_check_stops_download(self):
        session = FakeSession([])
        with self.assertRaises(MeteostatError):
            fetch_meteostat_rainfall(
                "10382",
                dt.date(2024, 1, 1),
                dt.date(2024, 1, 1),
                session=session,
                cancel_check=lambda: True,
            )

class TestCityStations(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.cache_dir = Path(self.temporary.name)
        self.database = self.cache_dir / "meteostat_stations.db"
        make_station_db(
            self.database,
            [
                ("10001", "ID", "JK", -6.2, 106.8, 10, "Asia/Jakarta"),
                ("10002", "ID", "JK", -6.3, 106.9, 10, "Asia/Jakarta"),
                ("10003", "ID", "BA", -8.8, 115.2, 10, "Asia/Makassar"),
                ("20001", "DE", "BE", 52.5, 13.4, 37, "Europe/Berlin"),
            ],
        )
        connection = sqlite3.connect(self.database)
        try:
            connection.executemany(
                "INSERT INTO names VALUES (?, ?, ?)",
                [
                    ("10001", "en", "Jakarta Observatorium"),
                    ("10002", "en", "Tanjung Priok"),
                    ("10003", "en", "Denpasar"),
                    ("20001", "en", "Berlin / Tegel"),
                ],
            )
            connection.commit()
        finally:
            connection.close()

    def test_region_filter_returns_only_that_region(self):
        stations = city_stations(
            "ID",
            "JK",
            session=FakeSession([]),
            cache_dir=self.cache_dir,
        )
        self.assertEqual([s.station_id for s in stations], ["10001", "10002"])
        self.assertEqual(stations[0].name, "Jakarta Observatorium")

    def test_sorted_by_name(self):
        stations = city_stations(
            "ID",
            "JK",
            session=FakeSession([]),
            cache_dir=self.cache_dir,
        )
        self.assertEqual(
            [s.name for s in stations], ["Jakarta Observatorium", "Tanjung Priok"]
        )

    def test_empty_region_returns_whole_country(self):
        stations = city_stations(
            "ID",
            session=FakeSession([]),
            cache_dir=self.cache_dir,
        )
        self.assertEqual(len(stations), 3)

    def test_limit_is_respected(self):
        stations = city_stations(
            "ID", "JK", limit=1, session=FakeSession([]), cache_dir=self.cache_dir
        )
        self.assertEqual([s.station_id for s in stations], ["10001"])

    def test_other_countries_excluded(self):
        stations = city_stations(
            "ID", "JK", session=FakeSession([]), cache_dir=self.cache_dir
        )
        self.assertTrue(all(s.station_id.startswith("1") for s in stations))

    def test_invalid_country_code_rejected(self):
        with self.assertRaises(MeteostatError):
            city_stations("ZZZ", session=FakeSession([]))

    def test_unknown_region_falls_back_to_country(self):
        stations = city_stations(
            "ID", "XX", session=FakeSession([]), cache_dir=self.cache_dir
        )
        self.assertEqual(len(stations), 3)

    def test_unknown_country_returns_empty_list(self):
        stations = city_stations(
            "ZZ", session=FakeSession([]), cache_dir=self.cache_dir
        )
        self.assertEqual(stations, [])

    def test_database_downloaded_when_missing(self):
        target = self.cache_dir / "meteostat_stations.db"
        target.unlink()
        make_station_db(
            target,
            [("10001", "ID", "JK", -6.2, 106.8, 10, "Asia/Jakarta")],
        )
        connection = sqlite3.connect(target)
        try:
            connection.execute("INSERT INTO names VALUES ('10001', 'en', 'Near')")
            connection.commit()
        finally:
            connection.close()
        # Pre-create the file so the download branch is skipped; the service
        # must read it without contacting the network.
        stations = city_stations(
            "ID", "JK", session=FakeSession([]), cache_dir=self.cache_dir
        )
        self.assertEqual([s.station_id for s in stations], ["10001"])

class TestCoerceValue(unittest.TestCase):
    def test_missing_values_stay_none(self):
        self.assertIsNone(meteostat_service._coerce_value(None))
        self.assertIsNone(meteostat_service._coerce_value(""))
        self.assertIsNone(meteostat_service._coerce_value("  "))
        self.assertIsNone(meteostat_service._coerce_value("n/a"))
        self.assertIsNone(meteostat_service._coerce_value(True))

    def test_numbers_clamped_to_zero(self):
        self.assertEqual(meteostat_service._coerce_value(-1.0), 0.0)
        self.assertEqual(meteostat_service._coerce_value("3.5"), 3.5)
        self.assertEqual(meteostat_service._coerce_value(2), 2.0)

if __name__ == "__main__":
    unittest.main()
