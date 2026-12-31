"""Tests with the real Chrome, on pages that draw their jobs with a script. Skipped where there is no Chrome."""

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs
from zipfile import ZipFile

import pytest

from jobradar import record
from jobradar.chrome import NO_CHROME, Tab
from jobradar.models import Newest, SourceError
from jobradar.sources import chrome, myjobs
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
    "/menu": """<p id="by">Sort by</p><div role="combobox" aria-labelledby="by" tabindex="0">Most Relevant</div>
<ul id="jobs"><li><a href="/job/1">Software Engineer 1</a></li></ul><script>
  document.querySelector("[role=combobox]").onclick = () => setTimeout(() => {
    document.body.insertAdjacentHTML("beforeend", `<ul role="listbox"><li role="option">Most Relevant</li><li role="option">Most Recent</li></ul>`);
    document.querySelector("[role=option]:last-child").onclick = () => {
      document.querySelector("[role=listbox]").remove();
      document.querySelector("#jobs").innerHTML = `<li><a href="/job/2">Data Analyst</a></li>`;
    };
  }, 200);
</script><div style="position: fixed; inset: 0; background: white">Do you accept cookies?</div>""",
    "/button": """<main></main><ul id="jobs"><li><a href="/job/1">Software Engineer 1</a></li></ul><script>
  const part = document.querySelector("main").attachShadow({ mode: "open" });
  part.innerHTML = `<button>Sort by title</button> <button aria-haspopup="menu">Sort: Relevance</button>`;
  part.querySelector("button").onclick = () => document.querySelector("#jobs").remove();
  part.querySelector("[aria-haspopup]").onclick = () => {
    part.innerHTML += `<div role="menu"><div role="menuitemradio">Relevance</div><div role="menuitemradio">Newest first</div></div>`;
    part.querySelector("[role=menuitemradio]:last-child").onclick = () =>
      (document.querySelector("#jobs").innerHTML = `<li><a href="/job/2">Data Analyst</a></li>`);
  };
</script>""",
    "/numbers": """<select id="radius"><option>10</option><option>50</option></select>
<select id="size"><option>10</option><option selected>20</option><option>50</option></select>
<table><tr><td>1</td><td>2</td></tr></table><ul id="jobs"></ul><ul id="pages"><li><span>1</span></li><li><span>2</span></li><li><span>3</span></li></ul>
<script>
  let size = 20;
  const show = page => (document.querySelector("#jobs").innerHTML = [...Array(120).keys()].slice(size * (page - 1), size * page)
    .map(n => `<li><h3>Software Engineer ${n % 40}</h3></li>`).join(""));
  document.querySelector("#size").onchange = event => { size = Number(event.target.value); show(1); };
  document.querySelectorAll("#pages span").forEach(item => (item.onclick = () => setTimeout(() => show(Number(item.innerText)), 100)));
  show(1);
</script>""",
    "/slow": """<h1>8 jobs</h1><ul id="jobs"><li>Software Engineer 0</li></ul><button aria-label="Load more jobs">More</button><script>
  let shown = 1;
  document.querySelector("button").onclick = async event => {
    event.target.disabled = true;
    await (await fetch("/wait.json?" + shown)).json();
    document.querySelector("#jobs").insertAdjacentHTML("beforeend", `<li>Software Engineer ${shown++}</li>`);
    event.target.disabled = shown == 3;
  };
</script>""",
    "/words": """<ul id="jobs"><li>Software Engineer 0</li></ul><p><span id="more" style="cursor: pointer">Load more</span></p>
<p><span>Load more</span> is what people press</p><script>
  let shown = 1;
  document.querySelector("#more").onclick = () => {
    document.querySelector("#jobs").insertAdjacentHTML("beforeend", `<li>Software Engineer ${shown++}</li>`);
    if (shown == 4) document.querySelector("#more").remove();
  };
</script>""",
    "/empty": "<p>Nothing here</p>",
    "/wait": """<title>One moment, please...</title><p>Please wait while your request is being verified...</p>
<script>setTimeout(() => location.replace("/frame"), 3000)</script>""",
    "/stuck": "<h2>Software Engineer</h2><script>setTimeout(() => { while (true); }, 1000)</script>",
    "/closed": "<title>Just a moment...</title><p>Verify you are human</p>",
    "/checked": '<h1>Career opportunities</h1><iframe src="/check"></iframe>',
    "/check": """<div role="dialog"><h2>Quick security check</h2><p>Please confirm you're human to continue.</p></div>
<p>Create Job Alert <a href="#/">Search Jobs</a></p>""",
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
            if self.path.startswith("/wait.json"):  # a slow answer
                time.sleep(2)
                page = "[]"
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


@pytest.mark.parametrize("page", ["menu", "button"])
def test_asks_for_the_newest_jobs_in_a_menu_that_the_site_draws(site, page):
    assert [job.title for job in read(f"{site}/{page}")] == ["Data Analyst"]


def test_turns_to_the_next_number(site):
    assert len(read(f"{site}/numbers")) == 120


def test_waits_for_a_button_that_takes_its_time(site):
    assert len(read(f"{site}/slow")) == 3


