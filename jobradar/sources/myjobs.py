"""ADP MyJobs: the site hands out a key first, then its list of jobs, newest first and ten at a time."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any

from ..models import Job, Newest, SourceError
from ..text import clean, utc_day
from ..web import Web

NAME = "ADP MyJobs"
MOST = 100
SITE = "https://myjobs.adp.com"
OWN_HEADERS = ("accept", "myjobstoken", "rolecode")
# What the site's own page asks
QUESTION = (
    "/myadp_prefix/mycareer/public/staffing/v1/job-requisitions/apply-custom-filters?$orderby=postingDate%20desc"
    "&$select=reqId,jobTitle,publishedJobTitle,type,jobDescription,jobQualifications,workLocations,workLevelCode"
    ",clientRequisitionID,postingDate,requisitionLocations&$top=10&tz=America/Detroit"
)

_LINK = re.compile(r"\bmyjobs\.adp\.com/(?!public\b|assets\b)([\w-]+)", re.I)


def find(text: str) -> list[str]:
    return [name.lower() for name in _LINK.findall(text)]


async def _about(board: str, web: Web) -> dict:
    data = await web.get_json(f"{SITE}/public/staffing/v1/career-site/{board}")
    if not isinstance(data, dict) or not data.get("myJobsToken"):
        raise SourceError("ADP does not know this career site", missing=True)
    return data


async def read(board: str, web: Web) -> list[Job]:
    about = await _about(board, web)
    server = clean((about.get("properties") or {}).get("myadpUrl")).rstrip("/") or "https://my.adp.com"
    headers = {
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US",
        "Origin": SITE,
        "Referer": f"{SITE}/",
        "myjobstoken": about["myJobsToken"],
        "rolecode": "manager",
    }
    found, total = await _newest(server + QUESTION, lambda question: web.get_json(question, headers))
    if not found or len(found) < min(total, MOST):
        found, total = await _let_its_page_ask(board, web)
    if total and not found:
        raise SourceError(f"the site says it has {total:,} jobs but shows none")
    jobs = [
        Job(
            id=number,
            title=clean(item.get("publishedJobTitle") or item.get("jobTitle")),
            url=f"{SITE}/{board}/cx/job-details?reqId={number}",
            place="; ".join(dict.fromkeys(_place(place) for place in item.get("requisitionLocations") or [])),
            posted=utc_day(item.get("postingDate")),
        )
        for number, item in found.items()
    ]
    return Newest(jobs, total) if total > len(jobs) else jobs


async def _newest(question: str, ask: Callable[[str], Awaitable[Any]]) -> tuple[dict[str, dict], int]:
    """The newest jobs, and how many the site has. If it stops answering, the first ones still count."""

    async def part(question: str) -> tuple[dict[str, dict], int]:
        data = await ask(question)
        if not isinstance(data, dict) or not isinstance(data.get("jobRequisitions"), list):
            raise SourceError("ADP sent an unexpected answer")
        return {str(item["reqId"]): item for item in data["jobRequisitions"]}, int(data.get("count") or 0)

    found, total = await part(question)
    with suppress(SourceError):
        for start in range(len(found), min(total, MOST), len(found) or MOST):
            found |= (await part(question.replace("&$top=", f"&$skip={start}&$top=")))[0]
    return found, total


async def _let_its_page_ask(board: str, web: Web) -> tuple[dict[str, dict], int]:
    """To others than its own page, the site can say that the list is empty."""
    answers: list = []
    async with web.chrome.open(f"{SITE}/{board}/cx", answers) as tab:
        own = next((answer for answer in answers if "/apply-custom-filters" in answer.url), None)
        if not own:
            raise SourceError("ADP sent an unexpected answer")
        headers = {name: own.request.headers[name] for name in OWN_HEADERS if name in own.request.headers}
        return await _newest(own.url, lambda more: own.json() if more == own.url else tab.ask(more, headers))


def _place(item: dict) -> str:
    """The town, because the name can be the company's own, such as "Bastian-Noblesville HQ"."""
    address = item.get("address") or {}
    parts = [address.get("cityName")]
    parts += [(address.get(part) or {}).get("longName") for part in ("countrySubdivisionLevel1", "country")]
    return ", ".join(clean(part) for part in parts if part) or clean((item.get("nameCode") or {}).get("longName"))


async def company(board: str, web: Web) -> str:
    about = await _about(board, web)
    name = clean(about.get("name") or about.get("clientName"))
    return re.sub(r"(?i)\s*(?:external |internal )?(?:careers?(?: (?:site|center|portal))?|job board)$", "", name)
