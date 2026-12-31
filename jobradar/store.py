"""The data folder. Everything in it is a plain file, and there is no database.

Yours, to change by hand or on the website:

    lists/<name>.txt            the companies of one list (or .csv or .xlsx, see lists.py)
    subscribers.txt             who gets the email, one address on each line
    config.yml                  the job titles and the other settings

What the program remembers between nights:

    links.csv                   how to read each link
    status.csv                  how each link is doing
    jobs/<link>.tsv             every job on a link and the day it first appeared
    reports/<list>/<day>.json   what one email says, and who already got it

    private/                    passwords and keys, only for the user that runs the program
    private/applications/       the jobs that each person applied to, see applications.py
"""

from __future__ import annotations

import csv
import io
import json
import shutil
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path

from . import files, lists
from .links import Link, Request, key
from .links import load as load_links
from .links import save as save_links
from .models import Job, Newest
from .sources import UNKNOWN

# Days to remember a job that was taken down, in case it comes back. On a list that is only read in part,
# it can also be further down. Some companies move their old jobs back to the top.
KEEP_GONE, KEEP_UNSEEN = 30, 180
MANY = 50  # so many jobs at once on a web page can mean that more of its list came into view
OLD = 7  # days before the last reading
FEW = 5  # a list with fewer jobs than this can be replaced as a whole in one day
KEEP_REPORTS = 30  # days


@dataclass(slots=True)
class Saved:
    first_seen: date
    gone: date | None
    title: str


@dataclass
class Status:
    company: str = ""
    url: str = ""
    since: date | None = None  # the first day the link was read
    last_ok: date | None = None  # the last day the link could be read
    last_new: date | None = None  # the last day a new job appeared
    open_jobs: int | None = None
    problem: str = ""

    def silent(self) -> int:
        """Days without a new job. Without a known last job, count from the first day the link was read."""
        return (self.last_ok - (self.last_new or self.since)).days if self.last_ok else 0


