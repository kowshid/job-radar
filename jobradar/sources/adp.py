"""ADP Workforce Now. It sends at most 20 jobs at a time, and counts them from 1, not from 0."""

from __future__ import annotations

import re
from html import unescape
from urllib.parse import parse_qs, quote, urlsplit

from ..models import Job, SourceError
from ..text import clean, utc_day
from ..web import Web, all_of

NAME = "ADP"
MOST = 100  # to ask for, in case it sends more one day
SITE = "https://workforcenow.adp.com/mascsr/default"
API = SITE + "/careercenter/public/events/staffing/v1"

_LINK = re.compile(r"\bworkforcenow\.adp\.com/[^\s\"'<>]*", re.I)


def find(text: str) -> list[str]:
    """A board is two codes: the company's, and the one of its career center."""
    boards = []
    for link in _LINK.findall(text):
        query = parse_qs(urlsplit("https://" + unescape(link)).query)
        if "cid" in query:
            boards.append(f"{query['cid'][0]}/{query.get('ccId', ['19000101_000001'])[0]}")
    return boards


def _codes(board: str) -> str:
    company, center = board.split("/")
    return f"cid={quote(company)}&ccId={quote(center)}&lang=en_US"


async def _page(board: str, start: int, web: Web) -> dict:
    data = await web.get_json(f"{API}/job-requisitions?{_codes(board)}&locale=en_US&$top={MOST}&$skip={start}")
    if not isinstance(data, dict) or not isinstance(data.get("jobRequisitions"), list):
        raise SourceError("ADP sent an unexpected answer")
    return data


async def read(board: str, web: Web) -> list[Job]:
    first = await _page(board, 1, web)
    total = int((first.get("meta") or {}).get("totalNumber") or 0)
    size = len(first["jobRequisitions"]) or MOST
    rest = await all_of(_page(board, start, web) for start in range(1 + size, total + 1, size))
    items = [item for page in (first, *rest) for item in page["jobRequisitions"]]
    if len(items) < total:
        raise SourceError(f"only {len(items)} of {total} jobs could be read")
    return [
        Job(
            id=str(item["itemID"]),
            title=clean(item.get("requisitionTitle")),
            url=f"{SITE}/mdf/recruitment/recruitment.html?{_codes(board)}&jobId={_more(item, 'ExternalJobID') or item['itemID']}",
            place="; ".join(places(item.get("requisitionLocations"))),
            posted=utc_day(_more(item, "PostingDate") or item.get("postDate")),
        )
        for item in items
    ]


def _more(item: dict, name: str) -> str:
    """Some facts are in lists of "custom fields", one list for each type."""
    group = item.get("customFieldGroup") or {}
    for part in (group.get("stringFields") or []) + (group.get("dateFields") or []):
        if (part.get("nameCode") or {}).get("codeValue") == name:
            return clean(part.get("stringValue") or part.get("dateValue"))
    return ""


def places(found: list | None) -> list[str]:
    """Both of ADP's systems write places in this way."""
    names = []
    for place in found or []:
        code = place.get("nameCode") or {}
        address = place.get("address") or {}
        parts = [address.get("cityName"), (address.get("countrySubdivisionLevel1") or {}).get("codeValue")]
        names.append(
            clean(code.get("shortName") or code.get("longName")) or ", ".join(clean(part) for part in parts if part)
        )
    return list(dict.fromkeys(name for name in names if name))


async def company(board: str, web: Web) -> str:
    """Only the name of the logo's file tells it, such as "ADAC_Logotype - navy 4.png"."""
    data = await web.get_json(f"{API}/content-links/career-center?{_codes(board)}&locale=en_US")
    for link in (data.get("contentLinks") or []) if isinstance(data, dict) else []:
        kind = link.get("linkTypeCode") or {}
        if kind.get("codeValue") == "IMG_LOGO":
            words = re.sub(r"(?i)logo[a-z]*|\.\w+$", " ", clean(kind.get("shortName"))).replace("_", " ")
            for word in re.findall(r"[A-Za-z]{3,}", words):
                if not re.fullmatch(
                    r"(?i)image|img|header|banner|careers?|company|new|full|final|color|the|web|copy", word
                ):
                    return word
    return ""
