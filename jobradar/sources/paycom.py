"""Paycom: the page of a company carries a key, and with it the jobs can be asked for, 100 at a time."""

from __future__ import annotations

import re
from typing import Any

from ..models import Job, SourceError
from ..text import clean, written_day
from ..web import Web

NAME = "Paycom"
PAGE = 100
SITE = "https://www.paycomonline.net/v4/ats/web.php"
API = "https://portal-applicant-tracking.us-cent.paycomonline.net/api/ats"
EVERYTHING = {
    "distanceFrom": 0,
    "workEnvironments": [],
    "positionTypes": [],
    "educationLevels": [],
    "categories": [],
    "travelTypes": [],
    "shiftTypes": [],
    "otherFilters": [],
    "keywordSearchText": "",
    "location": "",
    "sortOption": "",
}

_LINK = re.compile(
    r"\bpaycomonline\.(?:net|com)/v4/ats/web\.php/(?:portal/|[^\s\"'<>]*?[?&;]clientkey=)([0-9A-F]{16,})", re.I
)
_KEY = re.compile(r"\"sessionJWT\"\s*:\s*\"([^\"]+)\"")


def find(text: str) -> list[str]:
    return [key.upper() for key in _LINK.findall(text)]


async def _key(board: str, web: Web) -> dict[str, str]:
    _, page = await web.get_page(f"{SITE}/portal/{board}/career-page")
    key = _KEY.search(page)
    if not key:
        raise SourceError("Paycom shows no jobs under this link")
    return {"Authorization": key[1], "Locale": "en-US", "Origin": "https://www.paycomonline.net"}


async def read(board: str, web: Web) -> list[Job]:
    async with web.session() as own:
        headers = await _key(board, own)
        jobs: dict[str, Job] = {}
        total = 1
        while len(jobs) < total:
            body = {"skip": len(jobs), "take": PAGE, "filtersForQuery": EVERYTHING}
            data: Any = await own.post_json(f"{API}/job-posting-previews/search", body, headers)
            if not isinstance(data, dict) or not isinstance(data.get("jobPostingPreviews"), list):
                raise SourceError("Paycom sent an unexpected answer")
            total = int(data.get("jobPostingPreviewsCount") or 0)
            before = len(jobs)
            for item in data["jobPostingPreviews"]:
                jobs[str(item["jobId"])] = Job(
                    id=str(item["jobId"]),
                    title=clean(item.get("jobTitle")),
                    url=f"{SITE}/portal/{board}/jobs/{item['jobId']}",
                    place=clean(item.get("locations")),
                    posted=written_day(item.get("postedOn")),
                )
            if len(jobs) == before and total:
                raise SourceError(f"only {before} of {total} jobs could be read")
        return list(jobs.values())


async def company(board: str, web: Web) -> str:
    async with web.session() as own:
        data = await own.get_json(f"{API}/company-name", await _key(board, own))
        return clean(data.get("companyName")) if isinstance(data, dict) else ""
