"""Oracle Recruiting: one request returns the newest 100 jobs."""

from __future__ import annotations

import re

from ..models import Job, Newest, SourceError
from ..text import clean, utc_day, with_mode
from ..web import Web

NAME = "Oracle Recruiting"
MOST = 100

_LINK = re.compile(
    r"\b([\w-]+\.fa\.[\w.-]*oraclecloud\.com)/hcmUI/CandidateExperience/(?:[\w-]+/)?sites?/([\w-]+)", re.I
)
# Oracle's own career site hides its address.
_OWN = {"careers.oracle.com/en/sites/jobsearch": "eeho.fa.us2.oraclecloud.com/CX_45001"}


def find(text: str) -> list[str]:
    boards = [f"{host.lower()}/{site}" for host, site in _LINK.findall(text)]
    return boards + [board for address, board in _OWN.items() if address in text.lower()]


async def _ask(host: str, what: str, query: str, web: Web) -> list[dict]:
    data = await web.get_json(f"https://{host}/hcmRestApi/resources/latest/{what}?onlyData=true&{query}")
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise SourceError("Oracle sent an unexpected answer")
    return data["items"]


async def _search(board: str, most: int, web: Web) -> dict:
    host, site = board.split("/")
    finder = f"findReqs;siteNumber={site},limit={most},sortBy=POSTING_DATES_DESC"
    found = await _ask(
        host, "recruitingCEJobRequisitions", f"expand=requisitionList.secondaryLocations&finder={finder}", web
    )
    if not found:
        raise SourceError("Oracle does not know this site", missing=True)
    return found[0]


async def read(board: str, web: Web) -> list[Job]:
    answer = await _search(board, MOST, web)
    host, site = board.split("/")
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
    groups = (await _search(board, 1, web)).get("organizationsFacet") or []
    return clean(groups[0].get("Name")) if len(groups) == 1 else ""
