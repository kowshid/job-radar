"""Dayforce: the site hands out a key first, then 25 jobs a page."""

from __future__ import annotations

import re

from ..models import Job, SourceError
from ..text import clean, utc_day
from ..web import Web, all_of

NAME = "Dayforce"
SITE = "https://jobs.dayforcehcm.com"

_LINK = re.compile(r"\bjobs\.dayforcehcm\.com/(?:[a-z]{2}-[a-z]{2}/)?(?!api\b|_next\b)([\w-]+)/([\w-]+)", re.I)


def find(text: str) -> list[str]:
    return [f"{company.lower()}/{board}" for company, board in _LINK.findall(text)]


async def _about(board: str, web: Web) -> dict:
    name, code = board.split("/")
    data = await web.get_json(f"{SITE}/api/geo/{name}/sitecontext/{name}/{code}/en-US")
    if not isinstance(data, dict):
        raise SourceError("Dayforce sent an unexpected answer")
    return data


async def read(board: str, web: Web) -> list[Job]:
    name, code = board.split("/")
    async with web.session() as own:
        languages = (await _about(board, own)).get("isoCultureCodes") or ["en-US"]
        language = "en-US" if "en-US" in languages else languages[0]
        key = (await own.get_json(f"{SITE}/api/auth/csrf") or {}).get("csrfToken", "")

        async def page(start: int) -> dict:
            body = {"clientNamespace": name, "jobBoardCode": code, "cultureCode": language, "paginationStart": start}
            data = await own.post_json(f"{SITE}/api/geo/{name}/jobposting/search", body, {"X-CSRF-TOKEN": key})
            if not isinstance(data, dict) or not isinstance(data.get("jobPostings"), list):
                raise SourceError("Dayforce sent an unexpected answer")
            return data

        first = await page(0)
        total, size = int(first.get("maxCount") or 0), len(first["jobPostings"])
        rest = await all_of(page(start) for start in range(size, total, size)) if size else []
    jobs = {
        str(item["jobPostingId"]): Job(
            id=str(item["jobPostingId"]),
            title=clean(item.get("jobTitle")),
            url=f"{SITE}/{language}/{name}/{code}/jobs/{item['jobPostingId']}",
            place="; ".join(clean(place.get("formattedAddress")) for place in item.get("postingLocations") or []),
            posted=utc_day(item.get("postingStartTimestampUTC")),
        )
        for data in (first, *rest)
        for item in data["jobPostings"]
    }
    if len(jobs) < total * 0.9:
        raise SourceError(f"only {len(jobs)} of {total} jobs could be read")
    return list(jobs.values())


async def company(board: str, web: Web) -> str:
    return clean((await _about(board, web)).get("candidateCorrespondenceClientName"))
