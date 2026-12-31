"""The files for the server. Most of it can only be tried on a server, but these mistakes show up here."""

import re
from pathlib import Path

import pytest

from jobradar import cli

DEPLOY = Path(__file__).parent.parent / "deploy"
INSTALL = (DEPLOY / "install.sh").read_text()
UNITS = sorted(DEPLOY.glob("job-radar*"))


def test_everything_that_is_left_open_gets_filled_in():
    filled = set(re.findall(r"s\|(@[A-Z]+@)\|", INSTALL))
    for path in [*UNITS, DEPLOY / "limits.conf", DEPLOY / "nginx.conf"]:
        assert set(re.findall(r"@[A-Z]+@", path.read_text())) <= filled, path.name


def test_every_unit_is_installed():
    assert {path.name for path in UNITS} <= set(re.findall(r"job-radar[\w-]*\.(?:service|timer)", INSTALL))


def test_the_units_use_commands_that_exist(capsys):
    commands = [name for path in UNITS for name in re.findall(r"-m jobradar (\w+)", path.read_text())]
    assert sorted(commands) == ["collect", "send"]
    for name in commands:
        with pytest.raises(SystemExit) as end:
            cli.main([name, "--help"])
        assert end.value.code == 0
