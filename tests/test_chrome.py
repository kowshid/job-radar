"""Tests with the real Chrome, on pages that draw their jobs with a script. Skipped where there is no Chrome."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zipfile import ZipFile

import pytest

from jobradar import record
from jobradar.chrome import NO_CHROME
from jobradar.models import SourceError
from jobradar.sources import chrome
from jobradar.web import Web

PAGES = {
    "/careers": """<!doctype html><title>Careers | Acme</title><div id="cookies"><button>Next</button></div><ul id="jobs"></ul>
<button id="more">Load more jobs</button><iframe src="/frame"></iframe><script>
  let shown = 0;
  const add = () => {
    for (let n = 0; n < 5; n++, shown++)
      document.querySelector("#jobs").insertAdjacentHTML("beforeend", `<li><a href="/job/${shown}">Software Engineer ${shown}</a></li>`);
    if (shown >= 15) document.querySelector("#more").remove();
  };
  setTimeout(add, 300);
  document.querySelector("#more").onclick = () => setTimeout(add, 200);
</script>""",
    "/frame": '<ul><li><a href="/job/901">Data Analyst</a></li></ul>',
    "/sorted": """<label>Sort by <select id="sort"><option>Most relevant</option><option value="new">Most recent</option></select></label>
<ul id="jobs"><li><a href="/job/1">Software Engineer 1</a></li></ul><script>
  document.querySelector("#sort").onchange = event =>
    setTimeout(() => (document.querySelector("#jobs").innerHTML = `<li><a href="/job/2">Data Analyst, ${event.target.value} team</a></li>`), 200);
</script>""",
    "/empty": "<p>Nothing here</p>",
    "/wait": """<title>One moment, please...</title><p>Please wait while your request is being verified...</p>
<script>setTimeout(() => location.replace("/frame"), 3000)</script>""",
    "/stuck": "<h2>Software Engineer</h2><script>setTimeout(() => { while (true); }, 1000)</script>",
    "/closed": "<title>Just a moment...</title><p>Verify you are human</p>",
    "/loads": """<ul></ul><button>Load more</button><script>
  document.cookie = "visitor=7";
  const load = async (page, options) => {
    const answer = await fetch("/list.json?page=" + page, { headers: { key: "abc" }, ...options });
    document.querySelector("ul").innerHTML += (await answer.json()).map(job => `<li>${job}</li>`).join("");
  };
  load(1);
  document.querySelector("button").onclick = () => load(2, { method: "POST", body: "more" });
</script>""",
    "/list.json?page=1": '["Data Analyst"]',
    "/list.json?page=2": '["Data Engineer"]',
}


@pytest.fixture
def site():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            page = PAGES.get(self.path)
            self.send_response(200 if page else 403)
            self.send_header("Content-Type", "application/json" if ".json" in self.path else "text/html")
            self.end_headers()
            self.wfile.write((page or "No").encode())

        do_POST = do_GET

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def read(address):
    async def run():
        async with Web() as web:
            return await chrome.read(address, web)

    try:
        return asyncio.run(run())
    except SourceError as error:
        if str(error) == NO_CHROME:
            pytest.skip("there is no Chrome here")
        raise


def test_reads_what_a_script_draws(site):
    jobs = read(f"{site}/careers")
    assert len(jobs) == 16
    assert jobs[-1].url.startswith(site)
    assert {"Software Engineer 0", "Software Engineer 14", "Data Analyst"} <= {job.title for job in jobs}


def test_asks_for_the_newest_jobs(site):
    assert [job.title for job in read(f"{site}/sorted")] == ["Data Analyst, new team"]


def test_a_page_without_jobs(site):
    assert read(f"{site}/empty") == []


def test_waits_until_a_site_lets_browsers_in(site):
    assert [job.title for job in read(f"{site}/wait")] == ["Data Analyst"]


def test_a_check_that_does_not_end(site, monkeypatch):
    monkeypatch.setattr("jobradar.chrome.WAITING_ROOM", 2)
    with pytest.raises(SourceError, match="says no to programs"):
        read(f"{site}/closed")


def test_a_page_that_never_ends(site, monkeypatch):
    monkeypatch.setattr("jobradar.chrome.LONGEST", 4)
    with pytest.raises(SourceError, match="took too long in Chrome"):
        read(f"{site}/stuck")


def test_a_site_that_says_no(site):
    with pytest.raises(SourceError, match="refused the request"):
        read(f"{site}/private")


def test_saves_what_the_program_sees(site, tmp_path):
    async def run():
        async with Web(pause=0) as web:
            await record.save([f"{site}/loads", f"{site}/private"], web, tmp_path / "check.zip")

    asyncio.run(run())
    page, closed = (f"{number}-{site.removeprefix('http://')}/" for number in ("01", "02"))
    with ZipFile(tmp_path / "check.zip") as file:
        files = {name: file.read(name).decode() for name in file.namelist()}
    if NO_CHROME in files[page + "notes.txt"]:
        pytest.skip("there is no Chrome here")
    assert files[page + "page.html"].startswith("<ul></ul>")
    assert "<li>Data Analyst</li>" in files[page + "chrome-1.html"]
    assert "<li>Data Engineer</li>" in files[page + "more-1.html"]
    first, second = json.loads(files[page + "data.json"])
    assert (first["question"], first["answer"]) == (f"GET {site}/list.json?page=1", '["Data Analyst"]')
    assert (second["question"], second["body"]) == (f"POST {site}/list.json?page=2", "more")
    assert second["headers"]["key"] == "abc" and "cookie" not in second["headers"]
    assert files[closed + "notes.txt"].count("refused the request") == 2
