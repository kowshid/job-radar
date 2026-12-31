import smtplib
from datetime import datetime, timezone

import pytest

from jobradar import cli, files, mailer, render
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
        "list": "Michigan",
        "only_us": True,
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
        ({}, "Michigan: No new jobs - 29 Dec 2026"),
        ({"jobs": [job()]}, "Michigan: 1 matching job - 29 Dec 2026"),
        ({"jobs": [job(), job(), job(match=False)]}, "Michigan: 2 matching jobs and 1 other - 29 Dec 2026"),
        ({"jobs": [job(match=False)] * 2}, "Michigan: No matching jobs, 2 others - 29 Dec 2026"),
        ({"problems": [{"company": "A", "url": "", "problem": "x"}] * 2}, "Michigan: Job check failed - 29 Dec 2026"),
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
    assert name == "new-jobs-michigan-2026-12-29.csv"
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
    return gmail


SUBSCRIBERS = ["me@example.com", "friend@example.org"]


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path)
    for name in ("dc", "michigan"):
        files.write(store.lists_folder / f"{name}.txt", "")
    files.write(store.private / "gmail.txt", "me@example.com\nabcd efgh ijkl mnop\n", private=True)
    files.write(store.subscribers_file, "# the two of us\nMe@example.com\nfriend@example.org\n")
    return store


def send(store, *moment, subscribers=SUBSCRIBERS):
    now = datetime(*moment, tzinfo=timezone.utc)
    return send_reports(store, subscribers, lambda: Mailbox.from_file(store.private / "gmail.txt"), lambda: now)


def sent(gmail):
    return [(message["To"].split("@")[0], message["Subject"]) for message in gmail.sent]


def test_one_email_for_each_list_and_each_person(store, gmail):
    store.save_report("michigan", report(jobs=[job()]))
    store.save_report("dc", report(list="DC"))
    assert send(store, 2026, 12, 30, 6, 0, 1) == [
        "Sent DC for 2026-12-29 to 2 subscribers.",
        "Sent Michigan for 2026-12-29 to 2 subscribers.",
    ]
    assert sent(gmail) == [
        ("me", "DC: No new jobs - 29 Dec 2026"),
        ("friend", "DC: No new jobs - 29 Dec 2026"),
        ("me", "Michigan: 1 matching job - 29 Dec 2026"),
        ("friend", "Michigan: 1 matching job - 29 Dec 2026"),
    ]
    message = gmail.sent[2]
    assert message["From"] == "Job Radar <me@example.com>"
    assert [part.get_content_type() for part in message.walk()] == [
        "multipart/mixed",
        "multipart/alternative",
        "text/plain",
        "text/html",
        "text/csv",
    ]
    assert send(store, 2026, 12, 30, 6, 12) == ["The emails for 2026-12-29 were already sent."]
    assert len(gmail.sent) == 4


def test_trying_again_skips_people_who_got_it(store, gmail):
    store.save_report("michigan", report())
    gmail.refuses.add("me@example.com")
    with pytest.raises(MailError, match="Michigan to me@example.com: Gmail did not send it: .*No such user"):
        send(store, 2026, 12, 30, 6, 1)
    gmail.refuses.clear()
    send(store, 2026, 12, 30, 6, 2)
    assert [message["To"] for message in gmail.sent] == ["friend@example.org", "me@example.com"]


def test_missed_night_is_sent_the_next_night(store, gmail):
    for day in ("2026-12-25", "2026-12-28", "2026-12-29"):
        store.save_report("michigan", report(day))
    send(store, 2026, 12, 30, 6, 0)
    assert [message["Subject"][-11:] for message in gmail.sent[::2]] == ["28 Dec 2026", "29 Dec 2026"]


def test_new_subscriber_does_not_get_old_emails(store, gmail):
    store.save_report("michigan", report())
    send(store, 2026, 12, 30, 6, 1, subscribers=["me@example.com"])
    send(store, 2026, 12, 30, 7, 0)
    assert len(gmail.sent) == 1


def test_not_sent_before_its_time(store, gmail):
    store.save_report("michigan", report())
    assert send(store, 2026, 12, 30, 5, 59) == ["The email for 2026-12-29 is not due before 06:00 UTC."]
    assert gmail.sent == []


def test_missing_report_is_an_error(store, gmail):
    store.save_report("michigan", report("2026-12-28"))
    with pytest.raises(NoReport, match="no report for 2026-12-29"):
        send(store, 2026, 12, 30, 6, 12)


def test_wrong_password_is_explained(store, gmail):
    store.save_report("michigan", report())
    gmail.wrong_password = True
    with pytest.raises(MailError, match="Make a new app password"):
        send(store, 2026, 12, 30, 6, 1)


def test_subscribers(store):
    assert mailer.subscribers(store.subscribers_file) == SUBSCRIBERS


@pytest.mark.parametrize(
    "text, message",
    [
        ("", "There are no subscribers yet"),
        ("me@example.com\nfriend.example.org", "friend.example.org is not an email address"),
        ("\n".join(f"friend{number}@example.org" for number in range(6)), "There are 6 subscribers. There can be 5"),
    ],
)
def test_wrong_subscribers_are_explained(store, text, message):
    files.write(store.subscribers_file, text)
    with pytest.raises(MailError, match=message):
        mailer.subscribers(store.subscribers_file)


def test_the_send_command(store, gmail, monkeypatch, capsys):
    monkeypatch.setenv("JOBRADAR_DATA", str(store.folder))
    assert cli.main(["send", "--test"]) == 0
    assert capsys.readouterr().out == "Sent a test email to 2 subscribers.\n"
    assert [message["To"] for message in gmail.sent] == SUBSCRIBERS


def test_the_gmail_command(tmp_path, gmail, monkeypatch, capsys):
    """The account is only saved when it works, and nobody else on the server can read it."""
    monkeypatch.setenv("JOBRADAR_DATA", str(tmp_path))
    monkeypatch.setattr("builtins.input", lambda question: " me@example.com ")
    monkeypatch.setattr(cli, "getpass", lambda question: "abcd efgh ijkl mnop")
    gmail.wrong_password = True
    assert cli.main(["gmail"]) == 1
    assert not (tmp_path / "private/gmail.txt").exists()
    gmail.wrong_password = False
    assert cli.main(["gmail"]) == 0
    assert [message["To"] for message in gmail.sent] == ["me@example.com"]
    assert (tmp_path / "private/gmail.txt").stat().st_mode & 0o777 == 0o600
    assert Mailbox.from_file(tmp_path / "private/gmail.txt").address == "me@example.com"
