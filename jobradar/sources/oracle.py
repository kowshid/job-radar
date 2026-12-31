"""Oracle Recruiting: one request returns the newest 100 jobs. A board can have a place that was picked on the site."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from ..models import Job, Newest, SourceError
from ..text import clean, utc_day, with_mode
from ..web import Web

NAME = "Oracle Recruiting"
MOST = 100

_REST = r"([^\s\"'<>]*)"
_LINK = re.compile(
    rf"\b([\w-]+\.fa\.[\w.-]*oraclecloud\.com)/hcmUI/CandidateExperience/(?:[\w-]+/)?sites?/([\w-]+){_REST}", re.I
)
_OWN = re.compile(rf"\bcareers\.oracle\.com/\w+/sites/jobsearch\b{_REST}", re.I)  # it hides its address
_SERVER = re.compile(r"\b([\w-]+\.fa\.[\w.-]*oraclecloud\.com)", re.I)
_PLACE = re.compile(r"[?&]((?:locationId|selectedLocationsFacet)=\d+)")


def find(text: str) -> list[str]:
    boards = [(f"{host.lower()}/{site}", rest) for host, site, rest in _LINK.findall(text)]
    boards += [("eeho.fa.us2.oraclecloud.com/CX_45001", rest) for rest in _OWN.findall(text)]
    return [board + _place_in(rest) for board, rest in boards]


def find_in_page(address: str, page: str) -> str | None:
    """A company's own address, such as apply.acme.com/en/sites/CX_1/jobs. The page tells which server is behind it."""
    site, server = re.search(r"/sites/(CX[\w-]*)", urlsplit(address).path), _SERVER.search(page)
    return f"{server[1].lower()}/{site[1]}{_place_in(address)}" if site and server else None


def _place_in(link: str) -> str:
    return f"?{place[1]}" if (place := _PLACE.search(link)) else ""


async def _ask(host: str, what: str, query: str, web: Web) -> list[dict]:
    data = await web.get_json(f"https://{host}/hcmRestApi/resources/latest/{what}?onlyData=true&{query}")
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise SourceError("Oracle sent an unexpected answer")
    return data["items"]


def _parts(board: str) -> tuple[str, str, str]:
    """The host, the site, and maybe a place."""
    host, site = board.split("/")
    return host, *site.partition("?")[::2]


async def _search(board: str, most: int, web: Web, groups: str = "LOCATIONS") -> dict:
    """The newest jobs, and how many there are in each place, or in each part of the company."""
    host, site, place = _parts(board)
    place = f"{place}," if place else ""
    finder = f"findReqs;siteNumber={site},facetsList={groups},limit={most},{place}sortBy=POSTING_DATES_DESC"
    found = await _ask(
        host, "recruitingCEJobRequisitions", f"expand=requisitionList.secondaryLocations&finder={finder}", web
    )
    if not found:
        raise SourceError("Oracle does not know this site", missing=True)
    return found[0]


async def read(board: str, web: Web) -> list[Job]:
    answer = await _search(board, MOST, web)
    host, site, picked = _parts(board)
    if web.only_us and not picked and int(answer.get("TotalJobsCount") or 0) > MOST:
        places = {place.get("Name"): place.get("Id") for place in answer.get("locationsFacet") or []}
        if place := places.get("United States") or places.get("United States of America"):
            answer = await _search(f"{board}?locationId={place}", MOST, web)
    jobs = [
        Job(
            id=str(item["Id"]),
            title=clean(item.get("Title")),
            url=f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{item['Id']}",
            place=_place(item),
            posted=utc_day(item.get("PostedDate")),
        )
        for item in answer.get("requisitionList") or []
    ]
    total = int(answer.get("TotalJobsCount") or 0)
    if total and not jobs:
        raise SourceError(f"Oracle says it has {total} jobs but shows none")
    return Newest(jobs, total) if total > len(jobs) else jobs


def _place(item: dict) -> str:
    places = [item.get("PrimaryLocation"), *(place.get("Name") for place in item.get("secondaryLocations") or [])]
    return with_mode("; ".join(clean(place) for place in places if place), clean(item.get("WorkplaceType")))


async def company(board: str, web: Web) -> str:
    """Large companies have many parts here. Then none of them is the name of the whole."""
    groups = (await _search(board, 1, web, "ORGANIZATIONS")).get("organizationsFacet") or []
    return clean(groups[0].get("Name")) if len(groups) == 1 else ""
