"""The nightly run: read every link, compare with last time, and write the report."""

from __future__ import annotations

import asyncio
import traceback
from collections import Counter
from dataclasses import dataclass
from datetime import date

from .adding import detect
from .clock import now
from .config import Config
from .links import Link
from .match import place_matches, title_matches
from .models import Job, Newest, SourceError
from .sources import SOURCES, UNKNOWN, can
from .store import Status, Store, compare
from .web import Web

LINKS_AT_ONCE = 100
LOOK_UP_SECONDS = 180
SUSPICIOUS = 5  # a link that had at least this many jobs and now has none probably broke


@dataclass
class Reading:
    link: Link
    jobs: list[Job] | None = None
    problem: str = ""


async def collect(links: list[Link], config: Config, store: Store, day: date, web: Web, minutes: float = 40) -> dict:
    """Read all links and save everything. Returns the report for the email."""
    known = store.load_status()
    status = {link.id: known[link.id] for link in links if link.id in known}
    # Links that were not read last time go first, in case time runs out again.
    links = sorted(links, key=lambda link: (status[link.id].last_ok if link.id in status else None) or date.min)

    new: list[tuple[Link, Job]] = []
    started, quiet, problems, cut = [], [], [], []
    for reading in await _read_all(links, web, minutes):
        link = reading.link
        state = status.setdefault(link.id, Status())
        state.company, state.url = link.company, link.url
        if reading.jobs == [] and state.open_jobs >= SUSPICIOUS:
            reading = Reading(link, None, f"it shows no jobs, but had {state.open_jobs:,} before")
        if reading.jobs is None:
            state.problem = reading.problem
            problems.append({"company": link.company, "url": link.url, "problem": reading.problem})
            continue

        web_page = link.system in ("page", "chrome")
        fresh, memory = compare(store.load_jobs(link.id), reading.jobs, day, state.last_ok, web_page)
        store.save_jobs(link.id, memory)
        new += [(link, job) for job in _best(fresh, config)]
        # If every job on a partly read list is new, there can be more below it.
        maybe_more = isinstance(reading.jobs, Newest) and len(fresh) == len(reading.jobs) > 0
        if len(fresh) > config.most_per_site or maybe_more:
            cut.append({"company": link.company, "url": link.url, "new": len(fresh), "or_more": maybe_more})
        state.last_new = _last_new(state, fresh, reading.jobs, day)
        state.last_ok = day
        state.open_jobs = getattr(reading.jobs, "total", len(reading.jobs))
        state.problem = ""
        if state.since is None:
            state.since = day
            started.append({"company": link.company, "url": link.url, "open_jobs": state.open_jobs})

        if state.silent() >= config.quiet_days:
            quiet.append({"company": link.company, "url": link.url, "days": state.silent()})

    jobs = await _sort_out(new, config, web)
    store.forget_others({link.id for link in links})
    store.save_status(status)

    report = {
        "day": day.isoformat(),
        "made_at": now().isoformat(timespec="seconds"),
        "links": len(links),
        "open_jobs": sum(status[link.id].open_jobs for link in links if status[link.id].last_ok == day),
        "quiet_days": config.quiet_days,
        "jobs": jobs,
        "started": sorted(started, key=_by_company),
        "quiet": sorted(quiet, key=lambda item: (-item["days"], *_by_company(item))),
        "problems": sorted(problems, key=_by_company),
        "most_per_site": config.most_per_site,
        "cut": sorted(cut, key=_by_company),
        "sent": {},
        "done": False,
    }
    _keep_unsent(store.load_report(day), report)
    store.save_report(report)
    store.drop_old_reports(day)
    return report


def _best(jobs: list[Job], config: Config) -> list[Job]:
    """At most `most_per_site` jobs: the ones with a matching title first, then the newest."""
    if len(jobs) <= config.most_per_site:
        return jobs
    order = sorted(jobs, key=lambda job: (not title_matches(job, config), -(job.posted or date.min).toordinal()))
    return order[: config.most_per_site]


