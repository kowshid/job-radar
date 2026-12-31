"""Reads and writes config.yml, and says clearly what is wrong with it."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import files

# The sections of the email in their order, and the job titles that belong to each one.
SECTIONS = {
    "Software": """software, software engineer, software developer, software consultant, application developer,
        application architect, solution architect, web developer, full stack, back end engineer, back end developer,
        front end engineer, front end developer, .NET developer, AI engineer, forward deployed engineer""",
    "DevOps (cloud)": """cloud, cloud engineer, DevOps, DevSecOps, site reliability, SRE, platform engineer,
        infrastructure engineer, systems engineer, build engineer, release engineer""",
    "IT": "IT support, IT analyst, deskside engineer, technologies technician, technical",
    "Data": "data",
    "Cyber security": "cyber security, offensive security",
}
RULES = ("only_us", "quiet_days", "most_per_site")

TEMPLATE = """# You can also change all of this on the website, under Job titles and Settings.

# The sections of the email, and the job titles that belong to each one. If a job fits more than one
# section, the words that come first in its title decide.
# Small differences don't matter: "solution architect" also finds "Solutions Architect", "cyber security"
# also finds "Cybersecurity", and "IT analyst" also finds "IT Business Analyst".
# All other new jobs are counted for each company, and listed in the attached file.
sections:{sections}

# A job with one of these in its title is in no section, for example: senior, intern, sales
never:{never}

# Leave out jobs in other countries. Jobs that don't say where they are always stay.
only_us: {only_us}

# After this many days without a new job, a company is listed as quiet.
quiet_days: {quiet_days}

# At most this many new jobs from one career page in one day. If there are more, the ones that are
# in a section come first, then the newest. The email says which pages had more.
most_per_site: {most_per_site}
"""


class ConfigError(Exception):
    """The message is written for people."""


@dataclass
class Config:
    sections: dict[str, list[str]] = field(
        default_factory=lambda: {name: split(titles) for name, titles in SECTIONS.items()}
    )
    never: list[str] = field(default_factory=list)
    only_us: bool = True
    quiet_days: int = 15
    most_per_site: int = 100


def split(titles: str) -> list[str]:
    """Job titles with commas or line breaks between them."""
    return [title for part in titles.replace("\n", ",").split(",") if (title := " ".join(part.split()))]


def load(path: Path) -> Config:
    """Without a file, everything is the way it is above."""
    if not path.exists():
        return Config()
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as error:
        raise ConfigError(f"{path} is not valid YAML: {error}") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{path} should start with names such as sections: and quiet_days:")
    config = Config()
    if "sections" in data:
        sections = data["sections"] or {}
        if not isinstance(sections, dict):
            raise ConfigError(f"{path}: sections needs the names of the sections under it, and a list under each name")
        config.sections = {str(name): _listed(name, titles) for name, titles in sections.items()}
    config.never = _listed("never", data.get("never"))
    set_rules(config, {name: data[name] for name in RULES if name in data})
    return config


def _listed(name: str, titles: object) -> list[str]:
    if titles is None:
        return []
    if not isinstance(titles, list):
        raise ConfigError(f"The titles under {name} should be a list, with one on each line and a hyphen in front.")
    return [" ".join(str(title).split()) for title in titles if str(title).strip()]


def set_rules(config: Config, data: dict) -> None:
    """Change the rules that are in the file, or that somebody sent from the website."""
    if not isinstance(data.get("only_us", True), bool):
        raise ConfigError("only_us should be true or false.")
    for name in ("quiet_days", "most_per_site"):
        value = data.get(name, getattr(config, name))
        if type(value) is not int or not 1 <= value <= 1000:
            raise ConfigError(f"{name} should be a whole number from 1 to 1000, such as {getattr(Config, name)}.")
    for name in RULES:
        setattr(config, name, data.get(name, getattr(config, name)))


@contextmanager
def changing(path: Path) -> Iterator[Config]:
    """Change the settings while nobody else does: `with changing(path) as config: config.quiet_days = 20`"""
    with files.alone(path.parent, "settings"):
        config = load(path)
        yield config
        save(path, config)


def save(path: Path, config: Config) -> None:
    def written(value: object) -> str:
        text = yaml.safe_dump(value, allow_unicode=True, sort_keys=False, width=1000).rstrip()
        return "".join(f"\n  {line}" for line in text.splitlines()) if value else f" {text}"

    text = TEMPLATE.format(
        sections=written(config.sections),
        never=written(config.never),
        only_us=str(config.only_us).lower(),
        quiet_days=config.quiet_days,
        most_per_site=config.most_per_site,
    )
    files.write(path, text)
