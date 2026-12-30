import smtplib
from datetime import datetime, timedelta, timezone

import pytest

from jobradar import cli, mailer, render
from jobradar.mailer import Mailbox, MailError
from jobradar.sending import NoReport, send_reports
from jobradar.store import Store


def job(company="Acme", title="DevOps Engineer", match=True, place="Remote", number=1):
    url = f"https://acme.com/jobs/{number}"
    return {
        "company": company,
        "title": title,
        "place": place,
        "posted": "2026-12-29",
        "match": match,
        "url": url,
        "link": "https://acme.com",
    }


def report(day="2026-12-29", **parts):
    empty = {
        "links": 2,
        "open_jobs": 2215,
        "quiet_days": 7,
        "jobs": [],
        "started": [],
        "quiet": [],
        "problems": [],
        "cut": [],
        "most_per_site": 100,
        "sent": {},
        "done": False,
    }
    return {"day": day, **empty, **parts}


@pytest.mark.parametrize(
    "parts, expected",
    [
        ({}, "No new jobs - 29 Dec 2026"),
        ({"jobs": [job()]}, "1 matching job - 29 Dec 2026"),
        ({"jobs": [job(), job(), job(match=False)]}, "2 matching jobs and 1 other - 29 Dec 2026"),
        ({"jobs": [job(match=False)] * 2}, "No matching jobs, 2 others - 29 Dec 2026"),
        ({"problems": [{"company": "A", "url": "", "problem": "x"}] * 2}, "Job check failed - 29 Dec 2026"),
    ],
)
def test_subject(parts, expected):
    assert render.subject(report(**parts)) == expected


def test_same_title_in_several_places_is_shown_once():
    jobs = [job(place=place, number=n) for n, place in enumerate(["Brno", "Prague", "Slovakia"])]
    page = render.html(report(jobs=jobs))
    assert page.count(">DevOps Engineer</a>") == 1
    assert all(place in page for place in ["Brno", "Prague", "Slovakia"])


def test_every_section_is_in_both_versions():
    full = report(
        jobs=[job(), job(company="Hospital", title="Nurse", match=False)],
        quiet=[{"company": "Quiet Co", "url": "https://q.com", "days": 9}],
        problems=[{"company": "Broken Co", "url": "https://b.com", "problem": "the site took too long to answer"}],
        started=[{"company": "New Co", "url": "https://n.com", "open_jobs": 12}],
        cut=[
            {"company": "Big Co", "url": "https://big.com", "new": 135, "or_more": False},
            {"company": "Huge Co", "url": "https://huge.com", "new": 100, "or_more": True},
        ],
    )
    for version in (render.html(full), render.text(full)):
        for words in (
            "DevOps Engineer",
            "Hospital",
            "Quiet Co",
            "9 days",
            "Broken Co",
            "took too long",
            "New Co",
            "12 open jobs",
        ):
            assert words in version
        assert "more than 100 new jobs" in version.lower()
        assert "Big Co" in version and "135" in version and "100 or more" in version


def test_text_from_sites_cannot_change_the_email():
    page = render.html(
        report(
            jobs=[job(title='<script>alert("x")</script>')],
            quiet=[{"company": "<b>", "url": "javascript:x", "days": 8}],
        )
    )
    assert "<script>" not in page and "<b>" not in page and "javascript:" not in page


def test_big_day_stays_small_enough_for_gmail():
    jobs = [job(company=f"Company {n % 90}", title=f"Software Engineer number {n}", number=n) for n in range(3000)]
    quiet = [{"company": f"A company with a long name {n}", "url": "https://q.com", "days": 8} for n in range(600)]
    page = render.html(report(jobs=sorted(jobs, key=lambda item: item["company"]), quiet=quiet))
    assert len(page.encode()) < render.GMAIL_CUTS_AT
    assert "more are in the attached file" in page


def test_attachment_has_every_new_job_and_no_formulas():
    name, content = render.attachment(report(jobs=[job(), job(title="=HYPERLINK(1)", match=False)]))
    assert name == "new-jobs-2026-12-29.csv"
    assert len(content.splitlines()) == 3
    assert "'=HYPERLINK" in content
    assert render.attachment(report()) is None


class FakeGmail:
    """Stands in for smtplib.SMTP."""

    sent = []
    refuses = set()
    wrong_password = False

    def __init__(self, host, port, timeout):
        assert (host, port) == ("smtp.gmail.com", 587)

    def starttls(self, context):
        assert context.check_hostname

    def login(self, address, password):
        assert (address, password) == ("me@example.com", "abcdefghijklmnop")
        if self.wrong_password:
            raise smtplib.SMTPAuthenticationError(535, b"no")

    def send_message(self, message):
        if (to := message["To"]) in self.refuses:
            raise smtplib.SMTPRecipientsRefused({to: (550, f"5.1.1 <{to}> No such user".encode())})
        self.sent.append(message)

    def quit(self):
        pass