async def _read_all(links: list[Link], web: Web, minutes: float) -> list[Reading]:
    if not links:
        return []
    gate = asyncio.Semaphore(LINKS_AT_ONCE)

    async def read(link: Link) -> Reading:
        async with gate:
            try:
                if link.system == UNKNOWN:  # it could not be read when it was added, so look again
                    found = await detect(link.url, web)
                    if found.jobs is not None:
                        return Reading(link, found.jobs)
                    return Reading(link, await SOURCES[found.system].read(found.board, web))
                return Reading(link, await SOURCES[link.system].read(link.where, web))
            except SourceError as error:
                return Reading(link, problem=str(error))
            except Exception as error:  # one odd site must never stop the others
                traceback.print_exc()
                return Reading(link, problem=f"the site sent something unexpected ({type(error).__name__})")

    tasks = {asyncio.create_task(read(link)): link for link in links}
    done, unfinished = await asyncio.wait(tasks, timeout=minutes * 60)
    for task in unfinished:
        task.cancel()
    await asyncio.gather(*unfinished, return_exceptions=True)
    readings = [task.result() for task in done]
    readings += [Reading(tasks[task], problem="there was no time left to read it") for task in unfinished]
    return readings


def _last_new(state: Status, fresh: list[Job], jobs: list[Job], day: date) -> date | None:
    if fresh:
        return day
    # The site's own dates help on the first day, and after days when it could not be read.
    dates = [min(job.posted, day) for job in jobs if job.posted]
    return max([*dates, *([state.last_new] if state.last_new else [])], default=None)


async def _sort_out(new: list[tuple[Link, Job]], config: Config, web: Web) -> list[dict]:
    """Mark the jobs that match, after looking up what the list left out."""
    new = list({job.url: (link, job) for link, job in new}.values())  # two links can lead to the same job
    wanted = [(link, job) for link, job in new if title_matches(job, config)]

    async def look_up(link: Link, job: Job) -> None:
        try:
            if can(link.system, "details"):
                await SOURCES[link.system].details(job, link.board, web)
        except Exception:  # the job is shown anyway, only with less detail
            pass

    looking = [asyncio.create_task(look_up(link, job)) for link, job in wanted]
    if looking:
        _, unfinished = await asyncio.wait(looking, timeout=LOOK_UP_SECONDS)
        for task in unfinished:
            task.cancel()
        await asyncio.gather(*unfinished, return_exceptions=True)
    matching = {id(job) for _, job in wanted if place_matches(job, config)}
    jobs = [
        {
            "company": link.company,
            "title": job.title,
            "place": job.place,
            "posted": job.posted.isoformat() if job.posted else "",
            "match": id(job) in matching,
            "url": job.url,
            "link": link.url,
        }
        for link, job in new
    ]
    return sorted(jobs, key=lambda job: (not job["match"], *_by_company(job), job["title"].lower(), job["place"]))


def _by_company(item: dict) -> tuple[str]:
    return (item["company"].lower(),)


def _keep_unsent(earlier: dict | None, report: dict) -> None:
    """If this day was read twice before the email went out, keep what the first reading found."""
    if not earlier or earlier["done"]:
        return
    seen = {job["url"] for job in report["jobs"]}
    numbers = Counter(job["link"] for job in report["jobs"])
    for job in earlier["jobs"]:
        if job["url"] not in seen and numbers[job["link"]] < report["most_per_site"]:
            numbers[job["link"]] += 1
            report["jobs"].append(job)
    report["jobs"].sort(key=lambda job: (not job["match"], *_by_company(job), job["title"].lower(), job["place"]))
    for part in ("started", "cut"):
        seen = {item["url"] for item in report[part]}
        report[part] += [item for item in earlier[part] if item["url"] not in seen]
    report["sent"] = earlier["sent"]