def _day(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


def _text(day: date | None) -> str:
    return day.isoformat() if day else ""


class Store:
    def __init__(self, folder: Path):
        self.folder = folder
        self.lists_folder = folder / "lists"
        self.jobs_folder = folder / "jobs"
        self.reports_folder = folder / "reports"
        self.applications_folder = folder / "private" / "applications"
        self.links_file = folder / "links.csv"
        self.status_file = folder / "status.csv"
        self.config_file = folder / "config.yml"
        self.subscribers_file = folder / "subscribers.txt"
        self.private = folder / "private"

    # Lists and links

    def links(self, name: str) -> list[Link]:
        """The companies on a list, with what is known about their links."""
        known = load_links(self.links_file)
        return [_with_what_is_known(request, known) for request in lists.read(self.lists_folder, name)]

    def all_links(self) -> dict[str, list[Link]]:
        return {name: self.links(name) for name in lists.names(self.lists_folder)}

    def remember(self, links: list[Link]) -> None:
        """Keep what was found out about these links."""
        with files.alone(self.folder):
            known = load_links(self.links_file)
            for link in links:
                if link.system != UNKNOWN or key(link.url) not in known:
                    known[key(link.url)] = link
            save_links(self.links_file, list(known.values()))

    # Jobs

    def load_jobs(self, link_id: str) -> dict[str, Saved] | None:
        """Return None when the link was never read before."""
        path = self.jobs_folder / f"{link_id}.tsv"
        if not path.exists():
            return None
        jobs = {}
        for line in path.read_text(encoding="utf-8").splitlines()[1:]:
            job_id, first_seen, gone, title = line.split("\t", 3)
            jobs[job_id] = Saved(date.fromisoformat(first_seen), _day(gone), title)
        return jobs

    def save_jobs(self, link_id: str, jobs: dict[str, Saved]) -> None:
        lines = ["id\tfirst_seen\tgone\ttitle"]
        for job_id, job in sorted(jobs.items()):
            lines.append(f"{job_id}\t{job.first_seen.isoformat()}\t{_text(job.gone)}\t{job.title}")
        files.write(self.jobs_folder / f"{link_id}.tsv", "\n".join(lines) + "\n")

    # Status

    def load_status(self) -> dict[str, Status]:
        if not self.status_file.exists():
            return {}
        with self.status_file.open(newline="", encoding="utf-8") as file:
            return {
                row["link"]: Status(
                    company=row["company"],
                    url=row["url"],
                    since=_day(row["since"]),
                    last_ok=_day(row["last_ok"]),
                    last_new=_day(row["last_new"]),
                    open_jobs=int(row["open_jobs"]) if row["open_jobs"] else None,
                    problem=row["problem"],
                )
                for row in csv.DictReader(file)
            }

    def save_status(self, status: dict[str, Status]) -> None:
        text = io.StringIO()
        writer = csv.writer(text, lineterminator="\n")
        writer.writerow(["link", "company", "url", "since", "last_ok", "last_new", "open_jobs", "problem"])
        for link_id, state in sorted(status.items()):
            days = _text(state.since), _text(state.last_ok), _text(state.last_new)
            writer.writerow([link_id, state.company, state.url, *days, state.open_jobs, state.problem])
        files.write(self.status_file, text.getvalue())

    # Reports

    def report_file(self, name: str, day: date | str) -> Path:
        return self.reports_folder / name / f"{day}.json"

    def load_report(self, name: str, day: date | str) -> dict | None:
        path = self.report_file(name, day)
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def save_report(self, name: str, report: dict) -> None:
        files.write(self.report_file(name, report["day"]), json.dumps(report, indent=1, ensure_ascii=False) + "\n")

    def nights(self, name: str) -> list[str]:
        """The days that there is a report for, oldest first."""
        return sorted(path.stem for path in (self.reports_folder / name).glob("*.json"))

    # Tidying up

    def forget_others(self, all_links: dict[str, list[Link]], today: date) -> None:
        """Delete what belongs to links and lists that are gone, and old reports."""
        links = [link for of_list in all_links.values() for link in of_list]
        ids, keys = {link.id for link in links}, {key(link.url) for link in links}
        for path in self.jobs_folder.glob("*.tsv"):
            if path.stem not in ids:
                path.unlink()
        with files.alone(self.folder):
            save_links(self.links_file, [link for name, link in load_links(self.links_file).items() if name in keys])
        for folder in self.reports_folder.glob("*"):
            if folder.name not in all_links:
                shutil.rmtree(folder)
        for path in self.reports_folder.glob("*/*.json"):
            if date.fromisoformat(path.stem) < today - timedelta(days=KEEP_REPORTS):
                path.unlink()


def _with_what_is_known(request: Request, known: dict[str, Link]) -> Link:
    """What somebody typed in the list counts more than what was found out."""
    found = known.get(key(request.url), Link(request.url))
    link = replace(found, url=request.url, company=request.company or found.company)
    if request.system and (request.system, request.board) != (link.system, link.board):
        link.system, link.board = request.system, request.board
    return link


def _any_left(saved: dict[str, Saved], jobs: list[Job]) -> bool:
    before = {job_id for job_id, job in saved.items() if not job.gone}
    return min(len(before), len(jobs)) < FEW or any(job.id in saved for job in jobs)


def is_old(job: Job, last_ok: date | None) -> bool:
    """Whether it was there long before the last reading, by its own date."""
    return bool(job.posted and last_ok and job.posted < last_ok - timedelta(days=OLD))


def _end_of_the_new(jobs: list[Job], known: dict[str, Saved], web_page: bool) -> int:
    """The place in a partly read list where the new jobs end, when it shows no dates.

    A hiring system gives the newest jobs first. So the unknown jobs below the last known one were only out of sight.
    A web page can have any order. If it also starts with the newest, most of its unknown jobs stand above nearly all
    of the known ones. Otherwise it shows other old jobs each time, and only those above the first known one count.
    """
    known_at = [place for place, job in enumerate(jobs) if job.id in known]
    if not known_at:
        return len(jobs)
    if not web_page:
        return known_at[-1]
    few = len(known_at) // 10
    top = known_at[few]
    unknown_above = top - few
    unknown_below = known_at[-1] + 1 - len(known_at) - unknown_above
    return top if unknown_above >= unknown_below else known_at[0]


def compare(
    saved: dict[str, Saved] | None,
    jobs: list[Job],
    day: date,
    last_ok: date | None = None,
    web_page: bool = False,
) -> tuple[list[Job], dict[str, Saved]]:
    """Return the jobs that are new, and the updated memory.

    The first time a link is read, everything on it would look new. So then a job only counts
    when the site itself says it went live on `day`.

    When only the newest jobs of a long list were read, old ones move up into view as others are
    taken down. Those are not new: they are dated before the last reading, or stand too far down.

    An ordinary web page can show only the start of its list for a while, for example when its link
    to page 2 is broken. Jobs that it dates before last week were only out of sight. If it suddenly has
    far more jobs than before, only those with a recent date are new.

    When not one of the saved jobs is on a whole list, the jobs have other names now, because they are
    read in another way or the site has moved. Then it is the first time again.
    """
    if saved and not isinstance(jobs, Newest) and not _any_left(saved, jobs):
        saved = None
    first_time = saved is None
    memory = dict(saved or {})
    end = _end_of_the_new(jobs, memory, web_page)
    longer = web_page and sum(job.id not in memory for job in jobs) > max(MANY, len(memory))

    def is_new(place: int, job: Job) -> bool:
        if first_time:
            return bool(job.posted and job.posted >= day)
        if web_page and is_old(job, last_ok):
            return False
        if not longer and not isinstance(jobs, Newest):
            return True
        if job.posted and last_ok:
            return job.posted >= last_ok - timedelta(days=1)
        return place < end and not longer

    new = []
    for place, job in enumerate(jobs):
        known = memory.get(job.id)
        if known:
            known.gone = None
            known.title = job.title
        else:
            memory[job.id] = Saved(day, None, job.title)
            if is_new(place, job):
                new.append(job)

    still_open = {job.id for job in jobs}
    keep = KEEP_UNSEEN if isinstance(jobs, Newest) else KEEP_GONE
    for job_id, known in list(memory.items()):
        if job_id not in still_open:
            known.gone = known.gone or day
            if (day - known.gone).days > keep:
                del memory[job_id]
    return new, memory
