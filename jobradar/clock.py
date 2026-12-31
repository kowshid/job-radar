"""When the nightly run happens, and which day it is about.

The career pages are read at 06:00 UTC and the emails go out at 07:00 UTC, all year round. That is between
22:00 and 03:00 in the US. So one report covers the day that is ending there, or has just ended: the report
made on December 31 is about December 30.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

# In UTC. deploy/install.sh puts them into the timers. Both have to be between 01:00 and noon, the first one first.
READ_AT, SEND_AT = time(6), time(7)


def now() -> datetime:
    return datetime.now(timezone.utc)


def us_day(moment: datetime) -> date:
    """The day on the west coast of the US, where it ends last. UTC is one day ahead of it for a third of the day."""
    return (moment - timedelta(hours=8)).date()


def report_day(moment: datetime) -> date:
    """The day that a run at `moment` reports on.

    From an hour before the reading on, that is yesterday. Before that, the run is a late one for the last
    report, or somebody started it by hand.
    """
    return (moment - timedelta(hours=READ_AT.hour - 1)).date() - timedelta(days=1)


def send_time(day: date) -> datetime:
    """When the email about `day` goes out."""
    return datetime.combine(day + timedelta(days=1), SEND_AT, tzinfo=timezone.utc)
