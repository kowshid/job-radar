"""Plays several nights in a row and checks what each email would say."""

import asyncio
import json
import random
import threading
from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone

import httpx
import pytest

from fake_sites import Internet
from jobradar import cli, clock
from jobradar.collect import collect, look
from jobradar.config import Config
from jobradar.links import Link, load
from jobradar.store import Store

DAY = date(2026, 12, 20)
BOARD = "acme.wd5.myworkdayjobs.com/Careers"
HOSPITAL = Link(f"https://{BOARD}", "Hospital", "workday", BOARD)
STARTUP = Link("https://www.startup.com/jobs", "Startup", "greenhouse", "startup")
CUSTOM = Link("https://custom.com/careers", "Custom")
CARS = Link("https://cars.com/en/jobs", "Cars", "page")


class Nights:
    def __init__(self, folder, links=(HOSPITAL, STARTUP), dates=False):
        self.internet = Internet()
        self.hospital = self.internet.add_workday(dates=dates)
        for number in range(30):
            self.hospital.post(number)
        self.greenhouse = self.internet.add_greenhouse()
        self.greenhouse.post("startup", 1, "Designer", published="2026-12-18T10:00:00Z")
        self.lists = {"michigan": list(links)}
        self.config = Config({"DevOps": ["devops engineer"]}, quiet_days=7)
        self.store = Store(folder)
        self.night = 0

    def run_all(self, **options):
        """One night. Returns the reports of all lists."""
        day = DAY + timedelta(days=self.night)
        self.night += 1
        lists = {name: [replace(link) for link in links] for name, links in self.lists.items()}

        async def one_night():
            async with self.internet.web() as web:
                return await collect(lists, self.config, self.store, day, web, **options)

        return asyncio.run(one_night())

    def run(self, **options):
        return self.run_all(**options)["michigan"]


@pytest.fixture
def nights(tmp_path):
    return Nights(tmp_path)


def titles(report):
    return [(job["company"], job["title"]) for job in report["jobs"]]


def test_first_night_does_not_call_everything_new(nights):
    report = nights.run()
    assert report["jobs"] == []
    assert report["open_jobs"] == 31
    assert [item["company"] for item in report["started"]] == ["Hospital", "Startup"]


def test_first_night_shows_jobs_that_the_site_dates_today(nights):
    nights.greenhouse.post("startup", 2, "DevOps Engineer", published="2026-12-20T09:00:00Z")
    assert titles(nights.run()) == [("Startup", "DevOps Engineer")]


def test_new_job_is_found_once(nights):
    nights.run()
    nights.hospital.post(500, "DevOps Engineer", day="2026-12-21")
    nights.hospital.post(501, "Nurse")
    report = nights.run()
    assert titles(report) == [("Hospital", "DevOps Engineer"), ("Hospital", "Nurse")]
    match = report["jobs"][0]
    # The list hides the day and the working mode, so these came from the job's own record.
    assert (match["posted"], match["place"]) == ("2026-12-21", "Grand Rapids, MI (hybrid)")
    assert nights.run()["jobs"] == []


def test_quiet_after_seven_days(nights):
    nights.run()  # 20 Dec
    nights.hospital.post(500)
    nights.run()  # 21 Dec: a new job at the hospital
    for _ in range(3):
        nights.run()
    # 25 Dec: the startup's last job is from 18 Dec, by its own date.
    assert nights.run()["quiet"] == [{"company": "Startup", "url": STARTUP.url, "days": 7}]
    nights.run()
    assert [item["company"] for item in nights.run()["quiet"]] == ["Startup"]  # 27 Dec
    # 28 Dec: 22 to 28 December are seven full days without a new job at the hospital.
    assert [(item["company"], item["days"]) for item in nights.run()["quiet"]] == [("Startup", 10), ("Hospital", 7)]
    nights.hospital.post(501)
    assert [item["company"] for item in nights.run()["quiet"]] == ["Startup"]


def test_broken_site_is_reported_and_not_called_quiet(nights):
    nights.run()
    nights.hospital.broken = True
    for _ in range(8):
        report = nights.run()
    assert [item["company"] for item in report["quiet"]] == ["Startup"]
    assert report["problems"] == [
        {"company": "Hospital", "url": HOSPITAL.url, "problem": "the site has a problem of its own (503)"}
    ]
    assert report["open_jobs"] == 1
    # Jobs that appeared in the meantime are not lost.
    nights.hospital.broken = False
    nights.hospital.post(500, "DevOps Engineer")
    assert titles(nights.run()) == [("Hospital", "DevOps Engineer")]


