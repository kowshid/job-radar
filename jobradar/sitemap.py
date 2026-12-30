"""Finds jobs in the map of a site.

Sites list all their pages in a file for search engines, sitemap.xml. When the list on a career page is
cut short, for example because its link to page 2 is broken, that file still has every job.
"""

from __future__ import annotations

import re
from collections import Counter
from html import unescape
from os.path import commonprefix
from urllib.parse import unquote, urlsplit

from .models import Job, SourceError
from .pages import is_on_the_list_only
from .text import slug
from .web import Web

MOST_MAPS = 30  # some large sites cut their map in many files
ENOUGH = 3  # examples of a job's address that are needed to recognize the others

_MAP = re.compile(r"^\s*sitemap:\s*(\S+)", re.IGNORECASE | re.MULTILINE)
_ADDRESS = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*(.*?)\s*(?:\]\]>)?\s*</loc>", re.DOTALL)
_ABOUT_JOBS = re.compile(r"job|career|vacanc|position|opening|posting|requisition", re.IGNORECASE)
_SMALL_WORDS = set("a an and at by for from in of on or the to with".split())
_CAPITALS = set("ai api aws bi crm dba erp etl gcp hr ii iii it iv ml plm qa rn sap sql sre ui us usa ux vp".split())


async def find_more(jobs: dict[str, Job], total: int, web: Web) -> list[Job]:
    """The jobs that are in the map but not in `jobs`, when there are about `total` jobs. Their addresses look alike."""
    known = {job.url.rstrip("/"): job.title for job in jobs.values() if not is_on_the_list_only(job)}
    if len(known) < ENOUGH:
        return []
    start = commonprefix(list(known)).rsplit("/", 1)[0] + "/"
    parts = [address.removeprefix(start).split("/") for address in known]
    length = Counter(map(len, parts)).most_common(1)[0][0]
    titles = [slug(title) for title in known.values()]
    # Which part of an address says the title? Without it, there would be no name for the job.
    fits = [
        sum(len(part) == length and _alike(part[at], title) for part, title in zip(parts, titles))
        for at in range(length)
    ]
    if max(fits) < ENOUGH or urlsplit(start).path == "/":
        return []
    at = fits.index(max(fits))

    found = []
    for address in await _addresses(start, web):
        part = address.rstrip("/").removeprefix(start).split("/")
        if address.startswith(start) and len(part) == length and address.rstrip("/") not in known:
            found.append(Job(id="", title=_title(part[at]), url=address))
    return found if len(known) + len(found) <= total * 1.5 else []  # with many more, they are not only jobs


def _alike(part: str, title: str) -> bool:
    """Whether a part of an address is this title. Addresses can leave out signs and cut off the end."""
    part = slug(unquote(part))
    return len(part) > 3 and (part.startswith(title[:20]) or title.startswith(part[:20]))


async def _addresses(start: str, web: Web) -> list[str]:
    site = "/".join(start.split("/")[:3])
    try:
        _, robots = await web.get_page(f"{site}/robots.txt")
    except SourceError:
        robots = ""
    maps = _MAP.findall(robots) or [f"{site}/sitemap.xml"]
    seen: set[str] = set()
    addresses: list[str] = []
    while maps and len(seen) < MOST_MAPS:
        address = maps.pop(0)
        if address in seen or address.endswith(".gz"):
            continue
        seen.add(address)
        try:
            _, text = await web.get_page(address)
        except SourceError:
            continue
        inside = [unescape(found) for found in _ADDRESS.findall(text)]
        if "<sitemapindex" in text:  # a list of other maps
            maps = [inner for inner in inside if _ABOUT_JOBS.search(inner)] or inside
        else:
            addresses += inside
    return addresses


def _title(part: str) -> str:
    """ "senior-qa-engineer-with-sql" becomes "Senior QA Engineer with SQL"."""
    words = [word for word in re.split(r"[-_+\s]+", unquote(part)) if word]
    named = [
        word.upper() if word in _CAPITALS else word if word in _SMALL_WORDS else word.capitalize() for word in words
    ]
    return " ".join([named[0][:1].upper() + named[0][1:], *named[1:]]) if named else ""