@pytest.fixture
def gmail(monkeypatch):
    gmail = type("Gmail", (FakeGmail,), {"sent": [], "refuses": set()})
    monkeypatch.setattr(mailer.smtplib, "SMTP", gmail)
    monkeypatch.setenv("GMAIL_ADDRESS", "me@example.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "abcd efgh ijkl mnop")
    return gmail


SUBSCRIBERS = ["me@example.com", "friend@example.org"]


class Clock:
    """A clock that jumps ahead when the program sleeps."""

    def __init__(self, *parts):
        self.time = datetime(*parts, tzinfo=timezone.utc)
        self.slept = 0

    def now(self):
        return self.time

    def sleep(self, seconds):
        self.slept += seconds
        self.time += timedelta(seconds=seconds)


def send(store, clock, subscribers=SUBSCRIBERS):
    return send_reports(store, subscribers, Mailbox.from_environment, clock.now, clock.sleep)


def test_waits_for_midnight_and_sends_one_email_each(tmp_path, gmail):
    store, clock = Store(tmp_path), Clock(2026, 12, 29, 23, 57, 30)
    store.save_report(report(jobs=[job()]))
    assert send(store, clock) == ["Sent the report for 2026-12-29 to 2 subscribers."]
    assert clock.slept == 150
    assert [message["To"] for message in gmail.sent] == ["me@example.com", "friend@example.org"]
    message = gmail.sent[0]
    assert message["From"] == "Job Radar <me@example.com>"
    assert message["Subject"] == "1 matching job - 29 Dec 2026"
    assert [part.get_content_type() for part in message.walk()] == [
        "multipart/mixed",
        "multipart/alternative",
        "text/plain",
        "text/html",
        "text/csv",
    ]


def test_backup_run_does_not_send_again(tmp_path, gmail):
    store = Store(tmp_path)
    store.save_report(report())
    send(store, Clock(2026, 12, 29, 23, 58))
    assert send(store, Clock(2026, 12, 30, 0, 12)) == ["The report for 2026-12-29 was already sent."]
    assert len(gmail.sent) == 2


def test_trying_again_skips_people_who_got_it(tmp_path, gmail):
    store, clock = Store(tmp_path), Clock(2026, 12, 30, 0, 1)
    store.save_report(report())
    gmail.refuses.add("me@example.com")
    with pytest.raises(MailError, match="Subscriber 1: Gmail did not send it: .*No such user") as error:
        send(store, clock)
    assert "@" not in str(error.value)
    gmail.refuses.clear()
    send(store, clock)
    assert [message["To"] for message in gmail.sent] == ["friend@example.org", "me@example.com"]


def test_missed_night_is_sent_the_next_night(tmp_path, gmail):
    store = Store(tmp_path)
    store.save_report(report("2026-12-28"))
    store.save_report(report("2026-12-29"))
    send(store, Clock(2026, 12, 29, 23, 59, 59))
    assert [message["Subject"][-11:] for message in gmail.sent[::2]] == ["28 Dec 2026", "29 Dec 2026"]


def test_new_subscriber_does_not_get_old_emails(tmp_path, gmail):
    store = Store(tmp_path)
    store.save_report(report())
    send(store, Clock(2026, 12, 30, 0, 1), ["me@example.com"])
    send(store, Clock(2026, 12, 30, 1, 0))
    assert len(gmail.sent) == 1


def test_not_sent_before_its_time(tmp_path, gmail):
    store = Store(tmp_path)
    store.save_report(report())
    assert send(store, Clock(2026, 12, 29, 22, 30)) == ["The report for 2026-12-29 is not due before 00:00 UTC."]
    assert gmail.sent == []


def test_missing_report_is_an_error(tmp_path, gmail):
    with pytest.raises(NoReport, match="no report for 2026-12-29"):
        send(Store(tmp_path), Clock(2026, 12, 30, 0, 12))


def test_wrong_password_is_explained(tmp_path, gmail):
    store = Store(tmp_path)
    store.save_report(report())
    gmail.wrong_password = True
    with pytest.raises(MailError, match="Make a new app password"):
        send(store, Clock(2026, 12, 30, 0, 1))


def test_saved_reports_have_no_addresses(tmp_path, gmail):
    """The repo is public, so what is saved in it may only say how many people got the email."""
    store = Store(tmp_path)
    store.save_report(report(jobs=[job()]))
    send(store, Clock(2026, 12, 30, 0, 1))
    (saved,) = store.reports_folder.iterdir()
    assert "@" not in saved.read_text()
    assert list(store.reports()[0]["sent"]) == ["1", "2"]


@pytest.mark.parametrize(
    "secret, addresses",
    [
        ("me@example.com", ["me@example.com"]),
        ("me@example.com, friend@example.org", ["me@example.com", "friend@example.org"]),
        (" me@example.com;friend@example.org\nme@example.com,\n", ["me@example.com", "friend@example.org"]),
    ],
)
def test_subscribers(monkeypatch, secret, addresses):
    monkeypatch.setenv("SUBSCRIBERS", secret)
    assert mailer.subscribers() == addresses


@pytest.mark.parametrize(
    "secret, message",
    [
        ("", "is not set"),
        (" , ", "is not set"),
        ("me@example.com, friend.example.org", "Number 2 in SUBSCRIBERS"),
        (", ".join(f"friend{number}@example.org" for number in range(6)), "has 6 addresses. It can have 5"),
    ],
)
def test_wrong_subscribers_are_explained_without_showing_them(monkeypatch, secret, message):
    monkeypatch.setenv("SUBSCRIBERS", secret)
    with pytest.raises(MailError, match=message) as error:
        mailer.subscribers()
    assert "example" not in str(error.value)


def test_github_hides_the_addresses_before_anything_else(monkeypatch, capsys, gmail):
    monkeypatch.setenv("SUBSCRIBERS", ", ".join(SUBSCRIBERS))
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert cli.main(["send", "--test"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "::add-mask::me@example.com",
        "::add-mask::friend@example.org",
        "Sent a test email to 2 subscribers.",
    ]
    assert [message["To"] for message in gmail.sent] == SUBSCRIBERS