def test_site_that_suddenly_shows_nothing_is_a_problem(nights):
    nights.run()
    jobs, nights.hospital.jobs = nights.hospital.jobs, []
    report = nights.run()
    assert report["problems"][0]["problem"] == "it shows no jobs, but had 30 before"
    nights.hospital.jobs = jobs
    assert nights.run()["jobs"] == []


def test_job_that_comes_back_is_not_new(nights):
    nights.run()
    job = nights.hospital.jobs.pop()
    nights.run()
    nights.hospital.jobs.append(job)
    assert nights.run()["jobs"] == []


def test_job_behind_two_links_is_shown_once(tmp_path):
    ticked = Link(f"{HOSPITAL.url}?q=devops", "Hospital IT", "workday", f"{BOARD}?q=devops")
    nights = Nights(tmp_path, links=[HOSPITAL, ticked])
    nights.run()
    nights.hospital.post(500, "DevOps Engineer")
    assert len(nights.run()["jobs"]) == 1


def test_a_link_that_could_not_be_read_is_tried_again(tmp_path):
    nights = Nights(tmp_path, links=[STARTUP, CUSTOM])
    report = nights.run()
    assert report["problems"] == [{"company": "Custom", "url": CUSTOM.url, "problem": "could not connect to the site"}]
    nights.internet.add_page(
        CUSTOM.url, "<h2>Software Engineer</h2><p>Troy, MI</p><h2>Data Analyst</h2><p>Troy, MI</p>"
    )
    report = nights.run()
    assert report["problems"] == []
    assert report["started"] == [{"company": "Custom", "url": CUSTOM.url, "open_jobs": 2}]
    (known,) = [link for link in load(nights.store.links_file).values() if link.company == "Custom"]
    assert known.system == "page"  # so the next night starts with the right reader


def test_removed_link_is_forgotten(nights):
    nights.lists["dc"] = [HOSPITAL]
    nights.run()
    nights.lists = {"michigan": [STARTUP]}
    nights.run()
    assert [path.name for path in nights.store.jobs_folder.iterdir()] == ["greenhouse-startup.tsv"]
    assert [path.name for path in nights.store.reports_folder.iterdir()] == ["michigan"]
    assert list(nights.store.load_status()) == [STARTUP.id]
    assert [link.company for link in load(nights.store.links_file).values()] == ["Startup"]


def test_every_list_gets_its_own_report(nights):
    """A company on two lists is read once. It can have another name on each."""
    nights.lists["dc"] = [replace(HOSPITAL, company="Clinic")]
    nights.lists["empty"] = []
    nights.run_all()
    asked = nights.internet.requests["acme.wd5.myworkdayjobs.com"]
    nights.hospital.post(500, "DevOps Engineer")
    nights.greenhouse.post("startup", 2, "Editor")
    reports = nights.run_all()
    assert {name: titles(report) for name, report in reports.items()} == {
        "michigan": [("Hospital", "DevOps Engineer"), ("Startup", "Editor")],
        "dc": [("Clinic", "DevOps Engineer")],
    }
    assert (reports["dc"]["list"], reports["dc"]["links"], reports["dc"]["open_jobs"]) == ("DC", 1, 31)
    # Two pages of the list, and the new job's own page
    assert nights.internet.requests["acme.wd5.myworkdayjobs.com"] == asked + 3
    assert nights.store.load_report("dc", "2026-12-21")["jobs"] == reports["dc"]["jobs"]


def test_only_jobs_in_the_us(nights):
    nights.run()
    for number, place in enumerate(["Pune, India", "Austin, TX", "", "Remote - Germany", "Remote"], 2):
        nights.greenhouse.post("startup", number, "DevOps Engineer", place=place)
    report = nights.run()
    assert sorted(job["place"] for job in report["jobs"]) == ["", "Austin, TX", "Remote"]
    assert report["open_jobs"] == 30 + 4
    nights.config.only_us = False
    assert nights.run()["open_jobs"] == 30 + 6


def test_a_job_whose_own_page_says_it_is_abroad(nights):
    """The hospital's list does not show the places, and the job's own record does."""
    nights.run()
    nights.hospital.post(500, "DevOps Engineer", place="Pune, India", listed="2 Locations")
    nights.hospital.post(501, "DevOps Engineer", listed="2 Locations")
    assert [job["url"][-3:] for job in nights.run()["jobs"]] == ["501"]


