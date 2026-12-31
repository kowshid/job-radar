"""The files for the server. Most of it can only be tried on a server, but these mistakes show up here."""

import re
from pathlib import Path

import pytest

from jobradar import cli, clock, sources

ROOT = Path(__file__).parent.parent
DEPLOY = ROOT / "deploy"
INSTALL, UNINSTALL = ((DEPLOY / f"{name}.sh").read_text() for name in ("install", "uninstall"))
KINDS = {".service", ".socket", ".timer", ".slice"}
UNITS = sorted(path for path in DEPLOY.iterdir() if path.suffix in KINDS)


def test_everything_that_is_left_open_gets_filled_in():
    filled = set(re.findall(r"s\|(@[A-Z]+@)\|", INSTALL))
    for path in [*UNITS, DEPLOY / "limits.conf", DEPLOY / "nginx.conf"]:
        assert set(re.findall(r"@[A-Z]+@", path.read_text())) <= filled, path.name


def test_every_unit_is_installed():
    assert {path.name for path in UNITS} <= set(re.findall(r"job-?radar[\w-]*\.\w+", INSTALL))


def test_the_units_use_commands_that_exist(capsys):
    commands = [name for path in UNITS for name in re.findall(r"-m jobradar (\w+)", path.read_text())]
    assert sorted(commands) == ["collect", "send"]
    for name in commands:
        with pytest.raises(SystemExit) as end:
            cli.main([name, "--help"])
        assert end.value.code == 0


def test_everything_shares_the_same_limits():
    (group,) = DEPLOY.glob("*.slice")
    assert f"Slice={group.name}" in (DEPLOY / "limits.conf").read_text()
    assert f"--slice={group.name}" in (ROOT / "radar").read_text()
    assert group.name in UNINSTALL


@pytest.mark.parametrize("guide", ["README.md", "SETUP.md"])
def test_the_guides_name_the_right_times_and_limits(guide):
    text = (ROOT / guide).read_text()
    assert set(re.findall(r"\d\d:\d\d(?= UTC)", text)) == {f"{at:%H:%M}" for at in (clock.READ_AT, clock.SEND_AT)}
    (megabytes,) = re.findall(r"^MemoryMax=(\d+)M$", (DEPLOY / "jobradar.slice").read_text(), re.M)
    assert re.findall(r"at most ([\d.]+) GB", text, re.I) == [f"{int(megabytes) / 1024:g}"]


def test_one_port_everywhere(monkeypatch):
    (port,) = re.findall(r"^port=(\d+)$", INSTALL, re.M)
    guides = (ROOT / "README.md").read_text() + (ROOT / "SETUP.md").read_text()
    assert set(re.findall(r"localhost:(\d+)|-L (\d+):", guides)) == {(port, ""), ("", port)}
    used = []
    monkeypatch.setattr(cli, "serve", lambda options: used.append(options.port))
    cli.main(["serve"])
    assert used == [int(port)]


def test_every_reader_is_on_the_list():
    folder = Path(sources.__file__).parent
    assert set(sources.SOURCES) == {path.stem for path in folder.glob("*.py")} - {"__init__"}
    for name, reader in sources.SOURCES.items():
        assert reader.NAME and reader.read, name
    assert sources.SOURCES.get("unknown") is None and "unknown" not in sources.SOURCES
