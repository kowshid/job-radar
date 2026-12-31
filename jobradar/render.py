"""Turns a report into an email: a subject, a plain text part, an HTML part and a CSV file.

The settings say which section each job goes into. That is worked out here and not saved in the report,
so a title that somebody adds counts from that moment on.
"""

from __future__ import annotations

import csv
import io
import textwrap
from datetime import date
from html import escape
from itertools import groupby

from .config import Config
from .match import section_of
from .text import count, slug

GMAIL_CUTS_AT = 95_000  # Gmail hides the end of emails above 102 KB
MOST_JOBS = 150  # in one section
MOST_LINKED = 40  # longer lists of companies are shown as plain names

# Colors that read well on white, and that mail apps can turn around for dark mode.
INK, SOFT, LINE, BLUE = "#1f2328", "#59636e", "#d1d9e0", "#0b57d0"


def subject(report: dict, config: Config) -> str:
    return f"{report['list']}: {headline(report, config)} - {_short(report['day'], year=True)}"


def headline(report: dict, config: Config) -> str:
    sections, others = sort_jobs(report, config)
    matching = sum(map(len, sections.values()))
    if report["links"] and len(report["problems"]) == report["links"]:
        return "Job check failed"
    if matching and others:
        return f"{count(matching, 'matching job')} and {count(len(others), 'other')}"
    if matching:
        return count(matching, "matching job")
    if others:
        return f"No matching jobs, {count(len(others), 'other')}"
    return "No new jobs"


def sort_jobs(report: dict, config: Config) -> tuple[dict[str, list[dict]], list[dict]]:
    """The jobs of each section that has any, in the order of the settings, and all other jobs."""
    sections: dict[str, list[dict]] = {name: [] for name in [*config.sections, ""]}
    for job in report["jobs"]:
        sections[section_of(job["title"], config)].append(job)
    others = sections.pop("")
    return {name: jobs for name, jobs in sections.items() if jobs}, others


def attachment(report: dict, config: Config) -> tuple[str, str] | None:
    """Every new job, also the ones that are in no section. None when there are none."""
    if not report["jobs"]:
        return None
    file = io.StringIO()
    writer = csv.writer(file, lineterminator="\n")
    writer.writerow(["section", "company", "title", "place", "posted", "link"])
    for job in report["jobs"]:
        cells = [job[part] for part in ("company", "title", "place", "posted", "url")]
        writer.writerow([_harmless(cell) for cell in (section_of(job["title"], config), *cells)])
    return f"new-jobs-{slug(report['list'])}-{report['day']}.csv", file.getvalue()


def _harmless(cell: str) -> str:
    """Spreadsheet apps run cells that start like a formula, so put a quote in front."""
    return "'" + cell if cell[:1] in ("=", "+", "-", "@") else cell


# Plain text


def text(report: dict, config: Config) -> str:
    sections, others = sort_jobs(report, config)
    lines = [_when(report), headline(report, config), *_numbers(sections), ""]

    for name, some in sections.items():
        lines += [f"{name.upper()}: {len(some):,}", ""]
        for company, titles in _grouped(some[:MOST_JOBS]):
            lines.append(company)
            for title, jobs in titles:
                lines.append(f"  {title}")
                lines += [f"    {_where_and_when(job)}{job['url']}" for job in jobs]
            lines.append("")
        if len(some) > MOST_JOBS:
            lines += [f"{len(some) - MOST_JOBS:,} more are in the attached file.", ""]
    if others:
        lines += ["OTHER NEW JOBS (all in the attached file)", ""]
        lines += [f"  {company}: {number}" for company, _, number in _tally(others)] + [""]
    if report["cut"]:
        lines += [_cut_heading(report).upper(), "", *_wrapped(_cut_note(report)), ""]
        lines += [f"  {item['company']}: {cut_at(item)}" for item in report["cut"]] + [""]
    if report["quiet"]:
        lines += [f"NO NEW JOBS FOR {report['quiet_days']} DAYS OR MORE", ""]
        lines += [f"  {item['company']}: {_days(item['days'])}" for item in report["quiet"]] + [""]
    if report["problems"]:
        lines += ["COULD NOT CHECK", ""]
        lines += [f"  {item['company']}: {item['problem']}" for item in report["problems"]] + [""]
    if report["started"]:
        lines += ["NOW WATCHING", ""]
        lines += [f"  {item['company']}: {count(item['open_jobs'], 'open job')}" for item in report["started"]] + [""]
    lines.append(_footer(report))
    return "\n".join(lines) + "\n"