def test_a_company_is_read_right_after_it_was_added(nights):
    told = []

    async def run():
        async with nights.internet.web() as web:
            links = {"michigan": [replace(HOSPITAL), replace(CUSTOM)]}
            await look(links, nights.config, nights.store, web, lambda link, state: told.append(link.name))
            await look(links, nights.config, nights.store, web, lambda link, state: told.append("again"))

    asyncio.run(run())
    assert sorted(told) == ["Custom", "Hospital"]
    status = nights.store.load_status()
    assert (status[HOSPITAL.id].open_jobs, status[HOSPITAL.id].last_ok) == (30, None)
    assert status[CUSTOM.id].problem == "could not connect to the site"
    nights.hospital.post(500, "DevOps Engineer", day="2026-12-20", words="Posted Today")
    report = nights.run()  # the first night is still the first time
    assert [item["company"] for item in report["started"]] == ["Hospital", "Startup"]


def test_reading_twice_keeps_what_the_first_reading_found(nights):
    nights.run()
    nights.greenhouse.post("startup", 2, "DevOps Engineer")
    nights.run()
    nights.night -= 1  # the same night again
    nights.greenhouse.post("startup", 3, "Editor")
    assert titles(nights.run()) == [("Startup", "DevOps Engineer"), ("Startup", "Editor")]


def test_running_out_of_time_skips_no_one_for_good(nights):
    nights.run()
    nights.internet.delay = 0.2
    report = nights.run(minutes=0.05 / 60)
    assert [item["problem"] for item in report["problems"]] == ["there was no time left to read it"] * 2
    nights.internet.delay = 0
    assert nights.run()["problems"] == []


def test_clock(monkeypatch):
    at = lambda *parts: datetime(2026, 12, *parts, tzinfo=timezone.utc)
    assert (clock.READ_AT, clock.SEND_AT) == (time(6), time(7))
    assert clock.report_day(at(31, 6, 0)) == date(2026, 12, 30)
    assert clock.report_day(at(31, 17, 30)) == date(2026, 12, 30)
    assert clock.report_day(at(31, 4, 59)) == date(2026, 12, 29)
    assert clock.report_day(at(31, 5, 0)) == date(2026, 12, 30)
    assert clock.send_time(date(2026, 12, 31)) == datetime(2027, 1, 1, 7, tzinfo=timezone.utc)
    assert (clock.us_day(at(31, 7, 59)), clock.us_day(at(31, 8, 0))) == (date(2026, 12, 30), date(2026, 12, 31))
    assert time(1) <= clock.READ_AT < clock.SEND_AT <= time(12)  # other times need more changes in clock.py

    monkeypatch.setattr(clock, "READ_AT", time(11))
    monkeypatch.setattr(clock, "SEND_AT", time(11, 30))
    assert clock.report_day(at(31, 9, 59)) == date(2026, 12, 29)
    assert clock.report_day(at(31, 11, 0)) == date(2026, 12, 30)
    assert clock.send_time(date(2026, 12, 30)) == at(31, 11, 30)


@pytest.mark.parametrize("hour, shown", [(6, "2026-12-21"), (17, "2026-12-22")])
def test_a_job_is_not_dated_after_the_day_in_the_us(nights, monkeypatch, hour, shown):
    """At 06:00 UTC on December 22, it is still December 21 in most of the US. When a run is late, it can be the 22nd."""
    nights.run()
    monkeypatch.setattr("jobradar.collect.now", lambda: datetime(2026, 12, 22, hour, tzinfo=timezone.utc))
    nights.greenhouse.post("startup", 2, "DevOps Engineer", published="2026-12-22T03:30:00Z")
    (job,) = nights.run()["jobs"]
    assert (job["title"], job["posted"]) == ("DevOps Engineer", shown)


def test_at_most_100_new_jobs_from_one_site(nights):
    nights.run()
    for number in range(100, 230):
        nights.greenhouse.post("startup", number, "Designer", published=f"2026-12-{20 + number // 200}T09:00:00Z")
    for number in range(300, 305):
        nights.greenhouse.post("startup", number, "DevOps Engineer", published="2026-12-18T09:00:00Z")
    nights.hospital.post(500, "DevOps Engineer")
    report = nights.run()
    startup = [job for job in report["jobs"] if job["company"] == "Startup"]
    assert len(startup) == 100
    assert sum(job["title"] == "DevOps Engineer" for job in startup) == 5
    assert sum(job["posted"] == "2026-12-21" for job in startup) == 30
    assert len([job for job in report["jobs"] if job["company"] == "Hospital"]) == 1
    assert report["cut"] == [{"company": "Startup", "url": STARTUP.url, "new": 135, "or_more": False}]
    assert nights.run()["jobs"] == []  # the others are not kept for the next day


