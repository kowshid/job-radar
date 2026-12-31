import asyncio
import time
from datetime import date
from functools import partial

import httpx
import pytest

from fake_sites import Internet
from jobradar.models import Newest, SourceError
from jobradar.sources import ashby, greenhouse, lever, smartrecruiters, workday
from jobradar.web import Web

ACME = "acme.wd5.myworkdayjobs.com/Careers"


def ask(function, board, internet):
    async def run():
        async with internet.web() as web:
            return await function(board, web)

    return asyncio.run(run())


def read(source, board, internet):
    return ask(source.read, board, internet)


def fill(site, *groups):
    """Post jobs, the oldest first: (how many, what the list says about their day)."""
    for number, words in groups:
        for _ in range(number):
            site.post(len(site.jobs), words=words)


@pytest.mark.parametrize(
    "groups, pages, read_jobs",
    [
        ([(300, "Posted 30+ Days Ago")], 1, 20),
        ([(300, "Posted 30+ Days Ago"), (15, "Posted 6 Days Ago"), (4, "Posted Today")], 1, 20),
        ([(300, "Posted 30+ Days Ago"), (15, "Posted 6 Days Ago"), (30, "Posted Yesterday")], 3, 60),
        ([(300, "Posted Today")], 5, 100),
        ([(40, "Posted Today")], 2, 40),
        ([(41, "Posted Today")], 3, 41),
    ],
)
def test_workday_reads_the_newest_jobs(groups, pages, read_jobs):
    internet = Internet()
    site = internet.add_workday()
    fill(site, *groups)
    jobs = read(workday, ACME, internet)
    assert (internet.requests["acme.wd5.myworkdayjobs.com"], len(jobs)) == (pages, read_jobs)
    assert jobs[0].url == f"https://acme.wd5.myworkdayjobs.com/Careers/job/Grand-Rapids-MI/Nurse_R{len(site.jobs) - 1}"
    assert getattr(jobs, "total", None) == (len(site.jobs) if read_jobs < len(site.jobs) else None)


def test_workday_without_dates():
    internet = Internet()
    fill(internet.add_workday(dates=False), (300, ""))
    assert len(read(workday, ACME, internet)) == 100


@pytest.mark.parametrize("number_of_jobs", [0, 1, 20, 21, 40])
def test_workday_page_edges(number_of_jobs):
    internet = Internet()
    fill(internet.add_workday(), (number_of_jobs, "Posted Today"))
    jobs = read(workday, ACME, internet)
    assert len(jobs) == number_of_jobs and not isinstance(jobs, Newest)


def test_workday_reads_every_page_of_a_search():
    """Then the best matches come first, and not the newest jobs."""
    internet = Internet()
    fill(internet.add_workday(), (150, "Posted 30+ Days Ago"))
    assert len(read(workday, ACME + "?q=nurse", internet)) == 150


@pytest.mark.parametrize("later", [httpx.Response(503), httpx.Response(200, json={"jobPostings": []})])
def test_workday_when_only_the_first_page_can_be_read(later):
    internet = Internet()
    site = internet.add_workday()
    fill(site, (100, "Posted Today"))
    first = lambda request: b'"offset":0' in request.content.replace(b" ", b"")
    internet.sites["acme.wd5.myworkdayjobs.com"] = lambda request: site(request) if first(request) else later
    jobs = read(workday, ACME, internet)
    assert (len(jobs), jobs.total) == (20, 100)
    with pytest.raises(SourceError, match="a problem of its own|only 20 of 100 jobs"):
        read(workday, ACME + "?q=nurse", internet)


def test_workday_keeps_ticked_filters_and_drops_tracking():
    link = (
        "https://acme.wd5.myworkdayjobs.com/en-US/Careers?jobCategory=6fcae7da4b241001f3d356fd6ed30000&utm_source=mail"
    )
    assert workday.find(link) == [ACME + "?jobCategory=6fcae7da4b241001f3d356fd6ed30000"]
    assert workday.open_site(workday.find(link)[0]).filters == {"jobCategory": ["6fcae7da4b241001f3d356fd6ed30000"]}


@pytest.mark.parametrize(
    "link, board",
    [
        ("https://acme.wd5.myworkdayjobs.com/Careers/", ACME),
        ("https://acme.wd5.myworkdayjobs.com/en-US/Careers/job/Troy-MI/Nurse_R1", ACME),
        ("https://acme.wd5.myworkdayjobs.com/US/job/Troy-MI/Nurse_R1", "acme.wd5.myworkdayjobs.com/US"),
        ("https://wd3.myworkdaysite.com/en-US/recruiting/acme/Jobs", "wd3.myworkdaysite.com/recruiting/acme/Jobs"),
    ],
)
def test_workday_links(link, board):
    assert workday.find(link) == [board]


