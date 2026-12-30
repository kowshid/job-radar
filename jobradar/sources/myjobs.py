"""ADP MyJobs: the site hands out a key first, then its list of jobs."""

from __future__ import annotations

import re
from typing import Any

from ..models import Job, SourceError
from ..text import clean, utc_day
from ..web import Web, all_of
from . import chrome
from .adp import places

NAME = "ADP MyJobs"
MOST = 100  # jobs to ask for at a time
SITE = "https://myjobs.adp.com"
FIELDS = (
    "reqId,jobTitle,publishedJobTitle,type,jobDescription,jobQualifications,workLocations,workLevelCode"
    ",clientRequisitionID,postingDate,requisitionLocations,postingLocations,organizationalUnits"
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
    own_page = f"{SITE}/{board}/cx/job-listing"
    headers = {"myjobstoken": about["myJobsToken"], "rolecode": "manager", "Origin": SITE, "Referer": own_page}

    async def page(start: int) -> dict[str, Any]:
        data = await web.get_json(
            f"{server}/myadp_prefix/mycareer/public/staffing/v1/job-requisitions/apply-custom-filters",
            headers,
            **{"$select": FIELDS, "$top": MOST, "$skip": start, "$filter": "", "radius": 25, "tz": "America/New_York"},
        )
        if not isinstance(data, dict) or not isinstance(data.get("jobRequisitions"), list):
            raise SourceError("ADP sent an unexpected answer")
        return data

    first = await page(0)
    if not first["jobRequisitions"]:  # it says that too when it doesn't like the question, so look at the page itself
        return await chrome.read(own_page, web)
    size, total = len(first["jobRequisitions"]), int(first.get("count") or 0)
    rest = await all_of(page(start) for start in range(size, total, size))
    items = [item for data in (first, *rest) for item in data["jobRequisitions"]]
    if len(items) < total:
        raise SourceError(f"only {len(items)} of {total} jobs could be read")
    return [
        Job(
            id=str(item["reqId"]),
            title=clean(item.get("publishedJobTitle") or item.get("jobTitle")),
            url=f"{SITE}/{board}/cx/job-details?reqId={item['reqId']}",
            place="; ".join(places(item.get("requisitionLocations"))),
            posted=utc_day(item.get("postingDate")),
        )
        for item in items
    ]


async def company(board: str, web: Web) -> str:
    about = await _about(board, web)
    name = clean(about.get("name") or about.get("clientName"))
    return re.sub(r"(?i)\s*(?:external |internal )?(?:careers?(?: (?:site|center|portal))?|job board)$", "", name)
