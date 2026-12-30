"""Decides which new jobs go at the top of the email."""

from __future__ import annotations

import re

from .config import Config
from .models import Job


def title_matches(job: Job, config: Config) -> bool:
    return has_phrase(job.title, config.titles) and not has_phrase(job.title, config.not_titles)


def place_matches(job: Job, config: Config) -> bool:
    """A job without a place counts too. It is better to show it than to lose it."""
    return not config.places or not job.place or has_phrase(job.place, config.places)


def has_phrase(text: str, phrases: list[str]) -> bool:
    """Whole words only, so "sre" does not match inside another word."""
    text = plain(text)
    return any(plain(phrase) in text for phrase in phrases)


def plain(text: str) -> str:
    """Lower case, with every hyphen, slash or comma turned into a space.

    That way "Back-End Engineer" matches "back end engineer".
    """
    return " " + " ".join(re.sub(r"[^\w+#]+", " ", text.lower()).split()) + " "
