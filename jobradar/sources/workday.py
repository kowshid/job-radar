"""Workday: 20 jobs a page, the newest first.

Workday soon refuses a computer that asks for much. So only the newest jobs are read: the pages from the top until
the jobs are more than a week old, and never more than 100 jobs. That takes one or two requests for most companies.

When a link has search words in it, the best matches come first. Then a new job can be on any page, so all are read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from html import unescape
from urllib.parse import parse_qsl, urlencode, urlsplit

from ..models import Job, Newest, SourceError
from ..text import clean, utc_day, with_mode
from ..web import Web

NAME = "Workday"
PAGE = 20  # asking for more returns an empty page
NEWEST = 100  # the most jobs that are read from the top
OLD = 7  # days
MOST = 2000  # the most jobs that one search shows

# "en-US/" or "en/" in front of the site's name. A two-letter site name, as in /US/job/..., is not a language.
_LANGUAGE = r"(?:[a-z]{2}-[a-z]{2}/|[a-z]{2}/(?!jobs?\b|details\b|login\b|[?#\s\"']|$))?"

_LINKS = [
    # https://company.wd5.myworkdayjobs.com/en-US/Site?jobCategory=...
    re.compile(
        r"\b([\w-]+(?:\.wd\d+)?\.myworkdayjobs\.com)/(?:wday/cxs/[\w-]+/)?"
        + _LANGUAGE
        + r"([\w-]+)[^\s\"'<>?#]*(\?[^\s\"'<>#]*)?",
        re.I,
    ),
    # https://wd5.myworkdaysite.com/en-US/recruiting/company/Site
    re.compile(
        r"\b(wd\d+\.myworkdaysite\.com)/" + _LANGUAGE + r"(recruiting/[\w-]+/[\w-]+)[^\s\"'<>?#]*(\?[^\s\"'<>#]*)?",
        re.I,
    ),
]
_FILTER_VALUE = re.compile(r"^[0-9a-f]{32}$")
_NOT_A_SITE = {"wday", "favicon", "assets", "static", "robots"}


@dataclass
class Site:
    api: str
    home: str
    filters: dict[str, list[str]] = field(default_factory=dict)
    words: str = ""


@dataclass
class Page:
    total: int  # only the first page says it
    count: int
    jobs: dict[str, Job]


def find(text: str) -> list[str]:
    boards = []
    for link in _LINKS:
        for host, path, query in link.findall(text):
            if path.lower() not in _NOT_A_SITE:
                boards.append(f"{host.lower()}/{path}{_useful(query)}")
    return boards


def _useful(query: str) -> str:
    """Keep the search words and the filters that were ticked on the page. Drop tracking codes."""
    pairs = parse_qsl(unescape(query).lstrip("?"))
    kept = [(name, value) for name, value in pairs if name == "q" or _FILTER_VALUE.match(value)]
    return "?" + urlencode(kept) if kept else ""


def open_site(board: str) -> Site:
    parts = urlsplit("https://" + board)
    steps = parts.path.strip("/").split("/")
    company, name = steps[-2:] if steps[0] == "recruiting" else (parts.netloc.split(".")[0], steps[0])
    site = Site(
        api=f"https://{parts.netloc}/wday/cxs/{company}/{name}",
        home=f"https://{parts.netloc}/{'/'.join(steps)}",
    )
    for key, value in parse_qsl(parts.query):
        if key == "q":
            site.words = value
        else:
            site.filters.setdefault(key, []).append(value)
    return site


async def read(board: str, web: Web) -> list[Job]:
    site = open_site(board)
    page = await _page(site, 0, web)
    total, seen, jobs = page.total, page.count, page.jobs
    end = min(total or MOST, MOST)
    while page.count == PAGE and seen < end:
        if not site.words and (seen >= NEWEST or _is_old(page)):
            break
        try:
            page = await _page(site, seen, web)
        except SourceError:
            if site.words:
                raise
            break  # the newest jobs are there, and that is better than nothing
        seen += page.count
        jobs |= page.jobs
    if (page.count < PAGE or seen >= end) and seen >= min(total, MOST) * 0.9:
        return list(jobs.values())
    if site.words:
        raise SourceError(f"only {seen} of {total} jobs could be read")
    return Newest(list(jobs.values()), max(total, seen))


def _is_old(page: Page) -> bool:
    """Whether everything after this page is old. Some companies hide the dates, and then nobody knows."""
    dates = [job.posted for job in page.jobs.values() if job.posted]
    return bool(dates) and dates[-1] < _today() - timedelta(days=OLD)


async def _page(site: Site, start: int, web: Web) -> Page:
    data = await web.post_json(
        f"{site.api}/jobs",
        {"appliedFacets": site.filters, "limit": PAGE, "offset": start, "searchText": site.words},
    )
    if not isinstance(data, dict) or not isinstance(data.get("jobPostings"), list):
        raise SourceError("Workday sent an unexpected answer")
    items = data["jobPostings"]
    total = int(data.get("total") or 0)
    if start == 0 and total and not items:
        raise SourceError(f"Workday says it has {total} jobs but shows none")
    jobs = {}
    for item in items:
        path = item.get("externalPath")
        if not path:
            continue
        steps = path.strip("/").split("/")
        place = clean(item.get("locationsText"))
        if re.fullmatch(r"\d+ locations", place, re.I):
            place = ""  # details() looks them up
        elif not place and len(steps) > 2:
            place = steps[-2].replace("-", " ")
        job = Job(
            id=steps[-1].rpartition("_")[2],
            title=clean(item.get("title")),
            url=site.home + "/" + "/".join(steps),
            place=place,
            posted=_day_from_words(item.get("postedOn")),
        )
        jobs[job.id] = job
    return Page(total, len(items), jobs)


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _day_from_words(words: str | None, today: date | None = None) -> date | None:
    """Workday writes "Posted Today" or "Posted 5 Days Ago". Some companies hide it."""
    words = clean(words).lower()
    today = today or _today()
    if "today" in words:
        return today
    if "yesterday" in words:
        return today - timedelta(days=1)
    days = re.search(r"(\d+)\+? days? ago", words)
    return today - timedelta(days=int(days[1])) if days else None


async def company(board: str, web: Web) -> str:
    _, html = await web.get_page(open_site(board).home)
    title = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    name = clean(unescape(title[1])) if title else ""
    name = re.sub(r"^(careers|jobs|search for jobs)( at| with)?\b|\b(careers|jobs|career site)$", "", name, flags=re.I)
    return name.strip(" -|:") or await _employer(board, web)


async def _employer(board: str, web: Web) -> str:
    """Most sites only name the company in the record of a job, sometimes after a number, as in "100 Acme, Inc."."""
    site = open_site(board)
    for job in (await _page(site, 0, web)).jobs.values():
        data = await web.get_json(site.api + job.url.removeprefix(site.home))
        return re.sub(r"^[\W\d_]+", "", clean((data.get("hiringOrganization") or {}).get("name")))
    return ""


async def details(job: Job, board: str, web: Web) -> None:
    """The list can leave out the day and the place. The job's own record has both."""
    site = open_site(board)
    data = await web.get_json(site.api + job.url.removeprefix(site.home))
    if not isinstance(data, dict) or not data.get("jobPostingInfo"):
        raise SourceError("Workday sent an unexpected answer")
    info = data["jobPostingInfo"]
    places = [info.get("location"), *(info.get("additionalLocations") or [])]
    place = with_mode("; ".join(clean(place) for place in places if place), info.get("remoteType"))
    job.posted = utc_day(info.get("startDate")) or job.posted
    job.place = place or job.place
