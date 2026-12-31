"""The nightly run: read every link once, compare with last time, and write a report for each list."""

from __future__ import annotations

import asyncio
import time
import traceback
from collections import Counter
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import date

from . import lists
from .clock import now, us_day
from .config import Config
from .links import Link, key
from .match import title_matches
from .models import Job, Newest, SourceError
from .places import in_the_us, is_abroad
from .reading import read_link
from .sources import SOURCES, can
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


@dataclass
class Night:
    """What one night brought for one link."""

    state: Status
    new: list[Job] = field(default_factory=list)
    started: bool = False
    cut: dict | None = None


async def collect(
    all_links: dict[str, list[Link]], config: Config, store: Store, day: date, web: Web, minutes: float = 45
) -> dict[str, dict]:
    """Read all links and save everything. Returns the reports for the emails, by the name of the list."""
    known, nights = store.load_status(), {}
    async for reading in _read_all(all_links, known, web, minutes):
        link = reading.link
        if link.id not in nights:  # two addresses can lead to the same jobs
            nights[link.id] = _compare(reading, known.get(link.id) or Status(), config, store, day)
        store.remember([link])

    matching = await _look_up(nights, all_links, config, web)
    store.forget_others(all_links, day)
    store.save_status({link_id: night.state for link_id, night in nights.items()})

    reports = {name: _report(name, links, nights, matching, config, day) for name, links in all_links.items() if links}
    for name, report in reports.items():
        _keep_unsent(store.load_report(name, day), report)
        store.save_report(name, report)
    return reports


async def look(
    all_links: dict[str, list[Link]],
    config: Config,
    store: Store,
    web: Web,
    tell: Callable[[Link, Status], None] = lambda link, state: None,
    minutes: float = 30,
) -> None:
    """Read links for the first time, right after they were added. The nightly run finds their new jobs."""
    known = store.load_status()
    first = {name: [link for link in links if link.id not in known] for name, links in all_links.items()}
    async for reading in _read_all(first, known, web, minutes):
        link, state = reading.link, Status(problem=reading.problem)
        if reading.jobs is not None:
            state.open_jobs = _number(_wanted(reading.jobs, config))
        state.company, state.url = link.name, link.url
        known.setdefault(link.id, state)
        store.remember([link])
        store.save_status(known)
        tell(link, known[link.id])


async def _read_all(
    all_links: dict[str, list[Link]], known: dict[str, Status], web: Web, minutes: float
) -> AsyncIterator[Reading]:
    """Read each address once, and give back each reading as soon as it is there."""
    same: dict[str, list[Link]] = {}
    for links in all_links.values():
        for link in links:
            same.setdefault(key(link.url), []).append(link)
    gate = asyncio.Semaphore(LINKS_AT_ONCE)

    async def read(link: Link) -> Reading:
        async with gate:
            try:
                return Reading(link, await read_link(link, web))
            except SourceError as error:
                return Reading(link, problem=str(error))
            except Exception as error:  # one odd site must never stop the others
                traceback.print_exc()
                return Reading(link, problem=f"the site sent something unexpected ({type(error).__name__})")

    def last_ok(link: Link) -> date:
        return (known[link.id].last_ok if link.id in known else None) or date.min

    # Links that were not read last time go first, in case time runs out again.
    first = sorted((links[0] for links in same.values()), key=last_ok)
    waiting = {asyncio.create_task(read(link)): link for link in first}
    until = time.monotonic() + minutes * 60
    while waiting:
        left = until - time.monotonic()
        done, _ = await asyncio.wait(waiting, timeout=max(left, 0), return_when=asyncio.FIRST_COMPLETED)
        readings = [task.result() for task in done]
        if not done:
            readings = [Reading(link, problem="there was no time left to read it") for link in waiting.values()]
            for task in waiting:
                task.cancel()
            await asyncio.gather(*waiting, return_exceptions=True)
            done = set(waiting)
        for task in done:
            del waiting[task]
        for reading in readings:
            for link in same[key(reading.link.url)]:  # on other lists too, maybe with another name
                link.system, link.board = reading.link.system, reading.link.board
                link.company = link.company or reading.link.company
            yield reading


def _wanted(jobs: list[Job], config: Config) -> list[Job]:
    return in_the_us(jobs) if config.only_us else jobs


def _number(jobs: list[Job]) -> int:
    return getattr(jobs, "total", len(jobs))