def test_workday_days():
    today = date(2026, 12, 29)
    day = lambda words: workday._day_from_words(words, today)
    assert day("Posted Today") == today
    assert day("Posted Yesterday") == date(2026, 12, 28)
    assert day("Posted 5 Days Ago") == date(2026, 12, 24)
    assert day("Posted 30+ Days Ago") == date(2026, 11, 29)
    assert day(None) is None


def test_greenhouse():
    internet = Internet()
    # 8 p.m. in New York is already the next day in UTC.
    internet.add_greenhouse().post("sentinellabs", 7, "Senior  SRE", "Prague", "2026-12-28T20:00:00-05:00")
    (job,) = read(greenhouse, "sentinellabs", internet)
    assert (job.id, job.title, job.place, job.posted) == ("7", "Senior SRE", "Prague", date(2026, 12, 29))


def test_lever():
    internet = Internet()
    item = {
        "id": "a-1",
        "text": "Platform Engineer",
        "hostedUrl": "https://jobs.lever.co/acme/a-1",
        "createdAt": 1786469891368,
        "workplaceType": "hybrid",
        "categories": {"location": "Detroit, MI", "allLocations": ["Detroit, MI", "Chicago, IL"]},
    }
    internet.sites["api.lever.co"] = lambda request: httpx.Response(200, json=[item])
    (job,) = read(lever, "acme", internet)
    assert job.place == "Detroit, MI; Chicago, IL (hybrid)"
    assert job.posted == date(2026, 8, 11)
    assert lever.find("https://jobs.eu.lever.co/acme/a-1") == ["eu:acme"]


def test_ashby_leaves_out_unlisted_jobs():
    internet = Internet()
    item = {
        "id": "a-1",
        "title": "Backend Engineer",
        "location": "Remote - European Union",
        "isRemote": True,
        "isListed": True,
        "publishedAt": "2024-03-04T14:29:08.532+00:00",
        "jobUrl": "https://jobs.ashbyhq.com/acme/a-1",
    }
    answer = {"jobs": [item, {**item, "id": "a-2", "isListed": False}]}
    internet.sites["api.ashbyhq.com"] = lambda request: httpx.Response(200, json=answer)
    (job,) = read(ashby, "acme", internet)
    assert (job.id, job.place, job.posted) == ("a-1", "Remote - European Union", date(2024, 3, 4))


def test_smartrecruiters_reads_every_page():
    internet = Internet()

    def answer(request):
        start = int(request.url.params["offset"])
        content = [
            {
                "id": str(number),
                "name": f"Job {number}",
                "releasedDate": "2026-12-29T14:32:43.129Z",
                "location": {"fullLocation": "Porto, Portugal", "remote": False, "hybrid": True},
            }
            for number in range(start, min(start + 100, 250))
        ]
        return httpx.Response(200, json={"totalFound": 250, "content": content})

    internet.sites["api.smartrecruiters.com"] = answer
    jobs = read(smartrecruiters, "Acme", internet)
    assert len(jobs) == 250
    assert jobs[0].place == "Porto, Portugal (hybrid)"


def test_smartrecruiters_unknown_company_is_not_an_empty_company():
    internet = Internet()
    internet.sites["api.smartrecruiters.com"] = lambda request: httpx.Response(
        200, json={"totalFound": 0, "content": []}
    )
    with pytest.raises(SourceError, match="check the link"):
        read(smartrecruiters, "Nobody", internet)


def test_busy_site_gets_more_tries():
    internet = Internet()
    greenhouse_site = internet.add_greenhouse()
    greenhouse_site.post("acme", 1, "SRE")
    answers = [httpx.Response(429, headers={"Retry-After": "0"}), httpx.Response(503)]
    internet.sites["boards-api.greenhouse.io"] = lambda request: (
        answers.pop(0) if answers else greenhouse_site.api(request)
    )
    assert len(read(greenhouse, "acme", internet)) == 1
    assert internet.requests["boards-api.greenhouse.io"] == 3


def test_a_site_that_asks_for_fewer_requests_is_left_alone_for_a_while():
    internet, times = Internet(), []

    def site(request):
        times.append(time.monotonic())
        return httpx.Response(429) if len(times) == 1 else httpx.Response(200, json={"jobs": []})

    internet.sites["boards-api.greenhouse.io"] = site

    async def run():
        async with Web(transport=httpx.MockTransport(internet.answer), pause=0.02) as web:
            refused = asyncio.create_task(greenhouse.read("acme", web))
            await asyncio.sleep(0.05)
            await greenhouse.read("other", web)  # this one waits as well
            await refused

    asyncio.run(run())
    assert len(times) == 3 and times[1] - times[0] >= 0.19


