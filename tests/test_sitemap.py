"""A career page whose link to page 2 shows page 1 again, and the map of the site that has the other jobs."""

import asyncio

import httpx

from fake_sites import Internet
from jobradar.models import Job
from jobradar.sources import page

HERE = "https://careers.acme.com/us-en/jobs"
SHOWN = {1001: "Lead OT Engineer", 1002: "Sr. Windows Sys Admin", 1003: "Java Developer (On Site)"}
MORE = {1004: "senior-qa-engineer-with-sql", 1005: "agentic-ai-architect"}


def acme(total=5, map_of="us-en/jobs", index=False):
    links = {1001: "lead-ot-engineer", 1002: "sr-windows-sys-admin", 1003: "java-developer-on-site"}
    cards = "".join(
        f'<h2><a href="/us-en/jobs/{number}/{links[number]}/">{title}</a></h2>' for number, title in SHOWN.items()
    )
    list_page = (
        f'<p>Displaying <b>1</b> to <b>3</b> of <b>{total}</b> jobs</p>{cards}<a href="/us-en/jobs?page=2">2</a>'
    )
    jobs = "".join(
        f"<url><loc>https://careers.acme.com/{part}/{number}/{name}/</loc></url>"
        for number, name in {**links, **MORE}.items()
        for part in (map_of, "ca-fr/offres")
    )
    others = "<url><loc>https://careers.acme.com/us-en/jobs/</loc></url><url><loc>https://careers.acme.com/us-en/blog/a/b/</loc></url>"
    files = {
        "/robots.txt": "User-agent: *\nSitemap: https://careers.acme.com/map.xml",
        "/map.xml": f"<urlset>{jobs}{others}</urlset>",
    }
    if index:
        files["/jobs-1.xml"] = files["/map.xml"]
        files["/map.xml"] = (
            "<sitemapindex><loc>https://careers.acme.com/news.xml</loc><loc>https://careers.acme.com/jobs-1.xml</loc></sitemapindex>"
        )

    def site(request):
        if text := files.get(request.url.path):
            return httpx.Response(200, text=text, headers={"Content-Type": "application/xml"})
        if request.url.path == "/us-en/jobs/1004/senior-qa-engineer-with-sql/":
            data = '{"@type": "JobPosting", "title": "Senior QA Engineer (SQL)", "datePosted": "2026-12-28", "jobLocation": {"address": {"addressLocality": "Troy", "addressRegion": "MI"}}}'
            return httpx.Response(200, html=f'<script type="application/ld+json">{data}</script>')
        return httpx.Response(200, html=list_page)

    internet = Internet()
    internet.sites["careers.acme.com"] = site
    return internet


def ask(work, internet):
    async def run():
        async with internet.web() as web:
            return await work(web)

    return asyncio.run(run())


def titles(internet):
    return [job.title for job in ask(lambda web: page.read(HERE, web), internet)]


def test_the_map_has_the_jobs_that_the_page_does_not_show():
    assert titles(acme(total=9)) == [*SHOWN.values(), "Senior QA Engineer with SQL", "Agentic AI Architect"]
    assert len(titles(acme(total=9, index=True))) == 5


def test_the_map_is_left_alone_when_the_page_shows_enough():
    internet = acme(total=3)
    assert titles(internet) == list(SHOWN.values())
    assert internet.requests["careers.acme.com"] == 2


def test_other_pages_are_not_taken_for_jobs():
    assert titles(acme(total=9, map_of="us-en/news")) == list(SHOWN.values())


def test_the_page_of_a_job_says_more_than_its_address():
    job = Job("1", "Senior QA Engineer with SQL", f"{HERE}/1004/senior-qa-engineer-with-sql/")
    ask(lambda web: page.details(job, "", web), acme())
    assert (job.title, job.place, str(job.posted)) == ("Senior QA Engineer (SQL)", "Troy, MI", "2026-12-28")
