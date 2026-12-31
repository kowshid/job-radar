"""Decides which new jobs go to the top of the email."""

from __future__ import annotations

import re

from .config import Config
from .models import Job


def title_matches(job: Job, config: Config) -> bool:
    return has_phrase(job.title, config.titles) and not has_phrase(job.title, config.not_titles)


def has_phrase(text: str, phrases: list[str]) -> bool:
    """Whole words only, so "sre" does not match inside another word."""
    text = plain(text)
    return any(plain(phrase) in text for phrase in phrases)


def plain(text: str) -> str:
    """Lower case, with every hyphen, slash or comma turned into a space.

    That way "Back-End Engineer" matches "back end engineer".
    """
    return " " + " ".join(re.sub(r"[^\w+#]+", " ", text.lower()).split()) + " "
