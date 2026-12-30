"""Radancy, also called TalentBrew: 100 jobs a page, on the company's own address.

Its list shows no dates, so every page is read to know which jobs are new.
"""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser

from ..models import Job, SourceError
from ..text import clean
from ..web import Web, all_of

NAME = "Radancy"
PAGE = 100
SEARCH = {
    "ActiveFacetID": 0,
    "Distance": 50,
    "RadiusUnitType": 0,
    "Keywords": "",
    "Location": "",
    "ShowRadius": "False",
    "IsPagination": "False",
    "CustomFacetName": "",
    "FacetTerm": "",
    "FacetType": 0,
    "SearchResultsModuleName": "Search Results",
    "SearchFiltersModuleName": "Search Filters",
    "SortCriteria": 1,  # by date
    "SortDirection": 1,  # newest first
    "SearchType": 5,
    "PostalCode": "",
    "ResultsType": 0,
}
_SIGNS = ("talentbrew", "data-total-job-results")
_PLACES = "[class*=job-location], [class*=job-list__location], [class*=location]"
_TITLES = "h2, h3, [class*=job-title], [class*=jobtitle], [class*=job-list__title]"


def find_in_page(address: str, page: str) -> str | None:
    """A board is the site, with the language if that is part of the address."""
    parts = urlsplit(address)
    if "/search-jobs" not in parts.path and not any(sign in page for sign in _SIGNS):
        return None
    language = re.match(r"/[a-z]{2}(?:-[a-z]{2})?(?=/)", parts.path)
    return parts.netloc + (language[0] if language else "")


async def _page(board: str, number: int, web: Web) -> tuple[LexborHTMLParser, dict]:
    data = await web.get_json(
        f"https://{board}/search-jobs/results",
        {"X-Requested-With": "XMLHttpRequest"},
        CurrentPage=number,
        RecordsPerPage=PAGE,
        **SEARCH,
    )
    if not isinstance(data, dict) or "results" not in data:
        raise SourceError("the site sent something other than its list of jobs")
    tree = LexborHTMLParser(data["results"] or "")
    counts = tree.css_first("[data-total-pages]")
    return tree, dict(counts.attributes) if counts else {}


async def read(board: str, web: Web) -> list[Job]:
    tree, counts = await _page(board, 1, web)
    pages = int(counts.get("data-total-pages") or 1)
    total = int(counts.get("data-total-job-results") or counts.get("data-total-results") or 0)
    rest = await all_of(_page(board, number, web) for number in range(2, pages + 1))
    jobs: dict[str, Job] = {}
    for part in (tree, *(tree for tree, _ in rest)):
        for link in part.css("a[href*='/job/'], a[data-job-id]"):
            if job := _job(link, board):
                jobs.setdefault(job.id, job)
    if len(jobs) < total * 0.9:
        raise SourceError(f"only {len(jobs)} of {total} jobs could be read")
    return list(jobs.values())


def _job(link, board: str) -> Job | None:
    url = urljoin(f"https://{board}/", link.attributes.get("href") or "")
    number = link.attributes.get("data-job-id") or urlsplit(url).path.rstrip("/").rpartition("/")[2]
    title = link.css_first(_TITLES)
    if title:
        for note in title.css("[class*=job-id], [class*=job-Id]"):
            note.decompose()
    title = clean((title or link).text())
    around = link if link.css_first(_PLACES) else link.parent
    place = around.css_first(_PLACES) if around else None
    return (
        Job(id=number, title=title, url=url, place=clean(place.text()) if place else "") if title and number else None
    )


async def company(board: str, web: Web) -> str:
    from ..pages import company as name_on

    here, page = await web.get_page(f"https://{board}/search-jobs")
    return name_on(page, here)
