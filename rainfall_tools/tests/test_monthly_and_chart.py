"""Tests for the monthly interval and the rainfall chart.

The monthly tests need no QGIS: they exercise the Open-Meteo aggregation and the
interval parsing. The chart tests need the QGIS Python environment because the
chart widget derives from ``QWidget``.

Run with::

    _dev\\qgis_python.ps1 -Script "rainfall_tools\\tests\\test_monthly_and_chart.py"
"""

from __future__ import annotations

import datetime as dt
import os
import sys
import unittest

sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)

from rainfall_tools.core.rainfall_model import (  # noqa: E402
    Observation,
    ObservationInterval,
    RainfallDataset,
    Station,
)
from rainfall_tools.services.openmeteo_service import (  # noqa: E402
    MONTHLY_AGGREGATION,
    OpenMeteoError,
    _aggregate_monthly,
    fetch_archive_rainfall,
)

# -- monthly aggregation --------------------------------------------------


class TestMonthlyAggregation(unittest.TestCase):
    """The monthly value is the maximum daily rainfall of the month."""

    def test_maximum_daily_is_taken_not_the_sum(self):
        timestamps = [
            dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc),
            dt.datetime(2024, 1, 2, tzinfo=dt.timezone.utc),
            dt.datetime(2024, 1, 3, tzinfo=dt.timezone.utc),
        ]
        months, values = _aggregate_monthly(timestamps, [5.0, 42.0, 7.0])
        self.assertEqual(len(months), 1)
        self.assertEqual(values, [42.0])

    def test_one_value_per_calendar_month(self):
        timestamps = [
            dt.datetime(2024, 1, 31, tzinfo=dt.timezone.utc),
            dt.datetime(2024, 2, 1, tzinfo=dt.timezone.utc),
            dt.datetime(2024, 2, 20, tzinfo=dt.timezone.utc),
            dt.datetime(2024, 3, 5, tzinfo=dt.timezone.utc),
        ]
        months, values = _aggregate_monthly(timestamps, [1.0, 9.0, 3.0, 2.0])
        self.assertEqual([m.month for m in months], [1, 2, 3])
        self.assertEqual(values, [1.0, 9.0, 2.0])

    def test_month_timestamp_is_the_first_day(self):
        timestamps = [dt.datetime(2024, 5, 17)]
        months, _ = _aggregate_monthly(timestamps, [4.0])
        self.assertEqual(months[0], dt.datetime(2024, 5, 1))

    def test_missing_days_are_skipped(self):
        timestamps = [
            dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc),
            dt.datetime(2024, 1, 2, tzinfo=dt.timezone.utc),
            dt.datetime(2024, 1, 3, tzinfo=dt.timezone.utc),
        ]
        _, values = _aggregate_monthly(timestamps, [None, 8.0, None])
        self.assertEqual(values, [8.0])

    def test_month_with_no_data_stays_none(self):
        timestamps = [
            dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc),
            dt.datetime(2024, 2, 1, tzinfo=dt.timezone.utc),
        ]
        _, values = _aggregate_monthly(timestamps, [None, 3.0])
        self.assertEqual(values, [None, 3.0])

    def test_zero_is_a_real_value_not_missing(self):
        timestamps = [
            dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc),
            dt.datetime(2024, 1, 2, tzinfo=dt.timezone.utc),
        ]
        _, values = _aggregate_monthly(timestamps, [0.0, None])
        self.assertEqual(values, [0.0])

    def test_empty_input_gives_empty_output(self):
        months, values = _aggregate_monthly([], [])
        self.assertEqual(months, [])
        self.assertEqual(values, [])

    def test_years_are_not_merged(self):
        timestamps = [
            dt.datetime(2023, 6, 1, tzinfo=dt.timezone.utc),
            dt.datetime(2024, 6, 1, tzinfo=dt.timezone.utc),
        ]
        months, values = _aggregate_monthly(timestamps, [1.0, 2.0])
        self.assertEqual(len(months), 2)
        self.assertEqual(values, [1.0, 2.0])


# -- interval parsing -----------------------------------------------------


class TestMonthlyInterval(unittest.TestCase):
    def test_monthly_value_exists(self):
        self.assertEqual(ObservationInterval.MONTHLY.value, "monthly")

    def test_aliases(self):
        for text in ("monthly", "Monthly", "month", "m", "bulanan"):
            self.assertIs(
                ObservationInterval.from_value(text),
                ObservationInterval.MONTHLY,
                msg=text,
            )

    def test_unknown_still_falls_back(self):
        self.assertIs(
            ObservationInterval.from_value("fortnightly"),
            ObservationInterval.UNKNOWN,
        )


# -- monthly request ------------------------------------------------------


class _FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class _FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": dict(params or {})})
        return self.responses.pop(0)

    def close(self):
        pass


def _daily_payload():
    """Two months of daily values, with one missing day."""
    times = [
        "2024-01-01",
        "2024-01-02",
        "2024-01-03",
        "2024-02-01",
        "2024-02-02",
    ]
    values = [5.0, 30.0, None, 12.0, 4.0]
    return {
        "latitude": -6.2,
        "longitude": 106.8,
        "elevation": 8.0,
        "timezone": "Asia/Jakarta",
        "utc_offset_seconds": 25200,
        "daily_units": {"time": "iso8601", "precipitation_sum": "mm"},
        "daily": {"time": times, "precipitation_sum": values},
    }


