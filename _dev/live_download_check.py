"""Live end-to-end check: download real data through the task and export it.

Requires network access. Run with::

    _dev\\qgis_python.ps1 -Script "_dev\\live_download_check.py"
"""

from __future__ import annotations

import datetime as dt
import os
import sys
import tempfile

PLUGIN_PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PLUGIN_PARENT)

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], False)
app.initQgis()

from rainfall_tools.core.rainfall_model import RainfallDataset  # noqa: E402
from rainfall_tools.core.rainfall_repository import (  # noqa: E402
    InMemoryRainfallRepository,
)
from rainfall_tools.services.export_service import export_dataset_to_csv  # noqa: E402
from rainfall_tools.tasks.download_task import DownloadTask  # noqa: E402

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    print(f"  {'PASS' if condition else 'FAIL'}  {label} {detail}".rstrip())
    if not condition:
        failures.append(label)


try:
    print("[1] Daily download, ERA5, Jakarta")
    task = DownloadTask(
        latitude=-6.2,
        longitude=106.8,
        start_date=dt.date(2024, 1, 1),
        end_date=dt.date(2024, 1, 10),
        model="era5",
        interval="daily",
        timezone="Asia/Jakarta",
    )
    ok = task.run()
    check("task.run() succeeded", ok, f"error={task.error}")
    if ok:
        check("10 daily records returned", len(task.series) == 10, f"got {len(task.series)}")
        check("values are floats or None", all(
            v is None or isinstance(v, float) for v in task.series.values
        ))
        check("timestamps are UTC", task.series.timestamps[0].tzinfo is not None)
        check("metadata has the endpoint", "archive-api" in task.metadata()["api_endpoint"])
        check("metadata has the unit", task.metadata()["unit"] == "mm")
        print(f"        first 3 values: {task.series.values[:3]}")
        print(f"        first timestamp: {task.series.timestamps[0].isoformat()}")

        print("\n[2] Store in the repository")
        repo = InMemoryRainfallRepository()
        repo.add_station(task.build_station())
        for observation in task.build_observations():
            repo.add_observation(observation)
        repo.update_metadata(task.metadata())
        check("station stored", repo.station_count() == 1)
        check("observations stored", repo.observation_count() == 10, f"got {repo.observation_count()}")
        check("metadata stored", repo.metadata().get("model") == "era5")

        print("\n[3] Export to CSV")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live.csv")
            export_dataset_to_csv(repo.to_dataset(), path)
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            check("file written", os.path.exists(path))
            check("metadata block present", "# source: open-meteo" in text)
            check("10 data rows", len([l for l in text.splitlines() if l.startswith("OM_")]) == 10)
            print("        first data row:", [
                l for l in text.splitlines() if l.startswith("OM_")
            ][0])

    print("\n[4] Hourly download, ERA5-Land")
    hourly = DownloadTask(
        latitude=-6.2,
        longitude=106.8,
        start_date=dt.date(2024, 1, 1),
        end_date=dt.date(2024, 1, 2),
        model="era5_land",
        interval="hourly",
        timezone="Asia/Jakarta",
    )
    ok = hourly.run()
    check("hourly task.run() succeeded", ok, f"error={hourly.error}")
    if ok:
        check("48 hourly records", len(hourly.series) == 48, f"got {len(hourly.series)}")
        check("interval is hourly", hourly.series.interval.value == "hourly")

    print("\n[4b] Monthly download, ERA5")
    monthly = DownloadTask(
        latitude=-6.2,
        longitude=106.8,
        start_date=dt.date(2024, 1, 1),
        end_date=dt.date(2024, 3, 31),
        model="era5",
        interval="monthly",
        timezone="Asia/Jakarta",
    )
    ok = monthly.run()
    check("monthly task.run() succeeded", ok, f"error={monthly.error}")
    if ok:
        check("3 monthly records", len(monthly.series) == 3, f"got {len(monthly.series)}")
        check("interval is monthly", monthly.series.interval.value == "monthly")
        check(
            "monthly timestamps are the first of the month in local time",
            all(
                (moment + dt.timedelta(hours=7)).day == 1
                for moment in monthly.series.timestamps
            ),
            f"got {[m.isoformat() for m in monthly.series.timestamps]}",
        )
        check(
            "monthly metadata records the aggregation",
            monthly.metadata().get("monthly_aggregation") == "maximum daily rainfall",
        )
        observations = monthly.build_observations()
        check("monthly observations carry the monthly interval",
              all(o.interval.value == "monthly" for o in observations))
        print(f"        monthly values: {monthly.series.values}")

        # The monthly value must equal the max daily value of that month.
        daily = DownloadTask(
            latitude=-6.2,
            longitude=106.8,
            start_date=dt.date(2024, 1, 1),
            end_date=dt.date(2024, 3, 31),
            model="era5",
            interval="daily",
            timezone="Asia/Jakarta",
        )
        if daily.run():
            january = [
                value
                for moment, value in zip(daily.series.timestamps, daily.series.values)
                if moment.month == 1 and value is not None
            ]
            check(
                "monthly January equals the max daily January",
                abs(monthly.series.values[0] - max(january)) < 1e-6,
                f"monthly={monthly.series.values[0]} max_daily={max(january)}",
            )

    print("\n[5] Error path: out-of-range dates")
    bad = DownloadTask(
        latitude=-6.2,
        longitude=106.8,
        start_date=dt.date(1930, 1, 1),
        end_date=dt.date(1930, 1, 5),
    )
    ok = bad.run()
    check("out-of-range request fails", not ok)
    check(
        "error message is useful",
        "out of allowed range" in (bad.error or ""),
        f"got {bad.error!r}",
    )

    print("\n[5b] Error path: malformed date")
    malformed = DownloadTask(
        latitude=-6.2,
        longitude=106.8,
        start_date=dt.date(1800, 1, 1),
        end_date=dt.date(1800, 1, 5),
    )
    ok = malformed.run()
    check("malformed date fails", not ok)
    check(
        "malformed date error is useful",
        "rejected the request" in (malformed.error or ""),
        f"got {malformed.error!r}",
    )

    print("\n[6] Error path: invalid model")
    invalid = DownloadTask(
        latitude=-6.2,
        longitude=106.8,
        start_date=dt.date(2024, 1, 1),
        end_date=dt.date(2024, 1, 5),
        model="not_a_model",
    )
    ok = invalid.run()
    check("invalid model fails", not ok)
    check("error names the model", "not_a_model" in (invalid.error or ""), f"got {invalid.error!r}")

except Exception:
    import traceback

    traceback.print_exc()
    failures.append("unhandled exception")
finally:
    app.exitQgis()

print("\n" + "=" * 60)
if failures:
    print(f"FAILED: {len(failures)} check(s)")
    for item in failures:
        print(f"  - {item}")
    sys.exit(1)
print("ALL LIVE CHECKS PASSED")
sys.exit(0)