def test_presses_words_that_work_like_a_button(site):
    assert len(read(f"{site}/words")) == 4


def test_a_page_without_jobs(site):
    assert read(f"{site}/empty") == []


def test_waits_until_a_site_lets_browsers_in(site):
    assert [job.title for job in read(f"{site}/wait")] == ["Data Analyst"]


def test_a_check_that_does_not_end(site, monkeypatch):
    monkeypatch.setattr("jobradar.chrome.WAITING_ROOM", 2)
    with pytest.raises(SourceError, match="says no to programs"):
        read(f"{site}/closed")


def test_a_list_of_jobs_behind_a_check(site):
    with pytest.raises(SourceError, match="says no to programs"):
        read(f"{site}/checked")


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


def test_the_page_itself_asks_for_the_list(monkeypatch):
    """ADP's site can give a program an empty list, and its own page the full one. The list is on another server."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            other_server = f"http://localhost:{self.server.server_port}"
            if "/career-site/" in self.path:
                data = {"myJobsToken": "key", "properties": {"myadpUrl": other_server}}
            elif "/apply-custom-filters" in self.path:
                own_page = self.headers["Sec-Fetch-Mode"] == "cors" and self.headers["myjobstoken"] == "key"
                start = int(parse_qs(self.path).get("$skip", ["0"])[0])
                numbers = range(start, min(start + 10, 33)) if own_page else []
                jobs = [{"reqId": n, "jobTitle": f"Mechanic {n}"} for n in numbers]
                data = {"count": 33 if own_page else 0, "jobRequisitions": jobs}
            else:
                data = f"""<div>Jobs</div><script>fetch("{other_server}{myjobs.QUESTION}",
                    {{ headers: {{ myjobstoken: "key", rolecode: "manager" }} }})</script>"""
            self.answer(data)

        def do_OPTIONS(self):  # Chrome asks first whether it may
            self.answer({})

        def answer(self, data):
            self.send_response(200)
            self.send_header("Content-Type", "text/html" if isinstance(data, str) else "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "myjobstoken, rolecode")
            self.end_headers()
            self.wfile.write((data if isinstance(data, str) else json.dumps(data)).encode())

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(myjobs, "SITE", f"http://127.0.0.1:{server.server_port}")

    async def run():
        async with Web(pause=0) as web:
            return await myjobs.read("acme", web)

    try:
        assert [job.title for job in asyncio.run(run())] == [f"Mechanic {n}" for n in range(33)]
    except SourceError as error:
        if str(error) == NO_CHROME:
            pytest.skip("there is no Chrome here")
        raise
    finally:
        server.shutdown()


def test_chrome_is_only_there_while_a_page_needs_it(site):
    async def run():
        async with Web() as web:

            async def read_it():
                jobs = await chrome.read(f"{site}/careers", web)
                return len(jobs), web.chrome._browser is not None

            return await asyncio.gather(*(read_it() for _ in range(3))), web.chrome._browser

    try:
        readings, browser = asyncio.run(run())
    except SourceError as error:
        if str(error) == NO_CHROME:
            pytest.skip("there is no Chrome here")
        raise
    assert sorted(readings) == [(16, False), (16, True), (16, True)]  # it was closed after the last one
    assert browser is None


@pytest.fixture
def heavy(monkeypatch):
    """Stops the page with "Load more" at some of the presses, as a server does when Chrome takes too much memory.
    Returns the numbers of these presses, and how many pages were open at each one."""
    stop_at, open_pages, press = set(), [], Tab.press_more

    async def pressed(tab, skip=0):
        if tab._page.url.endswith("/careers"):
            open_pages.append(len(tab._page.context.browser.contexts))
            if len(open_pages) in stop_at:
                await tab._page.close()  # this looks the same from here
        return await press(tab, skip)

    monkeypatch.setattr(Tab, "press_more", pressed)
    return stop_at, open_pages


def test_a_heavy_page_gets_a_second_try_alone(site, heavy):
    stop_at, open_pages = heavy
    stop_at.add(1)

    async def run():
        async with Web() as web:
            return await asyncio.gather(*(chrome.read(site + page, web) for page in ["/careers", *["/numbers"] * 4]))

    try:
        first, *others = asyncio.run(run())
    except SourceError as error:
        if str(error) == NO_CHROME:
            pytest.skip("there is no Chrome here")
        raise
    assert (len(first), isinstance(first, Newest)) == (16, False)
    assert [len(jobs) for jobs in others] == [120] * 4
    assert open_pages[0] == 2 and set(open_pages[1:]) == {1}


def test_a_page_that_is_too_heavy_again(site, heavy, monkeypatch):
    """What was read until then counts, but only as a part of the list."""
    stop_at, _ = heavy
    stop_at.update({1, 3})
    jobs = read(f"{site}/careers")
    assert (len(jobs), isinstance(jobs, Newest)) == (11, True)

    async def stopped(tab):
        await tab._page.close()
        await tab._page.content()

    monkeypatch.setattr(Tab, "sort_by_date", stopped)
    with pytest.raises(SourceError, match="too much memory"):
        read(f"{site}/careers")
