"""A pretend internet, so the tests need no network.

The fake sites copy the real ones, with their odd habits: Workday gives the total only on
the first page, never shows more than 2,000 jobs, and answers a too-large page with nothing.
"""

import asyncio
import json
from collections import Counter
from functools import partial
from types import SimpleNamespace

import httpx

from jobradar.models import SourceError, bad_answer
from jobradar.web import Web


class Workday:
    def __init__(self, name="Acme", dates=True):
        self.name, self.dates = name, dates
        self.jobs = []  # newest last
        self.broken = False

    def post(
        self,
        number,
        title="Nurse",
        place="Grand Rapids, MI",
        kind="Regular",
        words="Posted 30+ Days Ago",
        day="2026-11-01",
        listed="",
    ):
        """`listed` is what the list says instead of the place, such as "2 Locations"."""
        job = {"id": f"R{number}", "title": title, "place": place, "kind": kind, "words": words, "day": day}
        self.jobs.append(job | {"listed": listed or place})

    def __call__(self, request):
        if self.broken:
            return httpx.Response(503)
        if request.method == "GET":
            return self._page(request)
        body = json.loads(request.content)
        found = [job for job in self.jobs if self._fits(job, body)]
        shown = found[:2000][body["offset"] : body["offset"] + body["limit"]] if body["limit"] <= 20 else []
        kinds = Counter(job["kind"] for job in found)
        return httpx.Response(
            200,
            json={
                "total": min(len(found), 2000) if body["offset"] == 0 else 0,
                "jobPostings": [
                    {
                        "title": job["title"],
                        "externalPath": f"/job/{job['place'].replace(', ', '-').replace(' ', '-')}/{job['title'].replace(' ', '-')}_{job['id']}",
                        "locationsText": job["listed"],
                        "bulletFields": [job["id"]],
                        **({"postedOn": job["words"]} if self.dates else {}),
                    }
                    for job in shown
                ],
                "facets": [
                    {
                        "facetParameter": "locationMainGroup",
                        "values": [
                            {
                                "facetParameter": "locations",
                                "descriptor": "Locations",
                                "values": [{"id": "p1", "count": 3}, {"id": "p2", "count": 4}],
                            }
                        ],
                    },
                    {
                        "facetParameter": "workerSubType",
                        "descriptor": "Job Type",
                        "values": [{"descriptor": kind, "id": kind, "count": count} for kind, count in kinds.items()],
                    },
                ],
            },
        )

    def _fits(self, job, body):
        kinds = body["appliedFacets"].get("workerSubType")
        return (not kinds or job["kind"] in kinds) and body["searchText"].lower() in job["title"].lower()

    def _page(self, request):
        for job in self.jobs:
            if request.url.path.endswith("_" + job["id"]):
                info = {
                    "title": job["title"],
                    "location": job["place"],
                    "startDate": job["day"],
                    "remoteType": "Hybrid",
                }
                return httpx.Response(200, json={"jobPostingInfo": info})
        if "/job/" in request.url.path:
            return httpx.Response(404, json={"errorCode": "S21", "httpStatus": 404})
        return httpx.Response(200, html=f"<html><head><title>Careers at {self.name}</title></head></html>")


class Greenhouse:
    def __init__(self):
        self.boards = {}  # board: (company, jobs)

    def post(self, board, number, title, place="Remote", published="2026-11-01T10:00:00-05:00"):
        self.boards.setdefault(board, (board.title(), []))[1].append(
            {
                "id": number,
                "title": title,
                "location": {"name": place},
                "absolute_url": f"https://www.{board}.com/jobs/?gh_jid={number}",
                "first_published": published,
            }
        )

    def api(self, request):
        board = request.url.path.split("/")[3]
        if board not in self.boards:
            return httpx.Response(404, json={"status": 404})
        company, jobs = self.boards[board]
        return httpx.Response(200, json={"jobs": jobs} if request.url.path.endswith("/jobs") else {"name": company})

    def web(self, request):
        """The real site redirects a job number to an address with the board's name in it."""
        number = request.url.params.get("token")
        for board, (_, jobs) in self.boards.items():
            if any(str(job["id"]) == number for job in jobs) and "for" not in request.url.params:
                target = f"https://job-boards.greenhouse.io/embed/job_app?for={board}&token={number}"
                return httpx.Response(302, headers={"Location": target})
        return httpx.Response(200, html="<html>Apply</html>")


class PageSite:
    """An ordinary website. The second page of a list is at ?page=2."""

    def __init__(self):
        self.pages = {}

    def __call__(self, request):
        views = self.pages.get(request.url.path)
        number = int(request.url.params.get("page", 1))
        return httpx.Response(200, html=views[number - 1]) if views and number <= len(views) else httpx.Response(404)


class FakeChrome:
    """Chrome without Chrome. It shows what the server sends, or what the test says it draws."""

    def __init__(self, internet):
        self.internet = internet

    def open(self, address, answers=None):
        return FakeTab(self.internet, address, answers)

    async def close(self):
        pass


class FakeTab:
    def __init__(self, internet, address, answers=None):
        self.internet, self.address, self.view = internet, address, 0
        self.answers = [] if answers is None else answers

    async def ask(self, address, headers):
        headers = {**headers, "Sec-Fetch-Mode": "cors"}
        return (await self.internet.answer(httpx.Request("GET", address, headers=headers))).json()

    async def __aenter__(self):
        for address, headers in self.internet.asked.get(self.address, []):
            request = SimpleNamespace(url=address, headers=headers)
            self.answers.append(SimpleNamespace(url=address, request=request, json=partial(self.ask, address, headers)))
        self.views = self.internet.drawn.get(self.address)
        if not self.views:
            try:
                answer = await self.internet.answer(httpx.Request("GET", self.address))
            except httpx.ConnectError:
                raise SourceError("Chrome could not open the page") from None
            if answer.status_code >= 400:
                raise bad_answer(answer.status_code)
            self.views = [answer.text]
        return self

    async def __aexit__(self, *_):
        pass

    async def frames(self):
        view = self.views[self.view]
        return view if isinstance(view, list) else [(self.address, view)]

    async def sort_by_date(self):
        return False

    async def show_most(self):
        return False

    async def press_more(self, skip=0):
        if self.view + 1 == len(self.views):
            return False
        self.view += 1
        return True


class Internet:
    def __init__(self):
        self.sites = {}
        self.requests = Counter()
        self.delay = 0
        self.drawn = {}  # what Chrome shows at an address, when that is more than the server sends
        self.asked = {}  # what the scripts of a page ask for in Chrome, with their headers

    async def answer(self, request):
        host = request.url.host
        self.requests[host] += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if host not in self.sites:
            raise httpx.ConnectError("no such site")
        return self.sites[host](request)

    def web(self, **options):
        web = Web(transport=httpx.MockTransport(self.answer), pause=0, **options)
        web.chrome = FakeChrome(self)
        return web

    def add_page(self, address, *views, drawn=()):
        """A web page. `views` are what the server sends for it, page after page, `drawn` what Chrome shows after each click."""
        parts = httpx.URL(address)
        self.sites.setdefault(parts.host, PageSite()).pages[parts.path] = views
        self.drawn[address] = drawn

    def add_workday(self, tenant="acme", **options):
        site = self.sites[f"{tenant}.wd5.myworkdayjobs.com"] = Workday(tenant.title(), **options)
        return site

    def add_greenhouse(self):
        greenhouse = Greenhouse()
        self.sites["boards-api.greenhouse.io"] = greenhouse.api
        self.sites["boards.greenhouse.io"] = self.sites["job-boards.greenhouse.io"] = greenhouse.web
        return greenhouse
