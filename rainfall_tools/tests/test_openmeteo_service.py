"""Unit tests for the Open-Meteo archive service.

No network access is performed: a fake session object stands in for
:class:`requests.Session`.
"""

import datetime as dt
import os
import sys
import unittest

sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)

import rainfall_tools.services.openmeteo_service as openmeteo_service  # noqa: E402
from rainfall_tools.services.openmeteo_service import (  # noqa: E402
    ARCHIVE_ENDPOINT,
    OpenMeteoError,
    fetch_archive_rainfall,
)

# Retries are exercised in these tests; skip the real backoff delay.
openmeteo_service._RETRY_BACKOFF_SECONDS = 0.0

DAILY_PAYLOAD = {
    "latitude": -6.2,
    "longitude": 106.8,
    "elevation": 8.0,
    "timezone": "Asia/Jakarta",
    "timezone_abbreviation": "WIB",
    "utc_offset_seconds": 25200,
    "daily_units": {"time": "iso8601", "precipitation_sum": "mm"},
    "daily": {
        "time": ["2024-01-01", "2024-01-02", "2024-01-03"],
        "precipitation_sum": [5.6, 17.0, None],
    },
}

HOURLY_PAYLOAD = {
    "latitude": -6.2,
    "longitude": 106.8,
    "elevation": 8.0,
    "timezone": "Asia/Jakarta",
    "utc_offset_seconds": 25200,
    "hourly_units": {"time": "iso8601", "precipitation": "mm"},
    "hourly": {
        "time": ["2024-01-01T00:00", "2024-01-01T01:00"],
        "precipitation": [0.0, 2.5],
    },
}


class FakeResponse:
    """Minimal stand-in for :class:`requests.Response`."""

    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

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
        self.calls.append({"url": url, "params": dict(params or {}), "timeout": timeout})
        if not self.responses:
            raise AssertionError("FakeSession ran out of scripted responses")
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def close(self):
        self.closed = True


class TestDailyRequest(unittest.TestCase):
    def test_parses_daily_series(self):
        session = FakeSession([FakeResponse(200, DAILY_PAYLOAD)])
        series = fetch_archive_rainfall(
            -6.2, 106.8, dt.date(2024, 1, 1), dt.date(2024, 1, 3), session=session
        )
        self.assertEqual(len(series), 3)
        self.assertEqual(series.values, [5.6, 17.0, None])
        self.assertEqual(series.missing_count, 1)

    def test_timestamps_converted_to_utc(self):
        session = FakeSession([FakeResponse(200, DAILY_PAYLOAD)])
        series = fetch_archive_rainfall(
            -6.2, 106.8, dt.date(2024, 1, 1), dt.date(2024, 1, 3), session=session
        )
        first = series.timestamps[0]
        self.assertEqual(first.tzinfo, dt.timezone.utc)
        # 2024-01-01 00:00 WIB (UTC+7) is 2023-12-31 17:00 UTC.
        self.assertEqual(first, dt.datetime(2023, 12, 31, 17, 0, tzinfo=dt.timezone.utc))

    def test_request_parameters(self):
        session = FakeSession([FakeResponse(200, DAILY_PAYLOAD)])
        fetch_archive_rainfall(
            -6.2,
            106.8,
            dt.date(2024, 1, 1),
            dt.date(2024, 1, 3),
            model="era5_land",
            interval="daily",
            timezone="Asia/Jakarta",
            session=session,
        )
        call = session.calls[0]
        self.assertEqual(call["url"], ARCHIVE_ENDPOINT)
        self.assertEqual(call["params"]["daily"], "precipitation_sum")
        self.assertEqual(call["params"]["models"], "era5_land")
        self.assertEqual(call["params"]["start_date"], "2024-01-01")
        self.assertEqual(call["params"]["end_date"], "2024-01-03")
        self.assertEqual(call["params"]["timezone"], "Asia/Jakarta")

    def test_metadata_records_provenance(self):
        session = FakeSession([FakeResponse(200, DAILY_PAYLOAD)])
        series = fetch_archive_rainfall(
            -6.2, 106.8, dt.date(2024, 1, 1), dt.date(2024, 1, 3), session=session
        )
        meta = series.metadata
        self.assertEqual(meta["source"], "open-meteo")
        self.assertEqual(meta["api_endpoint"], ARCHIVE_ENDPOINT)
        self.assertEqual(meta["model"], "era5")
        self.assertEqual(meta["variable"], "precipitation_sum")
        self.assertEqual(meta["unit"], "mm")
        self.assertEqual(meta["timezone"], "Asia/Jakarta")
        self.assertEqual(meta["start_date"], "2024-01-01")
        self.assertEqual(meta["end_date"], "2024-01-03")
        self.assertIn("downloaded_at", meta)


