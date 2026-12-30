"""An ordinary web page with jobs on it, such as the career page of a small company. See ../pages.py."""

from __future__ import annotations

from .. import pages
from ..models import Job, Newest, SourceError
from ..web import Web

NAME = "web page"
MOST_PAGES = 200


async def read(address: str, web: Web) -> list[Job]:
    """Follow "Next" from page to page, until there is nothing new."""
    jobs: dict[str, Job] = {}
    seen: set[str] = set()
    following = address
    while following and following not in seen:
        if len(seen) == MOST_PAGES:
            return Newest(list(jobs.values()), len(jobs))
        seen.add(following)
        here, html = await web.get_page(following)
        if pages.is_waiting_room(html):
            raise SourceError(pages.PEOPLE_ONLY)
        fresh = [job for job in pages.find_jobs(html, here) if job.id not in jobs]
        if jobs and not fresh:
            break
        jobs |= {job.id: job for job in fresh}
        following = pages.next_page(html, here)
    return list(jobs.values())


async def company(address: str, web: Web) -> str:
    here, html = await web.get_page(address)
    return pages.company(html, here)
