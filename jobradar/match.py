"""Finds the section that a job belongs to by its title, and changes the titles of a section."""

from __future__ import annotations

import re
from functools import cache

from .config import Config, ConfigError

LONGEST = 80  # letters in a title to look for


def section_of(title: str, config: Config) -> str:
    """The name of the section, or "" for the other jobs.

    If a job fits more than one, the words that come first in its title decide, and then the longer ones.
    """
    title = plain(title)
    if any(_rule(phrase).search(title) for phrase in config.never):
        return ""
    found = [
        (spot.start(), -spot.end(), section)
        for section, phrases in config.sections.items()
        for phrase in phrases
        if (spot := _rule(phrase).search(title))
    ]
    return min(found, key=lambda one: one[:2])[2] if found else ""


def titles_of(section: str, config: Config) -> list[str]:
    """The titles to look for. The ones that keep a job out of all sections have no section: ""."""
    if section and section not in config.sections:
        raise ConfigError(f"There is no section called {section}.")
    return config.sections[section] if section else config.never


def add_titles(titles: list[str], section: str, config: Config) -> None:
    """Add titles to a section. If one is in another section already, it moves."""
    here = titles_of(section, config)
    if not titles:
        raise ConfigError("Write a job title first.")
    for title in titles:
        if not plain(title) or len(title) > LONGEST:
            raise ConfigError(f"This is not a job title: {title[:LONGEST]}")
        for others in (*config.sections.values(), config.never):
            if others is not here:
                others[:] = [other for other in others if plain(other) != plain(title)]
        if plain(title) not in map(plain, here):
            here.append(title)


def remove_title(title: str, section: str, config: Config) -> None:
    here = titles_of(section, config)
    here[:] = [other for other in here if other != title]


def plain(text: str) -> str:
    """Only the words, in lower case and without the ending of a plural.

    That way "Back-End Engineers" is the same as "back end engineer".
    """
    return " ".join(map(_singular, re.findall(r"[\w+#]+", text.lower())))


def _singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    return word[:-1] if len(word) > 2 and word.endswith("s") and not word.endswith("ss") else word


@cache
def _rule(phrase: str) -> re.Pattern[str]:
    """Whole words only, so "sre" does not match inside another word.

    Between two words of a phrase there can be up to two others, so "IT analyst" finds "IT Business Analyst".
    There can also be nothing between them, or a gap inside a longer word: "cyber security" finds "Cybersecurity",
    and "fullstack" finds "Full Stack".
    """
    words = [(" ?" if len(word) > 4 else "").join(map(re.escape, word)) for word in plain(phrase).split()]
    return re.compile(r"(?<!\S)" + r"(?: (?:\S+ ){0,2})?".join(words) + r"(?!\S)")
