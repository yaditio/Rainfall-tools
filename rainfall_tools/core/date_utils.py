"""Date and time parsing helpers.

Importers receive dates in many shapes: ISO strings, ``dd/mm/yyyy``, Excel serial
numbers, and so on. These helpers centralise the parsing rules so that every
importer behaves consistently.

All functions are free of QGIS imports and can be unit tested directly.
"""

from __future__ import annotations

import datetime as _dt
import re
from typing import Iterable, Optional

#: Date formats tried in order when parsing ambiguous strings.
#: Day-first formats come before month-first because the plugin targets
#: Indonesian and European datasets where ``dd/mm/yyyy`` is the norm.
_DATE_FORMATS: tuple[str, ...] = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y-%m",
    "%Y/%m",
    "%Y%m%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%d.%m.%Y",
    "%d-%m-%y",
    "%d/%m/%y",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y %H:%M:%S",
    "%d-%m-%Y %H:%M",
    "%d-%m-%Y %H:%M:%S",
    "%m/%d/%Y",
    "%m/%d/%Y %H:%M",
    "%m/%d/%Y %H:%M:%S",
    "%d %b %Y",
    "%d %B %Y",
    "%b %d %Y",
    "%B %d %Y",
)

#: Excel's day-zero. Excel serial 1 is 1900-01-01, but Excel incorrectly treats
#: 1900 as a leap year, so serials above 59 are offset by one day.
_EXCEL_EPOCH = _dt.datetime(1899, 12, 30)


def parse_datetime(value: object) -> Optional[_dt.datetime]:
    """Parse a value into a naive :class:`datetime.datetime`.

    Accepts :class:`datetime.datetime`, :class:`datetime.date`, ISO-8601 strings,
    common day-first and month-first date strings, and Excel serial numbers.

    :returns: A naive datetime, or ``None`` when the value is empty.
    :raises ValueError: when the value cannot be interpreted as a date.
    """
    if value is None:
        return None

    if isinstance(value, _dt.datetime):
        return value.replace(tzinfo=None) if value.tzinfo else value
    if isinstance(value, _dt.date):
        return _dt.datetime(value.year, value.month, value.day)

    if isinstance(value, bool):
        raise ValueError(f"Boolean is not a valid date: {value!r}")

    if isinstance(value, (int, float)):
        return _from_excel_serial(float(value))

    text = str(value).strip()
    if not text:
        return None

    # Normalise a trailing Z and collapse repeated whitespace.
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    text = re.sub(r"\s+", " ", text)

    # Try ISO-8601 first; it handles timezone offsets correctly.
    try:
        parsed = _dt.datetime.fromisoformat(text)
        return parsed.replace(tzinfo=None) if parsed.tzinfo else parsed
    except ValueError:
        pass

    for fmt in _DATE_FORMATS:
        try:
            return _dt.datetime.strptime(text, fmt)
        except ValueError:
            continue

    # A bare year, e.g. "2020".
    if re.fullmatch(r"\d{4}", text):
        return _dt.datetime(int(text), 1, 1)

    raise ValueError(f"Unrecognised date format: {value!r}")


def parse_date(value: object) -> Optional[_dt.date]:
    """Parse a value into a :class:`datetime.date`.

    :returns: A date, or ``None`` when the value is empty.
    :raises ValueError: when the value cannot be interpreted as a date.
    """
    moment = parse_datetime(value)
    return moment.date() if moment is not None else None


def _from_excel_serial(serial: float) -> _dt.datetime:
    """Convert an Excel serial date number into a datetime."""
    if serial <= 0:
        raise ValueError(f"Excel serial must be positive: {serial}")
    # Serials below 60 predate the phantom 1900-02-29.
    offset = 1 if serial < 60 else 0
    try:
        return _EXCEL_EPOCH + _dt.timedelta(days=serial - offset)
    except OverflowError as exc:
        raise ValueError(f"Excel serial out of range: {serial}") from exc


def to_excel_serial(moment: _dt.datetime) -> float:
    """Convert a datetime into an Excel serial date number."""
    delta = moment - _EXCEL_EPOCH
    serial = delta.total_seconds() / 86400.0
    if serial < 60:
        serial += 1
    return serial


def format_iso_date(moment: Optional[_dt.datetime]) -> str:
    """Format a datetime as ``YYYY-MM-DD``, or an empty string when ``None``."""
    return moment.strftime("%Y-%m-%d") if moment is not None else ""


def format_iso_datetime(moment: Optional[_dt.datetime]) -> str:
    """Format a datetime as ISO-8601, or an empty string when ``None``."""
    return moment.isoformat() if moment is not None else ""


def date_range(
    start: _dt.date, end: _dt.date
) -> Iterable[_dt.date]:
    """Yield every date from ``start`` to ``end`` inclusive.

    :raises ValueError: when ``end`` precedes ``start``.
    """
    if end < start:
        raise ValueError(f"End date {end} precedes start date {start}")
    current = start
    while current <= end:
        yield current
        current += _dt.timedelta(days=1)


def is_valid_range(start: object, end: object) -> bool:
    """Return ``True`` when both values parse and ``start <= end``."""
    try:
        start_dt = parse_datetime(start)
        end_dt = parse_datetime(end)
    except ValueError:
        return False
    if start_dt is None or end_dt is None:
        return False
    return start_dt <= end_dt


def normalise_to_utc(moment: _dt.datetime) -> _dt.datetime:
    """Return ``moment`` as a timezone-aware UTC datetime.

    Naive datetimes are assumed to already be UTC.
    """
    if moment.tzinfo is None:
        return moment.replace(tzinfo=_dt.timezone.utc)
    return moment.astimezone(_dt.timezone.utc)
