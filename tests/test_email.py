import smtplib
from datetime import datetime, timezone

import pytest

from jobradar import cli, files, mailer, render
from jobradar.config import Config, changing
from jobradar.mailer import Mailbox, MailError
from jobradar.sending import NoReport, send_reports
from jobradar.store import Store


CONFIG = Config()


def job(company="Acme", title="DevOps Engineer", place="Remote", number=1):
    url = f"https://acme.com/jobs/{number}"
    return {
        "company": company,
        "title": title,
        "place": place,
        "posted": "2026-12-29",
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
        ({"jobs": [job(), job(), job(title="Nurse")]}, "Michigan: 2 matching jobs and 1 other - 29 Dec 2026"),
        ({"jobs": [job(title="Nurse")] * 2}, "Michigan: No matching jobs, 2 others - 29 Dec 2026"),
        ({"problems": [{"company": "A", "url": "", "problem": "x"}] * 2}, "Michigan: Job check failed - 29 Dec 2026"),
    ],
)
def test_subject(parts, expected):
    assert render.subject(report(**parts), CONFIG) == expected


def test_sections_come_in_the_order_of_the_settings():
    titles = ["Cloud Engineer", "Welder", "Data Analyst", "Software Engineer", "SRE", "Cybersecurity Analyst"]
    some = report(jobs=[job(title=title, number=number) for number, title in enumerate(titles)])
    words = render.text(some, CONFIG)
    assert "Software 1, DevOps (cloud) 2, Data 1, Cyber security 1" in words
    order = [
        "SOFTWARE: 1",
        "Software Engineer",
        "DEVOPS (CLOUD): 2",
        "Cloud Engineer",
        "SRE",
        "DATA: 1",
        "Data Analyst",
    ]
    order += ["CYBER SECURITY: 1", "Cybersecurity Analyst", "OTHER NEW JOBS", "Acme: 1"]
    places = [words.index(part, words.index("SOFTWARE: 1")) for part in order]
    assert places == sorted(places)
    assert "\nIT: " not in words  # nothing for this one
    page = render.html(some, CONFIG)
    headings = [heading.split("<")[0].strip() for heading in page.split('line-height:1.3">')[1:]]
    assert headings == ["Software", "DevOps (cloud)", "Data", "Cyber security", "Other new jobs"]
    assert "Welder" not in words + page


def test_a_new_title_counts_for_a_report_that_is_there_already():
    nurse = report(jobs=[job(title="Nurse")])
    assert render.headline(nurse, CONFIG) == "No matching jobs, 1 other"
    assert render.headline(nurse, Config({"Health": ["nurse"]})) == "1 matching job"


def test_same_title_in_several_places_is_shown_once():
    jobs = [job(place=place, number=n) for n, place in enumerate(["Brno", "Prague", "Slovakia"])]
    page = render.html(report(jobs=jobs), CONFIG)
    assert page.count(">DevOps Engineer</a>") == 1
    assert all(place in page for place in ["Brno", "Prague", "Slovakia"])


def test_every_section_is_in_both_versions():
    full = report(
        jobs=[job(), job(company="Hospital", title="Nurse")],
        quiet=[{"company": "Quiet Co", "url": "https://q.com", "days": 9}],
        problems=[{"company": "Broken Co", "url": "https://b.com", "problem": "the site took too long to answer"}],
        started=[{"company": "New Co", "url": "https://n.com", "open_jobs": 12}],
        cut=[
            {"company": "Big Co", "url": "https://big.com", "new": 135, "or_more": False},
            {"company": "Huge Co", "url": "https://huge.com", "new": 100, "or_more": True},
        ],
    )
    for version in (render.html(full, CONFIG), render.text(full, CONFIG)):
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
            jobs=[job(title='DevOps <script>alert("x")</script>')],
            quiet=[{"company": "<b>", "url": "javascript:x", "days": 8}],
        ),
        CONFIG,
    )
    assert "<script>" not in page and "<b>" not in page and "javascript:" not in page


def test_big_day_stays_small_enough_for_gmail():
    kinds = ("Software", "Cloud", "Data", "Forklift")
    jobs = [job(f"Company {n % 90}", f"{kinds[n % 4]} Engineer number {n}", number=n) for n in range(3000)]
    quiet = [{"company": f"A company with a long name {n}", "url": "https://q.com", "days": 8} for n in range(600)]
    page = render.html(report(jobs=sorted(jobs, key=lambda item: item["company"]), quiet=quiet), CONFIG)
    assert len(page.encode()) < render.GMAIL_CUTS_AT
    assert page.count("more are in the attached file") == 3  # every section shows some of its jobs