class TestMonthlyRequest(unittest.TestCase):
    def test_monthly_asks_the_api_for_daily_data(self):
        session = _FakeSession([_FakeResponse(200, _daily_payload())])
        fetch_archive_rainfall(
            -6.2,
            106.8,
            dt.date(2024, 1, 1),
            dt.date(2024, 2, 2),
            interval="monthly",
            session=session,
        )
        params = session.calls[0]["params"]
        self.assertEqual(params["daily"], "precipitation_sum")
        self.assertNotIn("monthly", params)

    def test_monthly_series_has_one_value_per_month(self):
        session = _FakeSession([_FakeResponse(200, _daily_payload())])
        series = fetch_archive_rainfall(
            -6.2,
            106.8,
            dt.date(2024, 1, 1),
            dt.date(2024, 2, 2),
            interval="monthly",
            session=session,
        )
        self.assertEqual(len(series), 2)
        self.assertEqual(series.values, [30.0, 12.0])
        self.assertIs(series.interval, ObservationInterval.MONTHLY)

    def test_monthly_metadata_records_the_aggregation(self):
        session = _FakeSession([_FakeResponse(200, _daily_payload())])
        series = fetch_archive_rainfall(
            -6.2,
            106.8,
            dt.date(2024, 1, 1),
            dt.date(2024, 2, 2),
            interval="monthly",
            session=session,
        )
        self.assertEqual(series.metadata["interval"], "monthly")
        self.assertEqual(series.metadata["requested_interval"], "daily")
        self.assertEqual(series.metadata["monthly_aggregation"], MONTHLY_AGGREGATION)

    def test_daily_metadata_has_no_aggregation(self):
        session = _FakeSession([_FakeResponse(200, _daily_payload())])
        series = fetch_archive_rainfall(
            -6.2, 106.8, dt.date(2024, 1, 1), dt.date(2024, 2, 2), session=session
        )
        self.assertIsNone(series.metadata["monthly_aggregation"])

    def test_unsupported_interval_message_mentions_monthly(self):
        with self.assertRaises(OpenMeteoError) as ctx:
            fetch_archive_rainfall(
                -6.2, 106.8, dt.date(2024, 1, 1), dt.date(2024, 1, 2), interval="weekly"
            )
        self.assertIn("monthly", str(ctx.exception))


# -- chart ----------------------------------------------------------------


def _dataset() -> RainfallDataset:
    dataset = RainfallDataset()
    dataset.add_station(Station("S1", "Alpha", 106.8, -6.2))
    dataset.add_station(Station("S2", "Beta", 107.0, -6.4))
    for day, value in ((1, 5.0), (2, None), (3, 12.0)):
        dataset.add_observation(
            Observation("S1", dt.datetime(2024, 1, day), value)
        )
    dataset.add_observation(Observation("S2", dt.datetime(2024, 1, 1), 3.0))
    return dataset


class TestChartWidget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from qgis.PyQt.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_plots_one_series_per_station(self):
        from rainfall_tools.gui.chart_widget import RainfallChartWidget

        chart = RainfallChartWidget()
        self.assertEqual(chart.plot_dataset(_dataset()), 2)
        self.assertEqual(chart.series_count, 2)

    def test_legend_uses_station_names(self):
        from rainfall_tools.gui.chart_widget import RainfallChartWidget

        chart = RainfallChartWidget()
        chart.plot_dataset(_dataset())
        self.assertEqual(sorted(chart.station_labels()), ["Alpha", "Beta"])

    def test_empty_dataset_plots_nothing(self):
        from rainfall_tools.gui.chart_widget import RainfallChartWidget

        chart = RainfallChartWidget()
        self.assertEqual(chart.plot_dataset(RainfallDataset()), 0)
        self.assertEqual(chart.series_count, 0)

    def test_missing_values_are_gaps_not_zeros(self):
        import numpy as np

        from rainfall_tools.gui.chart_widget import RainfallChartWidget

        chart = RainfallChartWidget()
        chart.plot_dataset(_dataset())
        line = chart._axes.get_lines()[0]
        ydata = np.ma.filled(np.asarray(line.get_ydata(), dtype=float), np.nan)
        self.assertEqual(len(ydata), 3)
        self.assertEqual(ydata[0], 5.0)
        self.assertTrue(np.isnan(ydata[1]))  # a gap, not a zero
        self.assertEqual(ydata[2], 12.0)

    def test_chart_dialog_summary_counts_missing(self):
        from rainfall_tools.gui.chart_widget import ChartDialog

        dialog = ChartDialog(_dataset())
        text = dialog.summary_label.text()
        self.assertIn("2 station(s)", text)
        self.assertIn("4 observation(s)", text)
        self.assertIn("1 missing value(s)", text)

    def test_chart_dialog_handles_empty_dataset(self):
        from rainfall_tools.gui.chart_widget import ChartDialog

        dialog = ChartDialog(RainfallDataset())
        self.assertIn("Nothing to plot", dialog.summary_label.text())


if __name__ == "__main__":
    unittest.main(verbosity=2)