def test_reading_the_same_day_twice_keeps_to_100(nights):
    nights.run()
    for number in range(100, 190):
        nights.greenhouse.post("startup", number, "Designer")
    nights.run()
    nights.night -= 1
    for number in range(200, 290):
        nights.greenhouse.post("startup", number, "Designer")
    assert len(nights.run()["jobs"]) == 100


@pytest.mark.parametrize("dates", [True, False])
def test_only_the_newest_jobs_of_a_big_hospital_are_read(tmp_path, dates):
    nights = Nights(tmp_path, links=[HOSPITAL], dates=dates)
    for number in range(100, 400):
        nights.hospital.post(number, words="Posted 20 Days Ago")
    assert nights.run()["open_jobs"] == 330
    for number in range(500, 530):
        nights.hospital.post(number, words="Posted Yesterday")
    nights.hospital.jobs.append(nights.hospital.jobs.pop(320))  # an old one that is posted again
    nights.hospital.jobs[-1]["words"] = "Posted Today"
    report = nights.run()
    assert (len(report["jobs"]), report["open_jobs"], report["cut"]) == (30, 360, [])
    for number in range(600, 750):
        nights.hospital.post(number)
    report = nights.run()
    assert len(report["jobs"]) == 100
    assert report["cut"] == [{"company": "Hospital", "url": HOSPITAL.url, "new": 100, "or_more": True}]


def test_an_old_job_that_is_posted_again_after_months_is_not_new(tmp_path):
    """It can be out of sight for that long, because only the newest jobs are read. The hospital hides its dates."""
    nights = Nights(tmp_path, links=[HOSPITAL])
    for number in range(100, 300):
        nights.hospital.post(number)
    nights.run()
    old = nights.hospital.jobs[-1]
    for night in range(1, 100):
        if night == 50:
            nights.hospital.jobs.remove(old)
            nights.hospital.jobs.append(old)
        for number in range(5):
            nights.hospital.post(1000 + 10 * night + number)
        assert len(nights.run()["jobs"]) == 5


def test_a_run_that_is_stopped_loses_nothing(nights, monkeypatch):
    nights.run()
    nights.hospital.post(500, "DevOps Engineer")

    async def stopped(*_):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr("jobradar.collect._look_up", stopped)
        with pytest.raises(KeyboardInterrupt):
            nights.run()
    nights.night -= 1
    assert titles(nights.run()) == [("Hospital", "DevOps Engineer")]


class NewestOnly:
    """A site that shows its 100 newest jobs, such as Oracle."""

    def __init__(self, dates):
        self.dates = dates
        self.jobs = [f"old-{number}" for number in range(300)]  # newest first
        self.day = "2026-11-01"

    def __call__(self, request):
        items = [
            {
                "Id": name,
                "Title": name,
                **({"PostedDate": "2026-11-01" if name.startswith("old") else self.day} if self.dates else {}),
            }
            for name in self.jobs[:100]
        ]
        return httpx.Response(200, json={"items": [{"TotalJobsCount": len(self.jobs), "requisitionList": items}]})


@pytest.mark.parametrize("dates", [True, False])
def test_old_jobs_that_move_up_are_not_new(tmp_path, dates):
    board = "acme.fa.us2.oraclecloud.com/CX_1"
    nights = Nights(tmp_path, links=[Link("https://big.com", "Big", "oracle", board)])
    site = nights.internet.sites["acme.fa.us2.oraclecloud.com"] = NewestOnly(dates)
    first = nights.run()
    assert (first["open_jobs"], first["cut"]) == (300, [])
    del site.jobs[10:30]  # twenty are taken down, so twenty older ones come into view
    site.jobs[:0] = ["new-1", "new-2"]
    site.day = "2026-12-21"
    assert [title for _, title in titles(nights.run())] == ["new-1", "new-2"]
    site.jobs[:0] = [f"newer-{number}" for number in range(150)]
    site.day = "2026-12-22"
    report = nights.run()
    assert len(report["jobs"]) == 100
    assert report["cut"] == [{"company": "Big", "url": "https://big.com", "new": 100, "or_more": True}]


def test_jobs_that_are_read_in_another_way_are_not_new(tmp_path):
    """First without links, so a job is known by its title, and then by its address."""
    nights = Nights(tmp_path, links=[CARS])

    def show(card):
        jobs = [card.format(number) for number in range(8)]
        nights.internet.sites["cars.com"] = lambda request: httpx.Response(200, html="".join(jobs))

    show("<h2>Welder {0}</h2>")
    nights.run()
    show('<h2><a href="/en/jobs/jr-{0}/welder">Welder {0}</a></h2>')
    assert titles(nights.run()) == []
    show(
        '<h2><a href="/en/jobs/jr-{0}/welder">Welder {0}</a></h2><h2><a href="/en/jobs/fit-{0}/fitter">Fitter {0}</a></h2>'
    )
    assert len(titles(nights.run())) == 8