def _compare(reading: Reading, state: Status, config: Config, store: Store, day: date) -> Night:
    """Find the new jobs of one link, and remember all of them."""
    link, night = reading.link, Night(state)
    state.company, state.url = link.name, link.url
    if reading.jobs == [] and (state.open_jobs or 0) >= SUSPICIOUS:
        reading = Reading(link, None, f"it shows no jobs, but had {state.open_jobs:,} before")
    if reading.jobs is None:
        state.problem = reading.problem
        return night

    jobs = _wanted(reading.jobs, config)
    web_page = link.system in ("page", "chrome")
    fresh, memory = compare(store.load_jobs(link.id), jobs, day, state.last_ok, web_page)
    store.save_jobs(link.id, memory)
    night.new = _best(fresh, config)
    # If every job on a partly read list is new, there can be more below it.
    maybe_more = isinstance(jobs, Newest) and len(fresh) == len(jobs) > 0
    if len(fresh) > config.most_per_site or maybe_more:
        night.cut = {"new": len(fresh), "or_more": maybe_more}
    state.last_new = _last_new(state, fresh, jobs, day)
    state.last_ok = day
    state.open_jobs = _number(jobs)
    state.problem = ""
    night.started = state.since is None
    state.since = state.since or day
    return night


def _best(jobs: list[Job], config: Config) -> list[Job]:
    """At most `most_per_site` jobs: the ones with a matching title first, then the newest."""
    if len(jobs) <= config.most_per_site:
        return jobs
    order = sorted(jobs, key=lambda job: (not title_matches(job, config), -(job.posted or date.min).toordinal()))
    return order[: config.most_per_site]


def _last_new(state: Status, fresh: list[Job], jobs: list[Job], day: date) -> date | None:
    if fresh:
        return day
    # The site's own dates help on the first day, and after days when it could not be read.
    dates = [min(job.posted, day) for job in jobs if job.posted]
    return max([*dates, *([state.last_new] if state.last_new else [])], default=None)


async def _look_up(nights: dict[str, Night], all_links: dict[str, list[Link]], config: Config, web: Web) -> set[str]:
    """Fill in what the lists left out for jobs with a matching title. Returns the addresses of those jobs."""
    links = {link.id: link for of_list in all_links.values() for link in of_list}
    wanted = [(links[name], job) for name, night in nights.items() for job in night.new if title_matches(job, config)]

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
    if config.only_us:  # now that their places are known
        for night in nights.values():
            night.new = [job for job in night.new if not (title_matches(job, config) and is_abroad(job.place))]
    return {job.url for _, job in wanted}


def _report(
    name: str, links: list[Link], nights: dict[str, Night], matching: set[str], config: Config, day: date
) -> dict:
    """What the email of one list says."""
    links, today = list({link.id: link for link in links}.values()), us_day(now())
    jobs, started, quiet, problems, cut, open_jobs = {}, [], [], [], [], 0
    for link in links:
        night, about = nights[link.id], {"company": link.name, "url": link.url}
        state = night.state
        for job in night.new:
            jobs.setdefault(  # two links can lead to the same job
                job.url,
                {
                    "company": link.name,
                    "title": job.title,
                    "place": job.place,
                    "posted": min(job.posted, today).isoformat() if job.posted else "",
                    "match": job.url in matching,
                    "url": job.url,
                    "link": link.url,
                },
            )
        if state.problem:
            problems.append({**about, "problem": state.problem})
            continue
        open_jobs += state.open_jobs or 0
        if night.started:
            started.append({**about, "open_jobs": state.open_jobs})
        if night.cut:
            cut.append({**about, **night.cut})
        if state.silent() >= config.quiet_days:
            quiet.append({**about, "days": state.silent()})
    return {
        "list": lists.title(name),
        "day": day.isoformat(),
        "made_at": now().isoformat(timespec="seconds"),
        "links": len(links),
        "open_jobs": open_jobs,
        "only_us": config.only_us,
        "quiet_days": config.quiet_days,
        "jobs": sorted(jobs.values(), key=_by_match),
        "started": sorted(started, key=_by_company),
        "quiet": sorted(quiet, key=lambda item: (-item["days"], *_by_company(item))),
        "problems": sorted(problems, key=_by_company),
        "most_per_site": config.most_per_site,
        "cut": sorted(cut, key=_by_company),
        "sent": {},
        "done": False,
    }


def _by_company(item: dict) -> tuple[str]:
    return (item["company"].lower(),)


def _by_match(job: dict) -> tuple:
    return (not job["match"], *_by_company(job), job["title"].lower(), job["place"])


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
    report["jobs"].sort(key=_by_match)
    for part in ("started", "cut"):
        seen = {item["url"] for item in report[part]}
        report[part] += [item for item in earlier[part] if item["url"] not in seen]
    report["sent"] = earlier["sent"]
