"""Decides which reports to send, and remembers who got them."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta

from . import clock, config, lists
from .mailer import Mailbox, MailError
from .store import Store
from .text import count

CATCH_UP = 3  # days: an email that failed is tried again on the next nights


class NoReport(Exception):
    pass


def send_reports(
    store: Store,
    subscribers: list[str],
    open_mailbox: Callable[[], Mailbox],
    now: Callable[[], datetime] = clock.now,
) -> list[str]:
    """Send every report that is due, one email for each list. Returns lines that say what happened."""
    today = clock.report_day(now())
    if now() < clock.send_time(today):
        return [f"The email for {today} is not due before {clock.send_time(today):%H:%M} UTC."]
    names = [name for name in lists.names(store.lists_folder) if store.nights(name)]
    if not any(store.load_report(name, today) for name in names):
        raise NoReport(f"There is no report for {today}. `journalctl -u job-radar-collect` shows why.")

    waiting = []
    for name in names:
        for day in store.nights(name):
            if date.fromisoformat(day) >= today - timedelta(days=CATCH_UP):
                report = store.load_report(name, day)
                if not report["done"]:
                    waiting.append((name, report))
    if not waiting:
        return [f"The emails for {today} were already sent."]
    failed, done, settings = [], [], config.load(store.config_file)
    with open_mailbox() as mailbox:
        for name, report in waiting:
            problems = _send(name, report, settings, subscribers, store, mailbox, now)
            failed += problems
            if not problems:
                number = count(len(report["sent"]), "subscriber")
                done.append(f"Sent {report['list']} for {report['day']} to {number}.")
    if failed:
        raise MailError("\n".join([*done, *failed]))
    return done


def _send(
    name: str,
    report: dict,
    settings: config.Config,
    subscribers: list[str],
    store: Store,
    mailbox: Mailbox,
    now: Callable[[], datetime],
) -> list[str]:
    """Send to everybody, and remember who got it, so that trying again never sends it twice."""
    failed = []
    for address in subscribers:
        if address in report["sent"]:
            continue
        try:
            mailbox.send(mailbox.report_message(report, settings, address))
        except MailError as error:
            failed.append(f"{report['list']} to {address}: {error}")
            continue
        report["sent"][address] = now().isoformat(timespec="seconds")
        store.save_report(name, report)
    if not failed:
        report["done"] = True
        store.save_report(name, report)
    return failed