# HTML


def html(report: dict, config: Config) -> str:
    """Show fewer jobs in each section if the email would otherwise be cut off."""
    most = MOST_JOBS
    while True:
        page = _page(report, config, most)
        if len(page.encode()) < GMAIL_CUTS_AT or most <= 10:
            return page
        most //= 2


def _page(report: dict, config: Config, most: int) -> str:
    sections, others = sort_jobs(report, config)
    body = [_paragraph(line) for line in _numbers(sections)]
    for name, some in sections.items():
        body.append(_heading(name, len(some)))
        for company, titles in _grouped(some[:most]):
            body.append(f'<p style="margin:20px 0 6px;font-size:14px;color:{SOFT}">{escape(company)}</p>')
            body += [_job(title, jobs) for title, jobs in titles]
        if len(some) > most:
            body.append(_paragraph(f"{len(some) - most:,} more are in the attached file."))
    if others:
        body.append(_heading("Other new jobs", len(others)))
        body.append(_table([(_link(url, company), f"{number:,}") for company, url, number in _tally(others)]))
        body.append(_paragraph("The attached file lists all of them."))
    if report["cut"]:
        body.append(_heading(_cut_heading(report)))
        body.append(_paragraph(_cut_note(report)))
        body.append(_companies(report["cut"], cut_at))
    if report["quiet"]:
        body.append(_heading(f"No new jobs for {report['quiet_days']} days or more"))
        body.append(_companies(report["quiet"], lambda item: _days(item["days"])))
    if report["problems"]:
        body.append(_heading("Could not check"))
        if len(report["problems"]) <= MOST_LINKED:
            body += [
                _with_note(_link(item["url"], item["company"]), escape(item["problem"])) for item in report["problems"]
            ]
        else:
            body.append(_companies(report["problems"], lambda item: item["problem"]))
    if report["started"]:
        body.append(_heading("Now watching"))
        body.append(_companies(report["started"], lambda item: count(item["open_jobs"], "open job")))

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(subject(report, config))}</title>
</head>
<body style="margin:0;padding:24px 16px;background:#ffffff;color:{INK};font:16px/1.5 -apple-system,'Segoe UI',Roboto,Arial,sans-serif">
<div style="max-width:640px;margin:0 auto">
<p style="margin:0;font-size:14px;color:{SOFT}">{escape(_when(report))}</p>
<h1 style="margin:4px 0 0;font-size:24px;line-height:1.25">{escape(headline(report, config))}</h1>
{chr(10).join(body)}
<p style="margin:40px 0 0;padding-top:16px;border-top:1px solid {LINE};font-size:14px;color:{SOFT}">{escape(_footer(report))}</p>
</div>
</body>
</html>
"""


def _job(title: str, jobs: list[dict]) -> str:
    """One title, with a link for each place it is offered in."""
    if len(jobs) == 1:
        where = escape(_where_and_when(jobs[0], end=""))
    else:
        where = "<br>".join(_link(job["url"], _where_and_when(job, end="") or "Open job") for job in jobs)
    return _with_note(_link(jobs[0]["url"], title, bold=True), where)


def _with_note(first: str, note: str) -> str:
    note = f'<br><span style="font-size:14px;color:{SOFT}">{note}</span>' if note else ""
    return f'<p style="margin:0 0 12px">{first}{note}</p>'


def _companies(items: list[dict], note) -> str:
    if len(items) <= MOST_LINKED:
        return _table([(_link(item["url"], item["company"]), escape(note(item))) for item in items])
    return _paragraph("; ".join(f"{item['company']} ({note(item)})" for item in items))


def _table(rows: list[tuple[str, str]]) -> str:
    lines = []
    for number, (left, right) in enumerate(rows):
        cell = "padding:8px 0;vertical-align:top" + (f";border-top:1px solid {LINE}" if number else "")
        lines.append(
            f'<tr><td style="{cell}">{left}</td><td style="{cell};padding-left:16px;text-align:right">{right}</td></tr>'
        )
    return f'<table role="presentation" style="width:100%;border-collapse:collapse">{"".join(lines)}</table>'


def _heading(words: str, number: int = 0) -> str:
    total = f' <span style="font-weight:400;color:{SOFT}">{number:,}</span>' if number else ""
    return f'<h2 style="margin:32px 0 8px;font-size:18px;line-height:1.3">{escape(words)}{total}</h2>'


def _paragraph(words: str) -> str:
    return f'<p style="margin:12px 0 0;font-size:14px;color:{SOFT}">{escape(words)}</p>'


def _link(url: str, words: str, bold: bool = False) -> str:
    if not url.lower().startswith(("http://", "https://")):
        return escape(words)
    weight = ";font-weight:600" if bold else ""
    return f'<a href="{escape(url)}" style="color:{BLUE};text-decoration:none{weight}">{escape(words)}</a>'


# Shared


def _numbers(sections: dict[str, list[dict]]) -> list[str]:
    """One line that says how many jobs each section has, if there is more than one."""
    return [", ".join(f"{name} {len(jobs):,}" for name, jobs in sections.items())] if len(sections) > 1 else []


def _grouped(jobs: list[dict]):
    """Group jobs by company, then by title. The list is already sorted that way."""
    for company, of_company in groupby(jobs, key=lambda job: job["company"]):
        titles = groupby(of_company, key=lambda job: job["title"].lower())
        groups = [list(same) for _, same in titles]
        yield company, [(same[0]["title"], same) for same in groups]


def _cut_heading(report: dict) -> str:
    return f"More than {report['most_per_site']} new jobs"


def _cut_note(report: dict) -> str:
    return f"Only {report['most_per_site']} are in this email: the ones in a section first, then the newest. See the rest here:"


def cut_at(item: dict) -> str:
    return f"{item['new']:,} or more" if item["or_more"] else f"{item['new']:,}"


def _wrapped(words: str) -> list[str]:
    return textwrap.wrap(words, 88)


def _tally(jobs: list[dict]) -> list[tuple[str, str, int]]:
    counts: dict[tuple[str, str], int] = {}
    for job in jobs:
        key = (job["company"], job["link"])
        counts[key] = counts.get(key, 0) + 1
    return sorted(((company, url, number) for (company, url), number in counts.items()), key=lambda row: -row[2])


def _where_and_when(job: dict, end: str = ": ") -> str:
    parts = [job["place"], f"posted {_short(job['posted'])}" if job["posted"] else ""]
    words = ", ".join(part for part in parts if part)
    return words + end if words else ""


def _footer(report: dict) -> str:
    read = report["links"] - len(report["problems"])
    return (
        f"Read {read:,} of {count(report['links'], 'link')} and {count(report['open_jobs'], 'open job')} "
        f"on {_short(report['day'], year=True)}. {'Jobs in other countries are left out. ' if report['only_us'] else ''}"
        "To stop getting this email, reply and ask."
    )


def _when(report: dict) -> str:
    return f"{report['list']}, {_long(report['day'])}"


def _days(number: int) -> str:
    return "30 days or more" if number >= 30 else count(number, "day")


def _short(day: str, year: bool = False) -> str:
    moment = date.fromisoformat(day)
    return f"{moment.day} {moment:%b}" + (f" {moment.year}" if year else "")


def _long(day: str) -> str:
    moment = date.fromisoformat(day)
    return f"{moment:%A}, {moment.day} {moment:%B} {moment.year}"
