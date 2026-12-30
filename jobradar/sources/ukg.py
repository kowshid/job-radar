"""UKG Pro, also called UltiPro: newest jobs first, 50 a page."""

from __future__ import annotations

import re

from ..hidden import page_title
from ..models import Job, Newest, SourceError
from ..text import clean, utc_day
from ..web import Web

NAME = "UKG"
PAGE = 50
MOST = 100

_CODE = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_LINK = re.compile(rf"\b(recruiting\d*\.ultipro\.(?:com|ca)/\w+)(?:/JobBoard/({_CODE}))?", re.I)


def find(text: str) -> list[str]:
    return [f"{company}/JobBoard/{code.lower()}" if code else company for company, code in _LINK.findall(text)]


async def settle(board: str, web: Web) -> str:
    """A link can leave out the board. Then the site leads to the main one."""
    if "/JobBoard/" not in board:
        address, _ = await web.get_page(f"https://{board}/")
        board = next((found for found in find(address) if "/JobBoard/" in found), "")
        if not board:
            raise SourceError("UKG shows no job board under this link", missing=True)
    return board


async def read(board: str, web: Web) -> list[Job]:
    address = f"https://{await settle(board, web)}"
    jobs: dict[str, Job] = {}
    total = 0
    for start in range(0, MOST, PAGE):
        search = {
            "Top": PAGE,
            "Skip": start,
            "QueryString": "",
            "OrderBy": [{"Value": "postedDateDesc", "PropertyName": "PostedDate", "Ascending": False}],
            "Filters": [],
        }
        data = await web.post_json(
            f"{address}/JobBoardView/LoadSearchResults",
            {"opportunitySearch": search},
            {"X-Requested-With": "XMLHttpRequest"},
        )
        if not isinstance(data, dict) or not isinstance(data.get("opportunities"), list):
            raise SourceError("UKG sent an unexpected answer")
        for item in data["opportunities"]:
            jobs[item["Id"]] = Job(
                id=item["Id"],
                title=clean(item.get("Title")),
                url=f"{address}/OpportunityDetail?opportunityId={item['Id']}",
                place="; ".join(dict.fromkeys(filter(None, map(_place, item.get("Locations") or [])))),
                posted=utc_day(item.get("PostedDate")),
            )
        total = int(data.get("totalCount") or 0)
        if start + PAGE >= total:
            break
    return Newest(list(jobs.values()), total) if total > len(jobs) else list(jobs.values())


def _place(where: dict) -> str:
    address = where.get("Address") or {}
    parts = [address.get("City"), (address.get("State") or {}).get("Code"), (address.get("Country") or {}).get("Name")]
    named = ", ".join(clean(part) for part in parts[: 2 if parts[1] else 3] if part)
    return named or clean(where.get("LocalizedName"))


async def company(board: str, web: Web) -> str:
    _, page = await web.get_page(f"https://{await settle(board, web)}")
    name = re.search(r"\"(?:CompanyName|TenantName)\"\s*:\s*\"([^\"]+)\"", page)
    return (
        clean(name[1])
        if name
        else re.sub(r"(?i)\b(?:job board|careers|opportunities|search)\b|[-|]", "", page_title(page)).strip()
    )