def test_workday_counts_all_of_its_customers_together():
    """After too many requests, it refuses everybody for a while, no matter which company they ask for."""
    internet, times, closed_until = Internet(), [], 0.0
    for company in ("calvin", "gfs", "gvsu", "kla", "nordic", "swbc"):
        fill(internet.add_workday(company), (200, "Posted Today"))
    workdays = dict(internet.sites)

    def limited(host, request):
        nonlocal closed_until
        now = time.monotonic()
        times.append(now)
        if now >= closed_until and sum(now - at < 0.1 for at in times) > 2:
            closed_until = now + 0.3
        return httpx.Response(429) if now < closed_until else workdays[host](request)

    internet.sites = {host: partial(limited, host) for host in workdays}

    async def run():
        async with Web(transport=httpx.MockTransport(internet.answer), pause=0.01) as web:
            return await asyncio.gather(*[workday.read(f"{host}/Careers", web) for host in workdays])

    assert [len(jobs) for jobs in asyncio.run(run())] == [100] * 6
    assert len(times) < 40  # there are 30 pages


def test_workday_is_asked_slowly_from_the_start():
    """One request at a time for all companies at the same address. The first pages come before all second pages."""
    internet, order = Internet(), []
    internet.delay = 0.001
    for company in ("gfs", "kla", "swbc"):
        fill(internet.add_workday(company), (30, "Posted Today"))
    workdays = dict(internet.sites)

    def noted(host, request):
        order.append((time.monotonic(), host.split(".")[0]))
        return workdays[host](request)

    internet.sites = {host: partial(noted, host) for host in workdays}

    async def run():
        async with Web(transport=httpx.MockTransport(internet.answer), pause=0.02) as web:
            await asyncio.gather(*[workday.read(f"{host}/Careers", web) for host in workdays])

    asyncio.run(run())
    times, companies = zip(*order, strict=True)
    assert companies == ("gfs", "kla", "swbc") * 2
    assert min(later - earlier for earlier, later in zip(times, times[1:], strict=False)) >= 0.04


@pytest.mark.parametrize("headers, most", [({"Retry-After": "3600"}, 4), ({}, 8)])
def test_a_site_that_only_refuses_is_given_up_for_all_of_its_companies(capsys, headers, most):
    internet = Internet()
    internet.sites["boards-api.greenhouse.io"] = lambda request: httpx.Response(429, headers=headers)

    async def run():
        async with Web(transport=httpx.MockTransport(internet.answer), pause=0.001) as web:
            boards = [greenhouse.read(f"company-{number}", web) for number in range(20)]
            return await asyncio.gather(*boards, return_exceptions=True)

    started = time.monotonic()
    assert {str(problem) for problem in asyncio.run(run())} == {"the site asked for fewer requests (429)"}
    assert time.monotonic() - started < 2 and internet.requests["boards-api.greenhouse.io"] <= most
    assert capsys.readouterr().err.endswith("asks for fewer requests. It is left alone until the next run.\n")


def test_a_site_that_refuses_more_than_it_answers_is_given_up():
    internet, answers = Internet(), []

    def site(request):
        answers.append(200 if len(answers) % 3 == 2 else 429)
        return httpx.Response(answers[-1], json={"jobs": []})

    internet.sites["boards-api.greenhouse.io"] = site

    async def run():
        async with Web(transport=httpx.MockTransport(internet.answer), pause=0.0001) as web:
            for _ in range(20):
                await greenhouse.read("acme", web)

    with pytest.raises(SourceError, match="fewer requests"):
        asyncio.run(run())
    assert answers.count(429) == 8


@pytest.mark.parametrize(
    "answer, message",
    [
        (httpx.Response(403), "refused the request"),
        (httpx.Response(404), "was not found"),
        (httpx.Response(500), "a problem of its own"),
        (httpx.Response(200, text="<html>hello</html>"), "other than job data"),
        (httpx.Response(200, json={"message": "hi"}), "unexpected answer"),
    ],
)
def test_problems_are_in_plain_words(answer, message):
    internet = Internet()
    internet.sites["boards-api.greenhouse.io"] = lambda request: answer
    with pytest.raises(SourceError, match=message):
        read(greenhouse, "acme", internet)
