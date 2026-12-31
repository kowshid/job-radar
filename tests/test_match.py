import pytest

from jobradar.config import Config, ConfigError, load, save
from jobradar.match import title_matches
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


def test_without_a_file_everything_has_a_good_start(tmp_path):
    config = load(tmp_path / "config.yml")
    assert "site reliability" in config.titles
    assert (config.only_us, config.quiet_days, config.most_per_site) == (True, 15, 100)


def test_settings_survive_a_round_trip(tmp_path):
    path = tmp_path / "config.yml"
    config = Config(["sre", "c++: developer", "#1 engineer"], ["intern"], False, 9, 50)
    save(path, config)
    assert load(path) == config
    save(path, Config([], []))
    assert load(path) == Config([], [])
    assert "Capitals, hyphens and slashes don't matter" in path.read_text()  # what the settings mean stays in the file


@pytest.mark.parametrize(
    "text, message",
    [
        ("quiet_days: soon", "quiet_days should be a whole number"),
        ("most_per_site: 0", "most_per_site should be a whole number"),
        ("only_us: maybe", "true or false"),
        ("titles: [devops]", "include"),
        ("a: [", "not valid YAML"),
        ("just words", "should start with names"),
    ],
)
def test_mistakes_are_explained(tmp_path, text, message):
    path = tmp_path / "config.yml"
    path.write_text(text)
    with pytest.raises(ConfigError, match=message):
        load(path)
