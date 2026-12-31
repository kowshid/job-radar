import pytest

from jobradar import config
from jobradar.config import Config, ConfigError, load, save
from jobradar.match import add_titles, remove_title, section_of

CONFIG = Config()


@pytest.mark.parametrize(
    "title, section",
    [
        ("Senior Software Engineer II", "Software"),
        ("Back-End Engineer (Python)", "Software"),
        ("Fullstack Developer", "Software"),
        ("SOLUTIONS ARCHITECT", "Software"),
        ("Senior .NET Core / Azure Developer", "Software"),
        ("AI/ML Engineer", "Software"),
        ("DevOps/Cloud Lead", "DevOps (cloud)"),
        ("Dev Ops Engineers", "DevOps (cloud)"),
        ("SRE, Platform", "DevOps (cloud)"),
        ("IT Business Analyst III", "IT"),
        ("Deskside Support Engineer", "IT"),
        ("Information Technology Technician", "IT"),
        ("Data Center Technician", "Data"),
        ("Cybersecurity Analyst", "Cyber security"),
        ("Offensive Security Consultant", "Cyber security"),
        # The words that come first decide.
        ("Data Engineer, Cloud", "Data"),
        ("Cloud Data Engineer", "DevOps (cloud)"),
        # These have no section.
        ("Nurse Tech Helen DeVos", ""),  # Corewell's own search finds this one for "devops"
        ("Misrelated Work", ""),
        ("Benefit Analyst", ""),
        ("R&D at a Plant", ""),
        ("Database Administrator", ""),
        ("Security Officer", ""),
    ],
)
def test_sections(title, section):
    assert section_of(title, CONFIG) == section


def test_titles_that_keep_a_job_out():
    config = Config(never=["intern", "technical sales"])
    assert section_of("Software Engineer Intern", config) == ""
    assert section_of("Software Engineer, Internal Tools", config) == "Software"
    assert section_of("Technical Inside Sales, Cloud", config) == ""


def test_the_longer_title_decides_when_two_start_with_the_same_word():
    config = Config({"Data": ["data"], "IT": ["data center"]})
    assert section_of("Data Center Technician", config) == "IT"
    assert section_of("Data Entry Clerk", config) == "Data"


def test_adding_and_removing_titles():
    config = Config({"IT": ["IT support"], "Data": ["data", "SQL"]})
    add_titles(["Database Admins", "sql", "it  support"], "IT", config)
    assert config.sections == {"IT": ["IT support", "Database Admins", "sql"], "Data": ["data"]}
    add_titles(["Data"], "", config)
    assert (config.sections["Data"], config.never) == ([], ["Data"])
    remove_title("Database Admins", "IT", config)
    remove_title("Data", "", config)
    assert (config.sections["IT"], config.never) == (["IT support", "sql"], [])
    with pytest.raises(ConfigError, match="not a job title: !!!"):
        add_titles(["!!!"], "IT", config)
    with pytest.raises(ConfigError, match="Write a job title first"):
        add_titles([], "IT", config)
    with pytest.raises(ConfigError, match="no section called Sales"):
        add_titles(["sales"], "Sales", config)


def test_without_a_file_everything_has_a_good_start(tmp_path):
    config = load(tmp_path / "config.yml")
    assert list(config.sections) == ["Software", "DevOps (cloud)", "IT", "Data", "Cyber security"]
    assert "site reliability" in config.sections["DevOps (cloud)"]
    assert (config.never, config.only_us, config.quiet_days, config.most_per_site) == ([], True, 15, 100)


def test_settings_survive_a_round_trip(tmp_path):
    path = tmp_path / "config.yml"
    config = Config({"IT: all": ["sre", "c++: developer", "#1 engineer"], "Empty": []}, ["intern"], False, 9, 50)
    save(path, config)
    assert load(path) == config
    save(path, Config({}, []))
    assert load(path) == Config({}, [])
    assert "Small differences don't matter" in path.read_text()  # what the settings mean stays in the file


def test_a_change_that_goes_wrong_changes_nothing(tmp_path):
    path = tmp_path / "config.yml"
    with config.changing(path) as settings:
        settings.quiet_days = 20
    with pytest.raises(ConfigError), config.changing(path) as settings:
        settings.quiet_days = 30
        add_titles(["?"], "IT", settings)
    assert load(path).quiet_days == 20


@pytest.mark.parametrize(
    "text, message",
    [
        ("quiet_days: soon", "quiet_days should be a whole number"),
        ("most_per_site: 0", "most_per_site should be a whole number"),
        ("only_us: maybe", "true or false"),
        ("sections: [devops]", "names of the sections"),
        ("sections: {IT: devops}", "titles under IT should be a list"),
        ("never: intern", "titles under never should be a list"),
        ("a: [", "not valid YAML"),
        ("just words", "should start with names"),
    ],
)
def test_mistakes_are_explained(tmp_path, text, message):
    path = tmp_path / "config.yml"
    path.write_text(text)
    with pytest.raises(ConfigError, match=message):
        load(path)
