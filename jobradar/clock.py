"""All times are UTC.

One report covers one UTC day. The sites are read at 23:00 and the email goes out at 00:00,
the moment the day ends.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone


def now() -> datetime:
    return datetime.now(timezone.utc)


def report_day(moment: datetime) -> date:
    """The day that a run at `moment` reports on.

    From 22:00 on, that is the day about to end. Before 22:00 the run is late, or somebody
    started it by hand, and it reports on the day before.
    """
    return (moment + timedelta(hours=2)).date() - timedelta(days=1)


def send_time(day: date) -> datetime:
    """Midnight at the end of `day`."""
    return datetime.combine(day + timedelta(days=1), time(0), tzinfo=timezone.utc)
