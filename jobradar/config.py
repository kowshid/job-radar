"""Reads and writes config.yml, and says clearly what is wrong with it."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import files

TITLES = """software engineer, software developer, software development engineer, backend engineer, back end engineer,
backend developer, back end developer, frontend engineer, front end engineer, frontend developer, front end developer,
full stack, fullstack, web developer, application developer, devops, dev ops, devsecops, site reliability, sre,
platform engineer, cloud engineer, infrastructure engineer, systems engineer, build engineer, release engineer"""

TEMPLATE = """# You can also change all of this on the website, under Settings.

# A new job goes to the top of the email when its title has one of these phrases.
# Capitals, hyphens and slashes don't matter: "Back-End Engineer" matches "back end engineer".
# All other new jobs are counted for each company, and listed in the attached file.
titles:
  include:{titles}
  # A title with one of these never goes to the top, for example: senior, staff, principal, intern
  exclude:{not_titles}

# Leave out jobs in other countries. Jobs that don't say where they are always stay.
only_us: {only_us}

# After this many days without a new job, a company is listed as quiet.
quiet_days: {quiet_days}

# At most this many new jobs from one career page in one day. If there are more, the ones that
# match your titles come first, then the newest. The email says which pages had more.
most_per_site: {most_per_site}
"""


class ConfigError(Exception):
    pass


@dataclass
class Config:
    titles: list[str] = field(default_factory=lambda: [" ".join(title.split()) for title in TITLES.split(",")])
    not_titles: list[str] = field(default_factory=list)
    only_us: bool = True
    quiet_days: int = 15
    most_per_site: int = 100


def load(path: Path) -> Config:
    """Without a file, everything is the way it is above."""
    if not path.exists():
        return Config()
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as error:
        raise ConfigError(f"{path} is not valid YAML: {error}") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{path} should start with names such as titles: and quiet_days:")
    titles = data.get("titles") or {}
    if not isinstance(titles, dict):
        raise ConfigError(f"{path}: titles needs the lists include: and exclude: under it")
    return checked(
        {
            "titles": titles.get("include"),
            "not_titles": titles.get("exclude"),
            **{name: data[name] for name in ("only_us", "quiet_days", "most_per_site") if name in data},
        }
    )


def checked(data: dict) -> Config:
    """Settings from a file or from the website. What is missing stays the way it is above."""
    config = Config()
    for name in ("titles", "not_titles"):
        value = data.get(name) or []
        if not isinstance(value, (list, str)):
            raise ConfigError("The titles should be a list.")
        phrases = [value] if isinstance(value, str) else value
        setattr(config, name, [" ".join(str(phrase).split()) for phrase in phrases if str(phrase).strip()])
    if not isinstance(data.get("only_us", True), bool):
        raise ConfigError("only_us should be true or false.")
    config.only_us = data.get("only_us", True)
    for name in ("quiet_days", "most_per_site"):
        value = data.get(name, getattr(config, name))
        if type(value) is not int or not 1 <= value <= 1000:
            raise ConfigError(f"{name} should be a whole number from 1 to 1000, such as {getattr(config, name)}.")
        setattr(config, name, value)
    return config


def save(path: Path, config: Config) -> None:
    def listed(phrases: list[str]) -> str:
        if not phrases:
            return " []"
        rows = yaml.safe_dump(phrases, allow_unicode=True, width=1000).splitlines()
        return "".join(f"\n    {row}" for row in rows)

    text = TEMPLATE.format(
        titles=listed(config.titles),
        not_titles=listed(config.not_titles),
        only_us=str(config.only_us).lower(),
        quiet_days=config.quiet_days,
        most_per_site=config.most_per_site,
    )
    files.write(path, text)
