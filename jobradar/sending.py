"""Decides which reports to send, and waits for midnight UTC."""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from collections.abc import Callable

from . import clock
from .mailer import Mailbox, MailError
from .store import Store
from .text import count

WAIT_AT_MOST = timedelta(minutes=15)
CATCH_UP = 3  # days: an email that failed is tried again on the next nights


class NoReport(Exception):
    pass


def send_reports(
    store: Store,
    subscribers: list[str],
    open_mailbox: Callable[[], Mailbox],
    now: Callable[[], datetime] = clock.now,
    sleep: Callable[[float], None] = time.sleep,
) -> list[str]:
    """Send every report that is due. Returns lines that say what happened."""
    today = clock.report_day(now())
    done = []
    for report in store.reports():
        day = date.fromisoformat(report["day"])
        if report["done"] or not today - timedelta(days=CATCH_UP) <= day <= today:
            continue
        wait = clock.send_time(day) - now()
        if wait > WAIT_AT_MOST:
            done.append(f"The report for {day} is not due before {clock.send_time(day):%H:%M} UTC.")
            continue
        with open_mailbox() as mailbox:
            wait = clock.send_time(day) - now()
            if wait > timedelta(0):
                print(
                    f"Ready. Waiting {wait.total_seconds():.0f} seconds for {clock.send_time(day):%H:%M} UTC.",
                    flush=True,
                )
                sleep(wait.total_seconds())
            done.append(_send(report, subscribers, store, mailbox, now))

    if not store.load_report(today):
        raise NoReport(f"There is no report for {today}. Look at the last Collect jobs run to see why.")
    return done or [f"The report for {today} was already sent."]


def _send(report: dict, subscribers: list[str], store: Store, mailbox: Mailbox, now: Callable[[], datetime]) -> str:
    """Send to everybody, and remember who got it, so that trying again never sends it twice.

    Everybody can read the report, so it says "2" for the second subscriber, and not the address.
    """
    failed = []
    for number, address in enumerate(subscribers, 1):
        if str(number) in report["sent"]:
            continue
        try:
            mailbox.send(mailbox.report_message(report, address))
        except MailError as error:
            failed.append(f"Subscriber {number}: {error}")
            continue
        report["sent"][str(number)] = now().isoformat(timespec="seconds")
        store.save_report(report)
    if failed:
        raise MailError("\n".join(failed))
    report["done"] = True
    store.save_report(report)
    return f"Sent the report for {report['day']} to {count(len(report['sent']), 'subscriber')}."