class TestHourlyRequest(unittest.TestCase):
    def test_parses_hourly_series(self):
        session = FakeSession([FakeResponse(200, HOURLY_PAYLOAD)])
        series = fetch_archive_rainfall(
            -6.2,
            106.8,
            dt.date(2024, 1, 1),
            dt.date(2024, 1, 1),
            interval="hourly",
            session=session,
        )
        self.assertEqual(len(series), 2)
        self.assertEqual(series.values, [0.0, 2.5])
        self.assertEqual(series.interval.value, "hourly")
        self.assertEqual(session.calls[0]["params"]["hourly"], "precipitation")

    def test_zero_is_preserved_not_treated_as_missing(self):
        session = FakeSession([FakeResponse(200, HOURLY_PAYLOAD)])
        series = fetch_archive_rainfall(
            -6.2,
            106.8,
            dt.date(2024, 1, 1),
            dt.date(2024, 1, 1),
            interval="hourly",
            session=session,
        )
        self.assertEqual(series.values[0], 0.0)
        self.assertIsNotNone(series.values[0])


class TestErrorHandling(unittest.TestCase):
    def test_http_400_reports_reason(self):
        body = {
            "reason": "Parameter 'start_date' is out of allowed range",
            "error": True,
        }
        session = FakeSession([FakeResponse(400, body)])
        with self.assertRaises(OpenMeteoError) as ctx:
            fetch_archive_rainfall(
                -6.2, 106.8, dt.date(1800, 1, 1), dt.date(1800, 1, 3), session=session
            )
        self.assertIn("out of allowed range", str(ctx.exception))
        self.assertEqual(len(session.calls), 1, "4xx must not be retried")

    def test_http_400_without_json_body(self):
        session = FakeSession([FakeResponse(400, None, text="bad request")])
        with self.assertRaises(OpenMeteoError) as ctx:
            fetch_archive_rainfall(
                -6.2, 106.8, dt.date(2024, 1, 1), dt.date(2024, 1, 3), session=session
            )
        self.assertIn("400", str(ctx.exception))

    def test_http_500_is_retried_then_reported(self):
        session = FakeSession(
            [FakeResponse(500), FakeResponse(500), FakeResponse(500)]
        )
        with self.assertRaises(OpenMeteoError) as ctx:
            fetch_archive_rainfall(
                -6.2,
                106.8,
                dt.date(2024, 1, 1),
                dt.date(2024, 1, 3),
                session=session,
                max_attempts=3,
            )
        self.assertEqual(len(session.calls), 3)
        self.assertIn("unavailable", str(ctx.exception))

    def test_http_500_then_success(self):
        session = FakeSession([FakeResponse(500), FakeResponse(200, DAILY_PAYLOAD)])
        series = fetch_archive_rainfall(
            -6.2,
            106.8,
            dt.date(2024, 1, 1),
            dt.date(2024, 1, 3),
            session=session,
            max_attempts=3,
        )
        self.assertEqual(len(series), 3)
        self.assertEqual(len(session.calls), 2)

    def test_network_error_is_retried(self):
        import requests

        session = FakeSession(
            [
                requests.ConnectionError("boom"),
                requests.ConnectionError("boom"),
                FakeResponse(200, DAILY_PAYLOAD),
            ]
        )
        series = fetch_archive_rainfall(
            -6.2,
            106.8,
            dt.date(2024, 1, 1),
            dt.date(2024, 1, 3),
            session=session,
            max_attempts=3,
        )
        self.assertEqual(len(series), 3)

    def test_network_error_exhausts_attempts(self):
        import requests

        session = FakeSession([requests.ConnectionError("boom")] * 2)
        with self.assertRaises(OpenMeteoError) as ctx:
            fetch_archive_rainfall(
                -6.2,
                106.8,
                dt.date(2024, 1, 1),
                dt.date(2024, 1, 3),
                session=session,
                max_attempts=2,
            )
        self.assertIn("Could not reach Open-Meteo", str(ctx.exception))

    def test_missing_block_is_reported(self):
        session = FakeSession([FakeResponse(200, {"latitude": -6.2})])
        with self.assertRaises(OpenMeteoError) as ctx:
            fetch_archive_rainfall(
                -6.2, 106.8, dt.date(2024, 1, 1), dt.date(2024, 1, 3), session=session
            )
        self.assertIn("daily", str(ctx.exception))

    def test_empty_time_list_is_reported(self):
        payload = {"daily": {"time": [], "precipitation_sum": []}}
        session = FakeSession([FakeResponse(200, payload)])
        with self.assertRaises(OpenMeteoError):
            fetch_archive_rainfall(
                -6.2, 106.8, dt.date(2024, 1, 1), dt.date(2024, 1, 3), session=session
            )

    def test_length_mismatch_is_reported(self):
        payload = {
            "daily": {"time": ["2024-01-01", "2024-01-02"], "precipitation_sum": [1.0]}
        }
        session = FakeSession([FakeResponse(200, payload)])
        with self.assertRaises(OpenMeteoError) as ctx:
            fetch_archive_rainfall(
                -6.2, 106.8, dt.date(2024, 1, 1), dt.date(2024, 1, 3), session=session
            )
        self.assertIn("timestamps", str(ctx.exception))

    def test_non_json_response_is_reported(self):
        session = FakeSession([FakeResponse(200, None)])
        with self.assertRaises(OpenMeteoError) as ctx:
            fetch_archive_rainfall(
                -6.2, 106.8, dt.date(2024, 1, 1), dt.date(2024, 1, 3), session=session
            )
        self.assertIn("JSON", str(ctx.exception))


