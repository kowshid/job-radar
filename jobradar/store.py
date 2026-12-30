"""What the program remembers between nights.

Everything is plain text in the data folder, so each change shows up in git:

    data/jobs/<link>.tsv        every job on a link and the day it first appeared
    data/status.csv             how each link is doing
    data/reports/<day>.json     what one email says, and which subscribers already got it
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from .models import Job, Newest

KEEP_GONE = 30  # days to remember a job that was taken down, in case it comes back
MANY = 50  # so many jobs at once on a web page can mean that more of its list came into view
OLD = 7  # days before the last reading
FEW = 5  # a list with fewer jobs than this can be replaced as a whole in one day
KEEP_REPORTS = 30  # days


@dataclass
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
    open_jobs: int = 0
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
        self.jobs_folder = folder / "jobs"
        self.reports_folder = folder / "reports"
        self.status_file = folder / "status.csv"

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
        self.jobs_folder.mkdir(parents=True, exist_ok=True)
        lines = ["id\tfirst_seen\tgone\ttitle"]
        for job_id, job in sorted(jobs.items()):
            lines.append(f"{job_id}\t{job.first_seen.isoformat()}\t{_text(job.gone)}\t{job.title}")
        (self.jobs_folder / f"{link_id}.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")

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
                    open_jobs=int(row["open_jobs"] or 0),
                    problem=row["problem"],
                )
                for row in csv.DictReader(file)
            }

    def save_status(self, status: dict[str, Status]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        with self.status_file.open("w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file, lineterminator="\n")
            writer.writerow(["link", "company", "url", "since", "last_ok", "last_new", "open_jobs", "problem"])
            for link_id, state in sorted(status.items()):
                writer.writerow(
                    [
                        link_id,
                        state.company,
                        state.url,
                        _text(state.since),
                        _text(state.last_ok),
                        _text(state.last_new),
                        state.open_jobs,
                        state.problem,
                    ]
                )

    def forget_others(self, link_ids: set[str]) -> None:
        """Delete the saved jobs of links that are no longer on the list."""
        for path in self.jobs_folder.glob("*.tsv"):
            if path.stem not in link_ids:
                path.unlink()

    # Reports

    def load_report(self, day: date) -> dict | None:
        path = self.reports_folder / f"{day.isoformat()}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def save_report(self, report: dict) -> None:
        self.reports_folder.mkdir(parents=True, exist_ok=True)
        path = self.reports_folder / f"{report['day']}.json"
        path.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    def reports(self) -> list[dict]:
        """All kept reports, oldest first."""
        return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(self.reports_folder.glob("*.json"))]

    def drop_old_reports(self, today: date) -> None:
        for path in self.reports_folder.glob("*.json"):
            if date.fromisoformat(path.stem) < today - timedelta(days=KEEP_REPORTS):
                path.unlink()


def _any_left(saved: dict[str, Saved], jobs: list[Job]) -> bool:
    before = {job_id for job_id, job in saved.items() if not job.gone}
    return min(len(before), len(jobs)) < FEW or any(job.id in saved for job in jobs)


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
    taken down. Those are not new: they are dated before the last reading, or stand below every
    job that is known already.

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
    bottom = max((place for place, job in enumerate(jobs) if job.id in memory), default=len(jobs))
    longer = web_page and sum(job.id not in memory for job in jobs) > max(MANY, len(memory))

    def is_new(place: int, job: Job) -> bool:
        if first_time:
            return bool(job.posted and job.posted >= day)
        if web_page and job.posted and last_ok and job.posted < last_ok - timedelta(days=OLD):
            return False
        if not longer and not isinstance(jobs, Newest):
            return True
        if job.posted and last_ok:
            return job.posted >= last_ok - timedelta(days=1)
        return place < bottom and not longer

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
    for job_id, known in list(memory.items()):
        if job_id not in still_open:
            known.gone = known.gone or day
            if (day - known.gone).days > KEEP_GONE:
                del memory[job_id]
    return new, memory
