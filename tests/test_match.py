import pytest

from jobradar.config import Config, ConfigError, load
from jobradar.match import place_matches, title_matches
from jobradar.models import Job

CONFIG = Config(titles=["software engineer", "back end engineer", "devops", "sre"], not_titles=["intern"])


@pytest.mark.parametrize(
    "title, expected",
    [
        ("Senior Software Engineer II", True),
        ("Back-End Engineer (Python)", True),
        ("DevOps/Cloud Lead", True),
        ("SRE, Platform", True),
        ("Software Engineer Intern", False),
        ("Software Engineering Manager", False),
        ("Nurse Tech Helen DeVos", False),  # Corewell's own search finds this one for "devops"
        ("Misrelated Work", False),
    ],
)
def test_titles(title, expected):
    assert title_matches(Job("1", title, ""), CONFIG) is expected


@pytest.mark.parametrize(
    "place, expected",
    [("Grand Rapids, MI", True), ("United States - Remote", True), ("Miami, FL", False), ("", True)],
)
def test_places(place, expected):
    assert place_matches(Job("1", "", "", place), Config(places=["mi", "remote"])) is expected


def test_the_delivered_config_is_valid():
    from pathlib import Path

    config = load(Path(__file__).parent.parent / "config.yml")
    assert "devops" in config.titles
    assert config.quiet_days == 7


def write(tmp_path, text):
    path = tmp_path / "config.yml"
    path.write_text(text)
    return path


@pytest.mark.parametrize(
    "text, message",
    [
        ("subscribers: [me@example.com]", "secret SUBSCRIBERS"),  # everybody can read config.yml
        ("quiet_days: soon", "whole number"),
        ("titles: [devops]", "include"),
        ("a: [", "not valid YAML"),
    ],
)
def test_mistakes_are_explained(tmp_path, text, message):
    with pytest.raises(ConfigError, match=message):
        load(write(tmp_path, text))
