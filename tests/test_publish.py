"""The web page: the data that it gets, and what Chrome shows."""

import asyncio
import functools
import json
import threading
from datetime import timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from jobradar import publish
from jobradar.chrome import NO_CHROME, Chrome
from jobradar.links import Link
from jobradar.models import SourceError
from jobradar.store import Store
from test_nights import CUSTOM, DAY, HOSPITAL, STARTUP, Nights

PAGE = Path(__file__).parent.parent / "page"
TONIGHT = Link("Agency", "https://agency.com/jobs", "page", "", "")


@pytest.fixture
def site(tmp_path):
    """The page after nine nights, and one company that was added today."""
    nights = Nights(tmp_path / "data", links=[STARTUP, HOSPITAL, CUSTOM])
    for _ in range(8):
        nights.run()
    nights.hospital.post(500, "DevOps Engineer", day="2026-12-28")
    nights.hospital.post(501, "Nurse <b>for</b> nights")
    nights.run()
    publish.build(PAGE, tmp_path / "site", [*nights.links, TONIGHT], nights.store, 7, "me/job-radar")
    return tmp_path / "site"


def test_companies(site):
    radar = json.loads((site / "radar.json").read_text())
    assert radar["repo"] == "me/job-radar"
    assert radar["nights"] == [(DAY + timedelta(days=back)).isoformat() for back in range(8, -1, -1)]
    assert [(item["name"], item["state"], item["note"]) for item in radar["companies"]] == [
        ("Agency", "waiting", "The next nightly run is the first check"),
        ("Custom", "problem", "Could not check: could not connect to the site"),
        ("Hospital", "fine", ""),
        ("Startup", "quiet", "No new job for 10 days"),
    ]
    assert [(item["open_jobs"], item["last_new"]) for item in radar["companies"]] == [
        (None, ""),
        (None, ""),
        (32, "2026-12-28"),
        (1, "2026-12-18"),
    ]


def test_night(site):
    night = json.loads((site / "nights" / "2026-12-28.json").read_text())
    assert (night["read"], night["links"], night["open_jobs"], night["cut"]) == (2, 3, 33, [])
    assert night["jobs"][0] == {
        "company": "Hospital",
        "title": "DevOps Engineer",
        "place": "Grand Rapids, MI (hybrid)",
        "match": True,
        "url": "https://acme.wd5.myworkdayjobs.com/Careers/job/Grand-Rapids-MI/DevOps-Engineer_R500",
    }


def test_building_again_leaves_nothing_old(site, tmp_path):
    (site / "nights" / "2020-01-01.json").write_text("{}")
    publish.build(PAGE, site, [], Store(tmp_path / "nothing"), 7)
    assert list((site / "nights").iterdir()) == []
    assert (site / "index.html").exists()


def test_what_people_see(site):
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=site))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    async def show(name):
        chrome = Chrome()
        try:
            async with chrome.open(f"http://127.0.0.1:{server.server_port}/#{name}") as tab:
                return (await tab.frames())[0][1]
        finally:
            await chrome.close()

    try:
        jobs, companies = asyncio.run(show("jobs")), asyncio.run(show("companies"))
    except SourceError as error:
        if str(error) == NO_CHROME:
            pytest.skip("there is no Chrome here")
        raise
    finally:
        server.shutdown()
    assert "reads 4 career pages" in jobs
    assert "DevOps Engineer</a>" in jobs and "Hospital <span>1 job</span>" in jobs
    assert "Could not check: could not connect to the site" in companies
    for form in ("add-links", "remove-companies"):
        assert f'href="https://github.com/me/job-radar/issues/new?template={form}.yml"' in companies
        assert Path(f".github/ISSUE_TEMPLATE/{form}.yml").exists()
