"""Tells which jobs are in the US, from the words that each site uses for a place.

When it isn't clear, the job stays: one job too many is better than a missed one.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from .models import Job, Newest
from .titles import STATES

_NAMES = "|".join(name.replace("_", " ") for name in STATES.values())
_CODES = {*STATES, "PR", "GU", "VI"}
_IN_THE_US = re.compile(
    rf"\bUSA?\b|\bU\.S\.|(?i:\b(?:United States|{_NAMES}|Puerto Rico|New England|Washington,? D\.?C)\b)"
)
_ENDS_WITH_US = re.compile(rf", (?:{'|'.join(STATES)}), (?:USA?|United States)\b")

_REGIONS = {"emea", "apac", "latam", "europe", "european union", "eu", "asia", "asia pacific", "middle east", "africa"}
_REGIONS |= {"latin america", "south america", "central america"}
# Codes of Canadian provinces, and of countries that also mean something else in a list of jobs
_PROVINCES = {"ON", "QC", "BC", "AB", "MB", "SK", "NS", "NB", "NL"}
_ALSO_WORDS = {
    "IT",
    "HR",
    "QA",
    "AI",
    "PM",
    "BA",
    "NA",
    "AS",
    "TV",
    "RE",
    "TO",
    "AM",
    "IS",
    "BE",
    "NO",
    "SO",
    "DO",
    "CV",
}

_MORE = re.compile(r"\s*\+\s*\d+\s*more.*|\s*(?:\u2026|\.\.\.)$", re.I)
_SEVERAL = re.compile(r"[;|\n\u2022]| / | or | and ")
_PIECES = re.compile(
    r"\s*[,()\[\]:]\s*|\s+[-\u2013\u2014]\s*|\s*[-\u2013\u2014]\s+|(?<=^[A-Z]{2})-|(?<=^[A-Z]{3})-|(?<=-[A-Z]{2})-"
)
_ZIP = re.compile(r"\s*\d{5}(?:-\d{4})?$")
_NOT_A_PLACE = re.compile(
    r"\b(?:fully |100% )?(?:remote|hybrid|on-?site|in-?office|home-?based|home ?office|office|anywhere(?: in)?|nationwide|work from home|based)\b",
    re.I,
)


@dataclass
class Country:
    names: set[str]  # also of its best-known parts
    cities: set[str]


@cache
def _world() -> tuple[dict[str, Country], set[str], set[str]]:
    """The countries by their codes, the names of countries, and the cities that can only be abroad."""
    countries, names, abroad = {}, set(_REGIONS), set()
    for line in Path(__file__).with_name("world.tsv").read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            continue
        code, long_code, named, cities = line.split("\t")
        country = Country(set(named.split("|")), {city.lstrip("*") for city in cities.split("|") if city})
        countries[code] = countries[long_code] = country
        names |= country.names
        abroad |= {city for city in cities.split("|") if city and not city.startswith("*")}
    for province in _PROVINCES:
        countries.setdefault(province, countries["CA"])
    return countries, names - {"georgia", "jersey"}, abroad


def in_the_us(jobs: list[Job]) -> list[Job]:
    """Leave out the jobs abroad. Jobs in the US stay, and so do those that don't say where they are."""
    # Where "Atlanta, GA, US" is on the same list, "MA" alone is Morocco and not Massachusetts.
    ends_with_country = any(_ENDS_WITH_US.search(job.place) for job in jobs)
    here = [job for job in jobs if not is_abroad(job.place, ends_with_country)]
    return Newest(here, jobs.total) if isinstance(jobs, Newest) else here


def is_abroad(place: str, ends_with_country: bool = False) -> bool:
    """A job can be offered in several places. It is only abroad when none of them can be in the US."""
    found = {_where(part, ends_with_country) for part in _SEVERAL.split(_MORE.sub("", place))}
    return "abroad" in found and "us" not in found


def names_a_place_abroad(text: str) -> bool:
    """For a line that may be about something else. A code such as "DE" then only counts next to a city that has it."""
    return len(text) <= 80 and _where(_MORE.sub("", text), False, only_names=True) == "abroad"


def _where(place: str, ends_with_country: bool, only_names: bool = False) -> str:
    """Either "us", or "abroad", or "" when it can't be told."""
    if _IN_THE_US.search(place):
        return "us"
    countries, names, abroad = _world()
    pieces = [_NOT_A_PLACE.sub("", _ZIP.sub("", piece)).strip(" .-/") for piece in _PIECES.split(place)]
    pieces = [piece for piece in pieces if piece]
    words = [_plain(piece) for piece in pieces]

    for number, piece in enumerate(pieces):
        code = piece if piece in _CODES else ""
        if not code and (ending := re.search(r"\s([A-Z]{2})$", piece)) and ending[1] in _CODES:  # "Austin TX"
            code = ending[1]
        if code:
            country, others = countries.get(code), words[:number] + words[number + 1 :]
            if not country:
                return "us"
            if not others:
                return "abroad" if piece == code and ends_with_country else "us"
            # "Bogota, CO" is in Colombia. But "Ontario, CA" is a city, so a first word only counts as one.
            named = country.names & set(others[number > 0 :]) or code == "CA" and _PROVINCES & set(pieces)
            return "abroad" if named or country.cities & set(others) else "us"

    for number, (piece, name) in enumerate(zip(pieces, words, strict=True)):
        if name in names or name in abroad:
            return "abroad"
        others = set(words[:number] + words[number + 1 :])
        if others and piece in countries:
            sure = not only_names and (piece not in _ALSO_WORDS or ends_with_country)
            if sure or others & countries[piece].cities:
                return "abroad"
        parts = name.split()
        if any(" ".join(parts[:-n]) in abroad and " ".join(parts[-n:]) in names for n in range(1, len(parts))):
            return "abroad"  # "Toronto Canada"
    return ""


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z]+", " ", text).split())
