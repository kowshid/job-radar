"""SAP SuccessFactors: newest jobs first, 25 a page. It runs on the company's own address."""

from __future__ import annotations

import re
from contextlib import suppress
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser

from ..models import Job, Newest, SourceError
from ..places import in_the_us
from ..text import clean, written_day
from ..web import Web

NAME = "SuccessFactors"
PAGE = 25
MOST = 100
NEWEST = {"sortColumn": "referencedate", "sortDirection": "desc"}

_SIGNS = ("successfactors", "jobs2web", "j2w.")
_LIST = re.compile(r"/go/[^/]+/\d+/|/search/?$")


def find_in_page(address: str, page: str) -> str | None:
    """A board is the address of a list: all jobs, or one of the lists that the company made."""
    parts = urlsplit(address)
    path = _LIST.match(parts.path)
    if not any(sign in page for sign in _SIGNS) and not (path and path[0].startswith("/go/")):
        return None
    kept = [(name, value) for name, value in parse_qsl(parts.query) if name in ("q", "locationsearch")]
    return parts.netloc + (path[0].rstrip("/") if path else "/search") + "/" + (f"?{urlencode(kept)}" if kept else "")


async def _page(board: str, start: int, web: Web) -> tuple[LexborHTMLParser, str]:
    parts = urlsplit("https://" + board)
    query, path = {"q": "", **dict(parse_qsl(parts.query)), **NEWEST}, parts.path
    if start and path.startswith("/go/"):
        path += f"{start}/"
    elif start:
        query["startrow"] = str(start)
    here, html = await web.get_page(f"https://{parts.netloc}{path}?{urlencode(query)}")
    return LexborHTMLParser(html), here


async def read(board: str, web: Web) -> list[Job]:
    jobs = await _read(board, web)
    if web.only_us and isinstance(jobs, Newest) and board.endswith("/search/"):  # nobody picked a place yet
        with suppress(SourceError):
            here = await _read(f"{board}?locationsearch=US", web)
            if here and len(in_the_us(here)) == len(here):
                return here
    return jobs


async def _read(board: str, web: Web) -> list[Job]:
    jobs: dict[str, Job] = {}
    total = 0
    for start in range(0, MOST, PAGE):
        tree, here = await _page(board, start, web)
        before = len(jobs)
        for link in tree.css("a.jobTitle-link"):
            job = _job(link, here)
            jobs.setdefault(job.id, job)
        label = tree.css_first(".paginationLabel")
        numbers = re.findall(r"\d+", re.sub(r"(?<=\d)[.,](?=\d{3})", "", label.text())) if label else []
        total = int(numbers[-1]) if numbers else len(jobs)
        if start + PAGE >= total or len(jobs) == before:
            break
    if not jobs and total:
        raise SourceError(f"the site says it has {total} jobs but shows none")
    if not jobs and not tree.css_first("#searchresults, .searchResultsShell, #noresults, .noresults, #attention"):
        raise SourceError("the list of jobs looks different than expected")
    return Newest(list(jobs.values()), total) if total > len(jobs) else list(jobs.values())


def _job(link, here: str) -> Job:
    url = urljoin(here, link.attributes.get("href") or "")
    row = link.parent
    while row.parent and row.tag not in ("tr", "li") and not row.css_first(".jobLocation"):
        row = row.parent
    place, day = row.css_first(".jobLocation"), row.css_first(".jobDate")
    return Job(
        id=urlsplit(url).path.rstrip("/").rpartition("/")[2],
        title=clean(link.text()),
        url=url,
        place=clean(place.text()) if place else "",
        posted=written_day(day.text()) if day else None,
    )
