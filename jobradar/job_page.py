"""Finds out which job is behind a link: the company and the position, for somebody who only typed the link.

Job Radar may have found this job itself, so the reports of the last nights come first. Then it reads the page of
the job. Most pages describe their job in a hidden block for Google, and nearly all name it in their title. The rest
can only come from the address. What nobody says stays empty, because a wrong name is worse than none.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import unescape
from urllib.parse import unquote, urlsplit

from selectolax.lexbor import LexborHTMLParser

from . import pages
from .applications import job_key
from .hidden import postings
from .links import Link, name_from_address
from .models import SourceError
from .reading import most_mentioned, tidy_name
from .store import Store
from .text import clean
from .titles import MODE, PLACE, STATES, is_title, split_title
from .web import Web

# These don't let programs read their pages, so it doesn't try.
NOT_FOR_PROGRAMS = {"linkedin.com": "LinkedIn", "indeed.com": "Indeed", "glassdoor.com": "Glassdoor"}

# Hiring systems and job boards that many companies share. Their own name is not the name of the company.
_SHARED = set(
    """
    adp applicantpro applicantstack applytojob ashbyhq avature bamboohr brassring breezy builtin careerbuilder
    clearancejobs csod dayforcehcm dice eightfold flexjobs governmentjobs greenhouse gusto handshake higheredjobs
    hrmdirect icims idealist isolvedhire jazzhr jobvite joinhandshake lever mitalent monster myworkdayjobs
    myworkdaysite oraclecloud paycomonline paycor paylocity personio pinpointhq recruitee recruitingbypaycor
    rippling silkroad simplyhired smartrecruiters successfactors taleo teamtailor themuse ukg ultipro usajobs
    wellfound workable ycombinator ziprecruiter zohorecruit
