"""BrassRing: the page of a company has its ten newest jobs inside it, and hands out the key for the next ones."""

from __future__ import annotations

import json
import re
from html import unescape
from typing import Any
from urllib.parse import parse_qs, urlsplit

from selectolax.lexbor import LexborHTMLParser

from ..models import Job, Newest, SourceError
from ..text import clean, written_day
from ..web import Web

NAME = "BrassRing"
PAGE = 50
MOST = 100

_LINK = re.compile(r"\b([\w.-]+)/TGnewUI/Search/Home/Home[^\s\"'<>]*", re.I)


def find(text: str) -> list[str]:
    """A board is the address and two numbers, because companies can use an address of their own."""
    boards = []
    for link in _LINK.finditer(text):
        query = {name.lower(): value for name, value in parse_qs(urlsplit(unescape(link[0])).query).items()}
        if "partnerid" in query and "siteid" in query:
            boards.append(f"{link[1].lower()}/{query['partnerid'][0]}/{query['siteid'][0]}")
    return boards


async def read(board: str, web: Web) -> list[Job]:
    site, partner, number = board.split("/")
    async with web.session() as own:
        _, html = await own.get_page(f"https://{site}/TGnewUI/Search/Home/Home?partnerid={partner}&siteid={number}")
        page = LexborHTMLParser(html)
        try:
            data = json.loads(_hidden(page, "#searchResults"))
        except ValueError:
            raise SourceError("BrassRing shows no list of jobs under this link") from None
        total = int(data.get("TotalCount") or 0)
        place = clean(data.get("LocationCustomSolrFields")).lower().split(",")[0]
        jobs = _jobs(data.get("HotJobs"), place)
        if total > len(jobs):
            question = {
                "partnerId": partner,
                "siteId": number,
                "keyword": "",
                "location": "",
                "keywordCustomSolrFields": data.get("KeywordCustomSolrFields") or "",
                "locationCustomSolrFields": data.get("LocationCustomSolrFields") or "",
                "linkId": "",
                "Latitude": 0,
                "Longitude": 0,
                "facetfilterfields": {"Facet": []},
                "powersearchoptions": {"PowerSearchOption": []},
                "SortType": "LastUpdated",
                "encryptedSessionValue": _hidden(page, "#CookieValue"),
            }
            key = {"RFT": _hidden(page, "[name=__RequestVerificationToken]"), "X-Requested-With": "XMLHttpRequest"}
            for step in range(1, 1 + MOST // PAGE):
                try:
                    more = await own.post_json(
                        f"https://{site}/TgNewUI/Search/Ajax/ProcessSortAndShowMoreJobs",
                        {**question, "pageNumber": step},
                        key,
                    )
                    more = _jobs(more.get("Jobs"), place) if isinstance(more, dict) else {}
                except SourceError:  # then the ten newest have to do
                    break
                jobs = {**jobs, **more}
                if len(more) < PAGE:
                    break
    found = list(jobs.values())[:MOST]
    return Newest(found, total) if len(found) < total else found


def _hidden(page: LexborHTMLParser, name: str) -> str:
    field = page.css_first(f"input{name}")
    return (field.attributes.get("value") or "") if field else ""


def _jobs(data: Any, place: str) -> dict[str, Job]:
    jobs = {}
    for item in (data or {}).get("Job") or []:
        facts = {clean(fact.get("QuestionName")).lower(): clean(fact.get("Value")) for fact in item["Questions"]}
        jobs[facts["reqid"]] = Job(
            id=facts["reqid"],
            title=unescape(facts.get("jobtitle", "")),
            url=clean(item.get("Link")),
            place=unescape(facts.get(place, "")),
            posted=written_day(facts.get("lastupdated")),
        )
    return jobs
