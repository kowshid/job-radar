"""Builds the web page: the files in the page folder, plus the data that they show.

site/radar.json has the companies and the nights. site/nights/<day>.json has the new jobs of one
night, the same ones as in the email.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from .links import Link
from .render import cut_at
from .store import Status, Store
from .text import count


def build(page: Path, site: Path, links: list[Link], store: Store, quiet_days: int, repo: str = "") -> None:
    """`repo` is "owner/name" on GitHub, so the page can link to the code."""
    shutil.rmtree(site, ignore_errors=True)
    shutil.copytree(page, site)
    status, reports = store.load_status(), store.reports()
    radar = {
        "repo": repo,
        "nights": [report["day"] for report in reversed(reports)],
        "companies": [
            _company(link, status.get(link.id), quiet_days)
            for link in sorted(links, key=lambda link: link.company.lower())
        ],
    }
    _write(site / "radar.json", radar)
    (site / "nights").mkdir()
    for report in reports:
        _write(site / "nights" / f"{report['day']}.json", _night(report))


def _company(link: Link, state: Status | None, quiet_days: int) -> dict:
    """The same rules as in the email, so both always agree."""
    if not state:
        kind, note = "waiting", "The next nightly run is the first check"
    elif state.problem:
        kind, note = "problem", f"Could not check: {state.problem}"
    elif state.silent() >= quiet_days:
        kind, note = "quiet", f"No new job for {count(state.silent(), 'day')}"
    else:
        kind, note = "fine", ""
    return {
        "name": link.company,
        "url": link.url,
        "open_jobs": state.open_jobs if state and state.last_ok else None,
        "last_new": state.last_new.isoformat() if state and state.last_new else "",
        "state": kind,
        "note": note,
    }


def _night(report: dict) -> dict:
    return {
        "links": report["links"],
        "read": report["links"] - len(report["problems"]),
        "open_jobs": report["open_jobs"],
        "most_per_site": report["most_per_site"],
        "cut": [f"{item['company']} ({cut_at(item)})" for item in report["cut"]],
        "jobs": [{part: job[part] for part in ("company", "title", "place", "match", "url")} for job in report["jobs"]],
    }


def _write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