""".split()
)
_WITH_CODES = {"adp", "oracle", "paycom", "ukg"}  # their links have a code where others have the company's name

_BETWEEN = re.compile(r"\s+[|\u2013\u2014\u00b7\u2022\u00bb:-]+\s+|\s*\|\s*")
_NAMED = [
    re.compile(r"Job Application for (?P<position>.+) at (?P<company>.+)", re.I),  # Greenhouse
    re.compile(r"(?P<position>.+?) @ (?P<company>.+)"),  # Ashby
]


@dataclass
class Found:
    company: str = ""
    position: str = ""
    problem: str = ""  # why the page could not be read


async def look_up(link: str, store: Store, web: Web) -> Found:
    if job := _from_the_reports(link, store):
        return Found(job["company"], job["title"])
    if refusing := next((name for site, name in NOT_FOR_PROGRAMS.items() if _site(link).endswith(site)), ""):
        return Found(problem=f"{refusing} doesn't let programs read its pages")
    try:
        found = _on_the_page(*await web.get_page(link))
    except SourceError as error:
        found = Found(problem=str(error))
    known = [one for on_list in store.all_links().values() for one in on_list]
    found.company = _on_the_lists(link, known) or found.company or _company_in_address(link)
    found.position = found.position or _position_in_address(link)
    return found


def _from_the_reports(link: str, store: Store) -> dict | None:
    wanted = job_key(link)
    for name in store.all_links():
        for day in reversed(store.nights(name)):
            for job in store.load_report(name, day)["jobs"]:
                if job_key(job["url"]) == wanted:
                    return job
    return None


def _on_the_lists(link: str, known: list[Link]) -> str:
    """The name of a company that Job Radar watches, because somebody chose that name."""
    board, site = most_mentioned(link), _site(link)
    for one in known:
        if board and (one.system, one.board.split("?")[0].lower()) == (board[0], board[1].split("?")[0].lower()):
            return one.name
        if not board and f".{site}".endswith(f".{_site(one.url)}"):
            return one.name
    return ""


def _site(link: str) -> str:
    return urlsplit(link).netloc.lower().removeprefix("www.")


# What the page says


def _on_the_page(address: str, html: str) -> Found:
    if pages.is_waiting_room(html):
        raise SourceError(pages.PEOPLE_ONLY)
    found, described = Found(), postings(html)
    if len(described) == 1:  # with more of them, it is a list
        employer = described[0].get("hiringOrganization")
        employer = employer.get("name") if isinstance(employer, dict) else employer
        found = Found(tidy_name(_plain(employer)), _plain(described[0].get("title")))

    tree = LexborHTMLParser(html)
    title, heading = tree.css_first("title"), tree.css_first("h1")
    shared = tree.css_first('meta[property="og:title"]')
    titles = [clean(title.text()) if title else "", clean(shared.attributes.get("content")) if shared else ""]
    for named in [match for text in titles for pattern in _NAMED if (match := pattern.fullmatch(text))]:
        found.company = found.company or tidy_name(named["company"])
        found.position = found.position or named["position"]
    parts = [part for text in titles for part in _BETWEEN.split(text) if part]
    if not found.position:
        texts = [clean(heading.text(separator=" ")) if heading else "", *parts]
        found.position = next((job for text in texts if (job := _position_in(text))), "")
    if not found.company:
        name = _company_in(parts, found.position, address) or pages.company(html, address)
        found.company = "" if _letters(name) in _SHARED else name
    return found


def _plain(value: object) -> str:
    return clean(unescape(str(value or "")))


def _position_in(text: str) -> str:
    title = split_title(re.sub(r"\W*\b(?:job )?details$", "", text, flags=re.I))[0]
    return re.sub(r"\s+(?:in|at|for|with)$", "", title)  # "Engineer in Troy, MI" without its place


def _company_in(parts: list[str], position: str, address: str) -> str:
    """The part of the title that is in the address too: "Acme Labs" at jobs.lever.co/acmelabs/12."""
    names = {_letters(label) for label in _site(address).split(".")[:-1]} - _SHARED
    if (board := most_mentioned(address)) and board[0] not in _WITH_CODES:
        names.add(_letters(re.split(r"[./]", board[1])[0]))
    steps = {_letters(step) for step in urlsplit(address).path.split("/")} if _is_shared(address) else set()
    others = [part.removesuffix(position).strip() for part in parts if part != position]
    others = [part for part in others if part and not is_title(part) and not MODE.fullmatch(part)]
    for name in map(tidy_name, others):
        short = _letters(name)
        if len(short) >= 3 and (
            short in steps or any(len(one) >= 3 and (one in short or short in one) for one in names)
        ):
            return name
    # "Software Engineer - Acme - Troy, MI", as on Dice
    if len(parts) >= 3 and _position_in(parts[0]) == position and position and PLACE.search(parts[2]):
        return parts[1]
    return ""


def _is_shared(address: str) -> bool:
    return bool(_SHARED & set(_site(address).split(".")))


def _letters(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower().replace("&", "and"))


# What the address says


def _company_in_address(link: str) -> str:
    board = most_mentioned(link)
    if board and board[0] not in _WITH_CODES:
        return name_from_address(link, board[1])
    return "" if _is_shared(link) else name_from_address(link)


_NUMBER = re.compile(r"_[^_]*\d[^_]*$|^\d+\b|\W[A-Z]{0,4}\d{4,}[\w-]*$|\.html?$")
_STATE_AT_END = re.compile(rf"\s+(?:{'|'.join(STATES)})$", re.I)
_SHORT_WORDS = re.compile(r"\b(?:AI|AWS|ERP|II|III|IT|IV|QA|SAP|SQL|SRE|UI|UX)\b", re.I)


def _position_in_address(link: str) -> str:
    """For example DevOps Engineer from /job/Troy-MI/DevOps-Engineer_R123."""
    for step in reversed(urlsplit(link).path.split("/")):
        words = clean(re.sub(r"[-_+]+", " ", _NUMBER.sub("", unquote(step))))
        words = _STATE_AT_END.sub("", PLACE.sub("", words).strip(" ,"))
        if " " in words and is_title(words):
            if words == words.lower():
                words = _SHORT_WORDS.sub(lambda word: word[0].upper(), words.title()).replace("Devops", "DevOps")
            return words
    return ""