def test_an_old_job_that_a_page_did_not_show_before_is_not_new(tmp_path):
    nights = Nights(tmp_path, links=[CARS])

    def show(jobs):
        cards = [f'<li><a href="/jobs/{n}/x">Welder {n}</a><p>Posted {posted}</p></li>' for n, posted in jobs.items()]
        nights.internet.sites["cars.com"] = lambda request: httpx.Response(200, html=f"<ul>{''.join(cards)}</ul>")

    show({n: "12/1/2026" for n in range(100, 110)})
    day = nights.run()["day"]
    show({**{n: "12/1/2026" for n in range(100, 115)}, 200: f"{day[5:7]}/{day[8:]}/{day[:4]}"})
    assert titles(nights.run()) == [("Cars", "Welder 200")]


def test_a_job_whose_own_page_shows_an_old_day_is_not_new(tmp_path):
    """The list of this site shows no days."""
    nights = Nights(tmp_path, links=[CARS])
    days = {n: "2026-12-01" for n in range(12)}

    def answer(request):
        if request.url.path == "/en/jobs":
            jobs = [f'<h2><a href="/en/jobs/{n}/devops">DevOps Engineer {n}</a></h2>' for n in days]
            return httpx.Response(200, html="".join(jobs))
        number = int(request.url.path.split("/")[3])
        posting = {"@type": "JobPosting", "title": f"DevOps Engineer {number}", "datePosted": days[number]}
        return httpx.Response(200, html=f'<script type="application/ld+json">{json.dumps(posting)}</script>')

    nights.internet.sites["cars.com"] = answer
    nights.run()
    days.update({20: "2026-12-05", 21: "2026-12-21"})
    assert titles(nights.run()) == [("Cars", "DevOps Engineer 21")]


@pytest.mark.parametrize("total", [440, 1200])
def test_a_long_web_page_in_no_order_has_few_false_new_jobs(tmp_path, total):
    """It is only read in part, and each time that part has other old jobs in it."""
    nights = Nights(tmp_path, links=[replace(CARS, system="chrome")])
    everything, order = range(total), random.Random(1)

    def show(numbers):
        jobs = [f'<h2><a href="/en/jobs/jr-2026{number:05}/welder">Welder {number}</a></h2>' for number in numbers]
        nights.internet.drawn[CARS.url] = ["".join(jobs[at : at + 20]) for at in range(0, 400, 20)]
        return [title for _, title in titles(nights.run())]

    show(order.sample(everything, total))
    for _ in range(3):
        assert len(show(order.sample(everything, total))) <= 10  # and not a hundred
    # Then it can be sorted. The old jobs that were never seen are still not new.
    assert {"Welder 7000", "Welder 7001"} <= set(found := show([7000, 7001, *everything])) and len(found) <= 10
    # One old job always stays at the top.
    assert show([7000, 7003, 7002, 7001, *everything]) == ["Welder 7002", "Welder 7003"]


def test_a_web_page_that_shows_more_of_its_list_has_no_new_jobs(tmp_path):
    """On some days page 2 of a site shows page 1 again. Then only the first jobs are known when it works again."""
    nights = Nights(tmp_path, links=[CARS])

    def show(numbers):
        jobs = [f'<h2><a href="/en/jobs/jr-2026{number:05}/welder">Welder {number}</a></h2>' for number in numbers]
        nights.internet.sites["cars.com"] = lambda request: httpx.Response(200, html="".join(jobs))

    show(range(20))
    nights.run()
    show([7000, *range(20)])
    assert titles(nights.run()) == [("Cars", "Welder 7000")]
    show([7000, *range(500)])
    assert titles(nights.run()) == []
    show([7001, 7000, *range(500)])
    assert titles(nights.run()) == [("Cars", "Welder 7001")]


def test_two_runs_never_read_at_the_same_time(tmp_path, capsys):
    store, order = Store(tmp_path), []

    def second():
        with cli._only_run(store):
            order.append("second")

    with cli._only_run(store):
        other = threading.Thread(target=second)
        other.start()
        other.join(0.3)
        order.append("first")
    other.join()
    assert order == ["first", "second"]
    assert capsys.readouterr().out == "Career pages are being read right now. Waiting until that is done.\n"