class TestInputValidation(unittest.TestCase):
    def test_unknown_interval_rejected(self):
        with self.assertRaises(OpenMeteoError):
            fetch_archive_rainfall(
                -6.2, 106.8, dt.date(2024, 1, 1), dt.date(2024, 1, 3), interval="weekly"
            )

    def test_unknown_model_rejected(self):
        with self.assertRaises(OpenMeteoError):
            fetch_archive_rainfall(
                -6.2, 106.8, dt.date(2024, 1, 1), dt.date(2024, 1, 3), model="gfs"
            )

    def test_reversed_dates_rejected(self):
        with self.assertRaises(OpenMeteoError):
            fetch_archive_rainfall(
                -6.2, 106.8, dt.date(2024, 1, 5), dt.date(2024, 1, 1)
            )

    def test_cancel_check_aborts_before_request(self):
        session = FakeSession([FakeResponse(200, DAILY_PAYLOAD)])
        with self.assertRaises(OpenMeteoError) as ctx:
            fetch_archive_rainfall(
                -6.2,
                106.8,
                dt.date(2024, 1, 1),
                dt.date(2024, 1, 3),
                session=session,
                cancel_check=lambda: True,
            )
        self.assertIn("cancelled", str(ctx.exception).lower())
        self.assertEqual(session.calls, [])


class TestValueCoercion(unittest.TestCase):
    def test_string_numbers_are_parsed(self):
        payload = {
            "daily": {"time": ["2024-01-01"], "precipitation_sum": ["3.5"]},
            "utc_offset_seconds": 0,
        }
        session = FakeSession([FakeResponse(200, payload)])
        series = fetch_archive_rainfall(
            -6.2, 106.8, dt.date(2024, 1, 1), dt.date(2024, 1, 1), session=session
        )
        self.assertEqual(series.values, [3.5])

    def test_negative_values_are_clamped_to_zero(self):
        payload = {
            "daily": {"time": ["2024-01-01"], "precipitation_sum": [-0.1]},
            "utc_offset_seconds": 0,
        }
        session = FakeSession([FakeResponse(200, payload)])
        series = fetch_archive_rainfall(
            -6.2, 106.8, dt.date(2024, 1, 1), dt.date(2024, 1, 1), session=session
        )
        self.assertEqual(series.values, [0.0])

    def test_unreadable_values_become_missing(self):
        payload = {
            "daily": {"time": ["2024-01-01"], "precipitation_sum": ["n/a"]},
            "utc_offset_seconds": 0,
        }
        session = FakeSession([FakeResponse(200, payload)])
        series = fetch_archive_rainfall(
            -6.2, 106.8, dt.date(2024, 1, 1), dt.date(2024, 1, 1), session=session
        )
        self.assertEqual(series.values, [None])


if __name__ == "__main__":
    unittest.main()
