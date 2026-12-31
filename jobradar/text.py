"""Small helpers for text and dates."""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timezone


def clean(value: object) -> str:
    """Turn anything into one line of text without extra spaces."""
    return " ".join(str(value or "").split())


def count(number: int, thing: str) -> str:
    """1 job, 2 jobs, 1,000 jobs"""
    return f"{number:,} {thing}{'' if number == 1 else 's'}"


def slug(value: str, longest: int = 70) -> str:
    """Make a short, safe file name. Long or unusual text gets a unique ending."""
    simple = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    if len(simple) <= longest and "?" not in value:
        return simple
    return simple[: longest - 9].strip("-") + "-" + hashlib.sha1(value.encode()).hexdigest()[:8]


def utc_day(value: object) -> date | None:
    """Read an ISO time, an ISO date or a time in milliseconds, and return its UTC day."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value / 1000, tz=timezone.utc).date()
        moment = datetime.fromisoformat(str(value))
    except (ValueError, OverflowError, OSError):
        return None
    if moment.tzinfo:
        moment = moment.astimezone(timezone.utc)
    return moment.date()


MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
WRITTEN_DAY = re.compile(
    r"\b(?:(?P<iso>\d{4}-\d{2}-\d{2})"
    r"|(?P<month>\d{1,2})/(?P<day>\d{1,2})/(?P<year>\d{4}|\d{2})"
    r"|(?P<word>[A-Z][a-z]{2})[a-z]*\.? (?P<day2>\d{1,2})(?:st|nd|rd|th)?,? (?P<year2>\d{4})"
    r"|(?P<day3>\d{1,2})[ -](?P<word3>[A-Z][a-z]{2})[a-z]*\.?,?[ -](?P<year3>\d{4}))\b"
)


def written_day(text: object) -> date | None:
    """Read a day the way people write it: 12/14/2026, Dec 14, 2026, 14 December 2026 or 2026-12-14."""
    found = WRITTEN_DAY.search(clean(text))
    if not found:
        return None
    part = found.groupdict()
    if part["iso"]:
        return utc_day(part["iso"])
    word = part["word"] or part["word3"]
    if word and word.lower() not in MONTHS:
        return None
    month = MONTHS.index(word.lower()) + 1 if word else int(part["month"])
    day = int(part["day"] or part["day2"] or part["day3"])
    if month > 12:  # 27/07/2026, as people write it outside the US
        month, day = day, month
    year = int(part["year"] or part["year2"] or part["year3"])
    try:
        return date(year + 2000 if year < 100 else year, month, day)
    except ValueError:
        return None


_FORMULA = ("=", "+", "-", "@")


def to_cell(text: str) -> str:
    """Spreadsheet apps run cells that start like a formula, so put a quote in front."""
    return f"'{text}" if text.startswith(_FORMULA) else text


def from_cell(cell: str) -> str:
    return cell[1:] if cell[:1] == "'" and cell[1:].startswith(_FORMULA) else cell


def with_mode(place: str, mode: str) -> str:
    """Add "remote" or "hybrid" to a place, unless the place already says it."""
    mode = clean(mode).lower().replace("_", "-")
    if mode not in ("remote", "hybrid") or mode in place.lower():
        return place
    return f"{place} ({mode})" if place else mode.capitalize()
