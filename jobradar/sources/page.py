"""An ordinary web page with jobs on it, such as the career page of a small company. See ../pages.py."""

from __future__ import annotations

from .. import pages, sitemap
from ..hidden import hidden_jobs
from ..models import Job, Newest, SourceError
from ..web import Web

NAME = "web page"
MOST_PAGES = 200


async def read(address: str, web: Web) -> list[Job]:
    """Follow "Next" from page to page, until there is nothing new."""
    jobs: dict[str, Job] = {}
    seen: set[str] = set()
    following, total = address, 0
    while following and following not in seen:
        if len(seen) == MOST_PAGES:
            return Newest(list(jobs.values()), max(total, len(jobs)))
        seen.add(following)
        here, html = await web.get_page(following)
        if pages.is_waiting_room(html):
            raise SourceError(pages.PEOPLE_ONLY)
        total = total or pages.how_many(html)
        fresh = [job for job in pages.find_jobs(html, here) if job.id not in jobs]
        if jobs and not fresh:
            break
        jobs |= {job.id: job for job in fresh}
        following = pages.next_page(html, here)
    if len(jobs) < total / 2:  # its next page doesn't work
        for job in await sitemap.find_more(jobs, total, web):
            pages.name_job(job, jobs)
            jobs[job.id] = job
    return list(jobs.values())


async def details(job: Job, board: str, web: Web) -> None:
    """The page of the job itself often says more than the list."""
    if pages.is_on_the_list_only(job) or (job.place and job.posted):
        return
    _, html = await web.get_page(job.url)
    for own in hidden_jobs(html)[:1]:
        job.title = own.title or job.title
        job.place = job.place or own.place
        job.posted = job.posted or own.posted


async def company(address: str, web: Web) -> str:
    here, html = await web.get_page(address)
    return pages.company(html, here)
