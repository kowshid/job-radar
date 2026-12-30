"""Decides which new jobs go at the top of the email."""

from __future__ import annotations

import re

from .config import Config
from .models import Job
from .titles import MODE, STATES

_IN_THE_US = re.compile(
    rf"\b(?:USA?|U\.S\.|United States|{'|'.join(name.replace('_', ' ') for name in STATES.values())})\b|, ?(?:{'|'.join(STATES)})\b"
)


def title_matches(job: Job, config: Config) -> bool:
    return has_phrase(job.title, config.titles) and not has_phrase(job.title, config.not_titles)


def place_matches(job: Job, config: Config) -> bool:
    """A job without a place counts too. It is better to show it than to lose it."""
    if not config.places or not job.place or has_phrase(job.place, config.places):
        return True
    if not any(place.lower() in ("us", "usa", "united states") for place in config.places):
        return False
    return bool(_IN_THE_US.search(job.place) or MODE.fullmatch(job.place))


def has_phrase(text: str, phrases: list[str]) -> bool:
    """Whole words only, so "sre" does not match inside another word."""
    text = plain(text)
    return any(plain(phrase) in text for phrase in phrases)


def plain(text: str) -> str:
    """Lower case, with every hyphen, slash or comma turned into a space.

    That way "Back-End Engineer" matches "back end engineer".
    """
    return " " + " ".join(re.sub(r"[^\w+#]+", " ", text.lower()).split()) + " "
