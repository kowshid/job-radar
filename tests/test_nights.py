"""Plays several nights in a row and checks what each email would say."""

import asyncio
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from fake_sites import Internet
from jobradar import clock
from jobradar.collect import collect
from jobradar.config import Config
from jobradar.links import Link
from jobradar.store import Store

DAY = date(2026, 12, 20)
HOSPITAL = Link(
    "Hospital", "https://acme.wd5.myworkdayjobs.com/Careers", "workday", "acme.wd5.myworkdayjobs.com/Careers", ""
)
STARTUP = Link("Startup", "https://www.startup.com/jobs", "greenhouse", "startup", "")
CUSTOM = Link("Custom", "https://custom.com/careers", "unknown", "", "")


class Nights:
    def __init__(self, folder, links=(HOSPITAL, STARTUP), dates=False):
        self.internet = Internet()
        self.hospital = self.internet.add_workday(dates=dates)
        for number in range(30):
            self.hospital.post(number)
        self.greenhouse = self.internet.add_greenhouse()
        self.greenhouse.post("startup", 1, "Designer", published="2026-12-18T10:00:00Z")
        self.links = list(links)
        self.config = Config(titles=["devops engineer"])
        self.store = Store(folder)
        self.night = 0

    def run(self, **options):
        day = DAY + timedelta(days=self.night)
        self.night += 1

        async def one_night():
            async with self.internet.web() as web:
                return await collect(self.links, self.config, self.store, day, web, **options)

        return asyncio.run(one_night())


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


def test_new_job_on_a_later_page_is_found_once(nights):
    nights.run()
    nights.hospital.post(500, "DevOps Engineer", day="2026-12-21")
    nights.hospital.post(501, "Nurse")
    report = nights.run()
    assert titles(report) == [("Hospital", "DevOps Engineer"), ("Hospital", "Nurse")]
    match, other = report["jobs"]
    assert match["match"] and not other["match"]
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
    ticked = Link("Hospital IT", HOSPITAL.url + "?q=devops", "workday", HOSPITAL.board + "?q=devops", "")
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


def test_removed_link_is_forgotten(nights):
    nights.run()
    nights.links = [STARTUP]
    nights.run()
    assert [path.name for path in nights.store.jobs_folder.iterdir()] == ["greenhouse-startup.tsv"]
    assert list(nights.store.load_status()) == [STARTUP.id]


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


def test_clock():
    at = lambda *parts: datetime(2026, 12, *parts, tzinfo=timezone.utc)
    assert clock.report_day(at(29, 23, 0)) == date(2026, 12, 29)
    assert clock.report_day(at(30, 0, 12)) == date(2026, 12, 29)
    assert clock.report_day(at(30, 21, 59)) == date(2026, 12, 29)
    assert clock.report_day(at(30, 22, 0)) == date(2026, 12, 30)
    assert clock.send_time(date(2026, 12, 31)) == datetime(2027, 1, 1, tzinfo=timezone.utc)


def test_at_most_100_new_jobs_from_one_site(nights):
    nights.run()
    for number in range(100, 230):
        nights.hospital.post(number, "Nurse", words="Posted Yesterday" if number < 200 else "Posted Today")
    for number in range(300, 305):
        nights.hospital.post(number, "DevOps Engineer", words="Posted 3 Days Ago")
    nights.greenhouse.post("startup", 2, "DevOps Engineer")
    report = nights.run()
    hospital = [job for job in report["jobs"] if job["company"] == "Hospital"]
    assert len(hospital) == 100
    assert sum(job["match"] for job in hospital) == 5
    assert len([job for job in report["jobs"] if job["company"] == "Startup"]) == 1
    assert report["cut"] == [{"company": "Hospital", "url": HOSPITAL.url, "new": 135, "or_more": False}]
    assert nights.run()["jobs"] == []  # the others are not kept for the next day


def test_reading_the_same_day_twice_keeps_to_100(nights):
    nights.run()
    for number in range(100, 190):
        nights.hospital.post(number)
    nights.run()
    nights.night -= 1
    for number in range(200, 290):
        nights.hospital.post(number)
    assert len(nights.run()["jobs"]) == 100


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
    nights = Nights(tmp_path, links=[Link("Big", "https://big.com", "oracle", board, "")])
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
    nights = Nights(tmp_path, links=[Link("Cars", "https://cars.com/en/jobs", "page", "", "")])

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
    nights = Nights(tmp_path, links=[Link("Cars", "https://cars.com/en/jobs", "page", "", "")])

    def show(jobs):
        cards = [f'<li><a href="/jobs/{n}/x">Welder {n}</a><p>Posted {posted}</p></li>' for n, posted in jobs.items()]
        nights.internet.sites["cars.com"] = lambda request: httpx.Response(200, html=f"<ul>{''.join(cards)}</ul>")

    show({n: "12/1/2026" for n in range(100, 110)})
    day = nights.run()["day"]
    show({**{n: "12/1/2026" for n in range(100, 115)}, 200: f"{day[5:7]}/{day[8:]}/{day[:4]}"})
    assert titles(nights.run()) == [("Cars", "Welder 200")]


def test_a_web_page_that_shows_more_of_its_list_has_no_new_jobs(tmp_path):
    """On some days page 2 of a site shows page 1 again. Then only the first jobs are known when it works again."""
    nights = Nights(tmp_path, links=[Link("Cars", "https://cars.com/en/jobs", "page", "", "")])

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