def test_attachment_has_every_new_job_and_no_formulas():
    name, content = render.attachment(report(jobs=[job(), job(title="=HYPERLINK(1)")]), CONFIG)
    assert name == "new-jobs-michigan-2026-12-29.csv"
    head, first, second = content.splitlines()
    assert head == "section,company,title,place,posted,link"
    assert first == "DevOps (cloud),Acme,DevOps Engineer,Remote,2026-12-29,https://acme.com/jobs/1"
    assert second.startswith(",Acme,'=HYPERLINK(1),")
    assert render.attachment(report(), CONFIG) is None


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
    assert send(store, 2026, 12, 30, 7, 0, 1) == [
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
    assert send(store, 2026, 12, 30, 7, 12) == ["The emails for 2026-12-29 were already sent."]
    assert len(gmail.sent) == 4


def test_trying_again_skips_people_who_got_it(store, gmail):
    store.save_report("michigan", report())
    gmail.refuses.add("me@example.com")
    with pytest.raises(MailError, match="Michigan to me@example.com: Gmail did not send it: .*No such user"):
        send(store, 2026, 12, 30, 7, 1)
    gmail.refuses.clear()
    send(store, 2026, 12, 30, 7, 2)
    assert [message["To"] for message in gmail.sent] == ["friend@example.org", "me@example.com"]


def test_missed_night_is_sent_the_next_night(store, gmail):
    for day in ("2026-12-25", "2026-12-28", "2026-12-29"):
        store.save_report("michigan", report(day))
    send(store, 2026, 12, 30, 7, 0)
    assert [message["Subject"][-11:] for message in gmail.sent[::2]] == ["28 Dec 2026", "29 Dec 2026"]


def test_new_subscriber_does_not_get_old_emails(store, gmail):
    store.save_report("michigan", report())
    send(store, 2026, 12, 30, 7, 1, subscribers=["me@example.com"])
    send(store, 2026, 12, 30, 8, 0)
    assert len(gmail.sent) == 1


def test_not_sent_before_its_time(store, gmail):
    store.save_report("michigan", report())
    assert send(store, 2026, 12, 30, 6, 59) == ["The email for 2026-12-29 is not due before 07:00 UTC."]
    assert gmail.sent == []


def test_missing_report_is_an_error(store, gmail):
    store.save_report("michigan", report("2026-12-28"))
    with pytest.raises(NoReport, match="no report for 2026-12-29"):
        send(store, 2026, 12, 30, 7, 12)


def test_wrong_password_is_explained(store, gmail):
    store.save_report("michigan", report())
    gmail.wrong_password = True
    with pytest.raises(MailError, match="Make a new app password"):
        send(store, 2026, 12, 30, 7, 1)


def test_the_email_uses_the_settings(store, gmail):
    with changing(store.config_file) as settings:
        settings.sections = {"Health": ["nurse"]}
    store.save_report("michigan", report(jobs=[job(), job(title="Nurse")]))
    send(store, 2026, 12, 30, 7, 1)
    assert gmail.sent[0]["Subject"] == "Michigan: 1 matching job and 1 other - 29 Dec 2026"
    assert "HEALTH: 1" in gmail.sent[0].get_body(("plain",)).get_content()


def test_subscribers(store):
    assert mailer.subscribers(store.subscribers_file) == SUBSCRIBERS


def test_adding_and_removing_subscribers(store):
    path = store.subscribers_file
    assert mailer.subscribe(path, " New@Example.com ")[-1] == "new@example.com"
    for wrong, message in (("nobody", "not an email address: nobody"), ("ME@example.com", "gets the emails already")):
        with pytest.raises(MailError, match=message):
            mailer.subscribe(path, wrong)
    mailer.subscribe(path, "four@example.com")
    mailer.subscribe(path, "five@example.com")
    with pytest.raises(MailError, match="There can be 5 subscribers. Remove one first."):
        mailer.subscribe(path, "six@example.com")
    assert mailer.unsubscribe(path, "me@example.com")[0] == "friend@example.org"
    assert mailer.subscribers(path) == ["friend@example.org", "new@example.com", "four@example.com", "five@example.com"]


@pytest.mark.parametrize(
    "text, message",
    [
        ("", "There are no subscribers yet"),
        ("me@example.com\nfriend.example.org", "not an email address: friend.example.org"),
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
