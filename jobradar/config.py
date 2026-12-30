"""Reads config.yml and says clearly what is wrong with it."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


class ConfigError(Exception):
    pass


@dataclass
class Config:
    titles: list[str] = field(default_factory=list)
    not_titles: list[str] = field(default_factory=list)
    places: list[str] = field(default_factory=list)
    quiet_days: int = 7
    most_per_site: int = 100


def load(path: Path) -> Config:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        raise ConfigError(f"{path} is missing") from None
    except yaml.YAMLError as error:
        raise ConfigError(f"{path} is not valid YAML: {error}") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{path} should start with names such as titles: and places:")
    if "subscribers" in data:
        raise ConfigError(
            "Everybody can read config.yml, so email addresses don't belong in it. "
            "Take subscribers: out, and save the addresses as the secret SUBSCRIBERS (see SETUP.md)."
        )

    titles = data.get("titles") or {}
    places = data.get("places") or {}
    if not isinstance(titles, dict) or not isinstance(places, dict):
        raise ConfigError("config.yml: titles and places need include: lists under them")
    for name, example in (("quiet_days", 7), ("most_per_site", 100)):
        if not isinstance(data.get(name, example), int) or data.get(name, example) < 1:
            raise ConfigError(f"config.yml: {name} should be a whole number, such as {example}")

    return Config(
        titles=_words(titles, "include"),
        not_titles=_words(titles, "exclude"),
        places=_words(places, "include"),
        quiet_days=data.get("quiet_days", 7),
        most_per_site=data.get("most_per_site", 100),
    )


def _words(data: dict, name: str) -> list[str]:
    value = data.get(name) or []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise ConfigError(f"config.yml: {name} should be a list")
    return [str(item).strip() for item in value if str(item).strip()]
