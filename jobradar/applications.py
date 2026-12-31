"""The jobs that people applied to.

Everybody who can log in has a file of their own, private/applications/<email>.csv, and the website shows it to
nobody else. It is an ordinary table, so Excel and Numbers can open it too.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import astuple, dataclass, fields, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from . import files
from .links import key, parse
from .text import clean, from_cell, to_cell, written_day

STATUSES = ("Applied", "Interview", "Offer", "Rejected")
LONGEST = {"company": 100, "position": 200, "notes": 2000, "link": 2000}


class ApplicationError(Exception):
    """The message is written for people."""


@dataclass(frozen=True)
class Application:
    day: str  # when they applied, such as 2026-12-31
    company: str
    position: str
    status: str
    notes: str
    link: str


COLUMNS = [column.name for column in fields(Application)]


def path_for(folder: Path, email: str) -> Path:
    return folder / f"{quote(email, safe='@+')}.csv"


def load(path: Path) -> list[Application]:
    """The newest first."""
    if not path.exists():
        return []
    rows = csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"), newline=""))
    if "link" not in (rows.fieldnames or COLUMNS):  # better than to write over a file that it doesn't understand
        raise ApplicationError(f"I can't read {path.name}. Its first line should be {','.join(COLUMNS)}")
    found = [_from_row(row) for row in rows if any(row.values())]
    return sorted(reversed(found), key=lambda one: one.day, reverse=True)


def _from_row(row: dict[str, str]) -> Application:
    """Excel writes days in its own way when somebody saves the file with it."""
    parts = {column: from_cell(row.get(column) or "") for column in COLUMNS}
    day = written_day(parts["day"])
    parts["day"] = day.isoformat() if day else ""
    parts["status"] = parts["status"] if parts["status"] in STATUSES else STATUSES[0]
    return Application(**parts)


def get(path: Path, link: str) -> Application:
    return _there(load(path), link)


def add(path: Path, link: str, day: str = "", company: str = "", position: str = "") -> Application:
    new = Application(
        day=_checked("day", day or _today().isoformat()),
        company=_checked("company", company),
        position=_checked("position", position),
        status=STATUSES[0],
        notes="",
        link=_checked("link", link),
    )
    with _changing(path) as found:
        if _find(found, new.link):
            raise ApplicationError("This job is in your tracker already.")
        found.append(new)
    return new


def change(path: Path, link: str, **parts: str) -> Application:
    parts = {name: _checked(name, value) for name, value in parts.items()}
    with _changing(path) as found:
        old = _there(found, link)
        new = replace(old, **parts)
        found[found.index(old)] = new
    return new


def fill_in(path: Path, link: str, parts: dict[str, str]) -> Application:
    """Add what the page of the job says, but only where nobody wrote anything."""
    with _changing(path) as found:
        old = _there(found, link)
        parts = {name: _checked(name, value) for name, value in parts.items() if not getattr(old, name)}
        new = replace(old, **parts)
        found[found.index(old)] = new
    return new


def remove(path: Path, link: str) -> None:
    with _changing(path) as found:
        found.remove(_there(found, link))


@contextmanager
def _changing(path: Path) -> Iterator[list[Application]]:
    """Change the list while nobody else does. When something is wrong, nothing is saved."""
    with files.alone(path.parent.parent, "applications"):
        found = load(path)[::-1]  # in the file, a new one goes to the end
        yield found
        text = io.StringIO(newline="")
        writer = csv.writer(text, lineterminator="\n")
        writer.writerow(COLUMNS)
        writer.writerows([to_cell(value) for value in astuple(one)] for one in found)
        files.write(path, text.getvalue(), private=True)


def _find(found: list[Application], link: str) -> Application | None:
    wanted = job_key(link)
    return next((one for one in found if job_key(one.link) == wanted), None)


def _there(found: list[Application], link: str) -> Application:
    one = _find(found, link)
    if not one:
        raise ApplicationError("This job is not in your tracker any more.")
    return one


# What somebody typed

_LINK = re.compile(r"https?://(?:[\w-]+\.)+[a-z][\w-]*(?::\d+)?(?:[/?#]\S*)?", re.I)


def _checked(name: str, value: str) -> str:
    """The value the way it is saved. Raises ApplicationError when it can't be right."""
    if not isinstance(value, str):
        raise ApplicationError(f"The {name} has to be text.")
    if name in ("company", "position"):  # they can come from a page, and then nobody can make them shorter
        return clean(value)[: LONGEST[name]]
    if name == "status":
        if value not in STATUSES:
            raise ApplicationError(f"The status has to be one of these: {', '.join(STATUSES)}.")
        return value
    if name == "day":
        return _day(value.strip())
    value = _link(value.strip()) if name == "link" else "\n".join(line.rstrip() for line in value.strip().splitlines())
    if len(value) > LONGEST[name]:
        raise ApplicationError(f"The {name} can have {LONGEST[name]:,} characters, and this has {len(value):,}.")
    return value


def _link(text: str) -> str:
    if not _LINK.fullmatch(text):  # maybe there are words around it, or it starts with www.
        found = parse(text)
        text = found[0].url if len(found) == 1 else ""
    if not _LINK.fullmatch(text):
        raise ApplicationError("I need the link of one job, such as https://acme.com/jobs/123")
    return _to_the_job(text)


def _day(text: str) -> str:
    try:
        day = date.fromisoformat(text)
    except ValueError:
        raise ApplicationError("The day should look like 2026-12-31.") from None
    if not date(2000, 1, 1) <= day <= _today() + timedelta(days=1):  # it can be tomorrow already where they are
        raise ApplicationError("The day can't be in the future.")
    return day.isoformat()


def _today() -> date:
    return datetime.now(timezone.utc).date()


# Links

_TRACKING = re.compile(r"utm_\w+|gh_src|source|src|trk\w*|trackingid|refid|fbclid|gclid", re.I)


def job_key(link: str) -> str:
    """The same for every link to one job, no matter where somebody found it."""
    address, _, query = _to_the_job(link).partition("?")
    query, mark, words = query.partition("#")
    kept = [(name, value) for name, value in parse_qsl(query) if not _TRACKING.fullmatch(name)]
    return key(address + ("?" + urlencode(kept) if kept else "") + mark + words)


def _to_the_job(link: str) -> str:
    """LinkedIn and Indeed have many addresses for one job: in a search, in an email and so on. This is the short one."""
    parts = urlsplit(link)
    site, query = parts.netloc.lower(), dict(parse_qsl(parts.query))
    if site.endswith("linkedin.com"):
        in_path = re.search(r"/jobs/view/(?:[^/]*-)?(\d+)/?$", parts.path)
        job = in_path[1] if in_path else query.get("currentJobId", "")
        return f"https://www.linkedin.com/jobs/view/{job}/" if job.isdigit() else link
    if site.endswith("indeed.com"):
        job = query.get("vjk") or query.get("jk", "")
        return f"https://{site}/viewjob?jk={job}" if job.isalnum() else link
    return link
