"""The systems that need a key, count in an odd way, or run on the company's own address.

Each fake site has the habit that the real one showed when it was looked at in a browser.
"""

import asyncio
import json
from datetime import date
from html import escape

import httpx
import pytest

from fake_sites import Internet
from jobradar.models import Newest, SourceError
from jobradar.reading import _filters
from jobradar.sources import (
    adp,
    brassring,
    dayforce,
    eightfold,
    isolved,
    myjobs,
    oracle,
    paycom,
    paycor,
    paylocity,
    phenom,
    radancy,
    sense,
    smartrecruiters,
    successfactors,
    ukg,
    zoho,
)
from test_reading import how
from test_reading import read as read_links
from test_sources import ask, read

GUID = "d30f5023-d13a-481d-a74b-946dc36ff36b"


def answer(**data):
    return httpx.Response(200, json=data)


def test_oracle_reads_the_newest_100():
    internet = Internet()

    def site(request):
        finder = request.url.params["finder"]
        assert "siteNumber=CX_1," in finder and "sortBy=POSTING_DATES_DESC" in finder
        jobs = [
            {
                "Id": str(n),
                "Title": f"Job {n}",
                "PostedDate": "2026-12-29",
                "PrimaryLocation": "Troy, MI, United States",
            }
            for n in range(100)
        ]
        jobs[0] |= {"WorkplaceType": "Hybrid", "secondaryLocations": [{"Name": "Lansing, MI, United States"}]}
        return answer(
            items=[{"TotalJobsCount": 605, "requisitionList": jobs, "organizationsFacet": [{"Name": "Acme USA"}]}]
        )

    internet.sites["ebqb.fa.us2.oraclecloud.com"] = site
    (board,) = oracle.find(
        "https://ebqb.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/jobs?mode=location"
    )
    jobs = read(oracle, board, internet)
    assert isinstance(jobs, Newest) and (len(jobs), jobs.total) == (100, 605)
    assert jobs[0].place == "Troy, MI, United States; Lansing, MI, United States (hybrid)"
    assert jobs[1].url == "https://ebqb.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/1"
    assert oracle.find("https://careers.oracle.com/en/sites/jobsearch/jobs") == ["eeho.fa.us2.oraclecloud.com/CX_45001"]


def test_oracle_has_no_name_for_a_company_with_many_parts():
    internet = Internet()
    parts = [{"Name": "CLBPTS - All Lines of Business"}, {"Name": "Health"}]
    internet.sites["a.oraclecloud.com"] = lambda request: answer(
        items=[{"TotalJobsCount": 0, "requisitionList": [], "organizationsFacet": parts}]
    )
    assert ask(oracle.company, "a.oraclecloud.com/CX_1", internet) == ""


@pytest.mark.parametrize("number_of_jobs", [0, 1, 20, 21, 32, 230])
def test_adp_counts_from_1_and_sends_20_at_a_time(number_of_jobs):
    internet = Internet()

    def site(request):
        first, most = int(request.url.params["$skip"]), min(int(request.url.params["$top"]), 20)
        numbers = [number for number in range(first, first + most) if 1 <= number <= number_of_jobs]
        jobs = [
            {
                "itemID": f"9202125403515_{number}",
                "requisitionTitle": "Security Engineer",
                "postDate": "2026-12-30T03:20:00",
                "customFieldGroup": {
                    "dateFields": [{"dateValue": "2026-12-29T16:50Z", "nameCode": {"codeValue": "PostingDate"}}],
                    "stringFields": [{"nameCode": {"codeValue": "ExternalJobID"}, "stringValue": str(number)}],
                },
                "requisitionLocations": [{"nameCode": {"shortName": " Grand Rapids, MI, US"}}] * 2,
            }
            for number in numbers
        ]
        return answer(jobRequisitions=jobs, meta={"totalNumber": number_of_jobs})

    internet.sites["workforcenow.adp.com"] = site
    link = "https://workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html?cid=12cb-6e&amp;ccId=92_2&amp;lang=en_US"
    assert adp.find(link) == ["12cb-6e/92_2"]
    jobs = read(adp, "12cb-6e/92_2", internet)
    assert len({job.id for job in jobs}) == number_of_jobs
    if jobs:
        assert (jobs[0].place, jobs[0].posted) == ("Grand Rapids, MI, US", date(2026, 12, 29))
        assert jobs[0].url.endswith("recruitment.html?cid=12cb-6e&ccId=92_2&lang=en_US&jobId=1")


@pytest.mark.parametrize(
    "logo, name",
    [
        ("ADAC_Logotype - navy 4.png", "ADAC"),
        ("2025_Waseyabek_Logo_Full-Logo_RGB (002).jpg", "Waseyabek"),
        ("image001.png", ""),
        (None, ""),
    ],
)
def test_adp_only_has_the_logo_for_a_name(logo, name):
    internet = Internet()
    links = [{"linkTypeCode": {"codeValue": "IMG_LOGO", **({"shortName": logo} if logo else {})}}]
    internet.sites["workforcenow.adp.com"] = lambda request: answer(contentLinks=links)
    assert ask(adp.company, "a/b", internet) == name


MYJOBS_OWN_QUESTION = (  # copied from the real page
    "https://my.adp.com/myadp_prefix/mycareer/public/staffing/v1/job-requisitions/apply-custom-filters"
    "?$orderby=postingDate%20desc&$select=reqId,jobTitle,publishedJobTitle,type,jobDescription,jobQualifications"
    ",workLocations,workLevelCode,clientRequisitionID,postingDate,requisitionLocations&$top=10&tz=America/Detroit"
)


def test_myjobs_asks_for_a_key_first():
    internet = Internet()
    internet.sites["myjobs.adp.com"] = lambda request: answer(
        name="Acme Logistics", myJobsToken="secret", properties={"myadpUrl": "https://my.adp.com"}
    )

    def list_of_jobs(request):
        start = request.url.params.get("$skip", 0)
        assert str(request.url).replace(f"&$skip={start}", "") == MYJOBS_OWN_QUESTION
        assert request.headers["myjobstoken"] == "secret"
        place = {
            "nameCode": {"longName": "Acme-Noblesville HQ"},
            "address": {
                "cityName": "Noblesville",
                "countrySubdivisionLevel1": {"codeValue": "IN", "longName": "Indiana"},
                "country": {"codeValue": "USA", "longName": "United States"},
            },
        }
        jobs = [
            {"reqId": str(n), "publishedJobTitle": "Mechanic", "requisitionLocations": [place]}
            for n in range(int(start), min(int(start) + 10, 66))
        ]
        return answer(count=66, jobRequisitions=jobs)

    internet.sites["my.adp.com"] = list_of_jobs
    assert myjobs.find("https://myjobs.adp.com/talcareers/cx") == ["talcareers"]
    jobs = read(myjobs, "talcareers", internet)
    assert len(jobs) == 66 and jobs[0].place == "Noblesville, Indiana, United States"
    assert jobs[0].url == "https://myjobs.adp.com/talcareers/cx/job-details?reqId=0"
    internet.sites["myjobs.adp.com"] = lambda request: answer(
        name="CCL Label External Career Site", myJobsToken="secret"
    )
    assert ask(myjobs.company, "cclcareers", internet) == "CCL Label"


def test_myjobs_lets_the_page_ask_when_the_list_is_empty():
    internet = Internet()
    internet.sites["myjobs.adp.com"] = lambda request: answer(name="Acme", myJobsToken="secret")

    def list_of_jobs(request):
        if "sec-fetch-mode" not in request.headers:
            return answer(count=0, jobRequisitions=[])
        start = int(request.url.params.get("$skip", 0))
        jobs = [{"reqId": n, "jobTitle": f"Clerk {n}"} for n in range(start, min(start + 10, 12))]
        return answer(count=12, jobRequisitions=jobs)

    internet.sites["my.adp.com"] = list_of_jobs
    internet.asked["https://myjobs.adp.com/acme/cx"] = [(MYJOBS_OWN_QUESTION, {"myjobstoken": "secret"})]
    assert [job.title for job in read(myjobs, "acme", internet)] == [f"Clerk {n}" for n in range(12)]


def test_sense_has_the_newest_jobs_in_its_page():
    def row(number):
        place = "Warren, Michigan"
        return {"id": number, "title": f"Engineer {number}", "location": place, "created_on": 1797834684000}

    data = {"organization": {"name": "Acme"}, "jobsData": {"rows": [row(n) for n in range(10)], "count": 176}}
    page = json.dumps({"props": {"pageProps": data}})
    internet = Internet()
    internet.sites["acme.sensehq.com"] = lambda request: httpx.Response(
        200, html=f'<script id="__NEXT_DATA__" type="application/json">{page}</script>'
    )
    (board,) = sense.find('<script src="https://acme.sensehq.com/careers/js/sense-career-inject.js">')
    jobs = read(sense, board, internet)
    assert (len(jobs), jobs.total, ask(sense.company, board, internet)) == (10, 176, "Acme")
    assert (jobs[3].url, jobs[3].posted) == ("https://acme.sensehq.com/careers/jobs/3", date(2026, 12, 21))


@pytest.mark.parametrize("rest", [answer(count=3, jobRequisitions=[]), httpx.Response(400, json={})])
def test_the_newest_jobs_count_when_the_rest_of_the_list_is_missing(rest):
    internet = Internet()
    internet.sites["myjobs.adp.com"] = lambda request: answer(name="Acme", myJobsToken="secret")
    first = answer(count=3, jobRequisitions=[{"reqId": "1", "jobTitle": "SRE"}])
    internet.sites["my.adp.com"] = lambda request: rest if "$skip" in request.url.params else first
    internet.asked["https://myjobs.adp.com/acme/cx"] = [(MYJOBS_OWN_QUESTION, {"myjobstoken": "secret"})]
    jobs = read(myjobs, "acme", internet)
    assert ([job.title for job in jobs], jobs.total) == (["SRE"], 3)


def ukg_site(number_of_jobs):
    def site(request):
        if request.method == "GET" and request.url.path == "/ACME/":
            return httpx.Response(302, headers={"Location": f"https://recruiting.ultipro.com/ACME/JobBoard/{GUID}/?q="})
        if request.method == "GET":
            return httpx.Response(200, html="<title>Acme</title>")
        search = json.loads(request.content)["opportunitySearch"]
        assert search["OrderBy"][0]["Value"] == "postedDateDesc"
        where = {"Address": {"City": "Troy", "State": {"Code": "MI"}, "Country": {"Name": "United States"}}}
        return answer(
            totalCount=number_of_jobs,
            opportunities=[
                {"Id": f"id-{n}", "Title": "Welder", "PostedDate": "2026-12-29T01:00:00Z", "Locations": [where, where]}
                for n in range(search["Skip"], min(search["Skip"] + search["Top"], number_of_jobs))
            ],
        )

    return site


@pytest.mark.parametrize("number_of_jobs, read_jobs", [(0, 0), (52, 52), (100, 100), (400, 100)])
def test_ukg_finds_the_board_and_reads_the_newest(number_of_jobs, read_jobs):
    internet = Internet()
    internet.sites["recruiting.ultipro.com"] = ukg_site(number_of_jobs)
    assert ukg.find("https://recruiting.ultipro.com/ACME/") == ["recruiting.ultipro.com/ACME"]
    jobs = read(ukg, "recruiting.ultipro.com/ACME", internet)
    assert len(jobs) == read_jobs
    assert isinstance(jobs, Newest) == (number_of_jobs > read_jobs)
    if jobs:
        assert jobs[0].place == "Troy, MI"


def test_ukg_with_and_without_the_board_in_the_link():
    internet = Internet()
    internet.sites["recruiting.ultipro.com"] = ukg_site(2)
    links, _ = read_links(
        f"https://recruiting.ultipro.com/ACME/\nhttps://recruiting.ultipro.com/ACME/JobBoard/{GUID}", internet
    )
    assert {link.board for link in links} == {f"recruiting.ultipro.com/ACME/JobBoard/{GUID}"}


FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:newton="http://www.newtonsoftware.com" version="1.0">
  <title>Paycor Recruiting Feed</title><generator>Acme Foods</generator>
  <entry><title>R&amp;D Chef</title>
    <link rel="alternate" href="https://recruitingbypaycor.com/career/CareerHome.action?clientId=8a78&amp;gnk=job&amp;gni=8a99"/>
    <id>8a99</id><updated>2026-12-05T19:06:56Z</updated><published>2026-12-02T21:15:27Z</published>
    <summary type="html">&lt;p&gt;Cook.&lt;/p&gt;</summary>
    <newton:jobId>244</newton:jobId><newton:location>Holland</newton:location><newton:state>MI</newton:state></entry>
</feed>"""


def test_paycor():
    internet = Internet()
    internet.sites["recruitingbypaycor.com"] = lambda request: httpx.Response(
        200, text=FEED, headers={"Content-Type": "application/atom+xml"}
    )
    assert paycor.find("https://recruitingbypaycor.com/career/CareerHome.action?clientId=8a78") == ["8a78"]
    (job,) = read(paycor, "8a78", internet)
    assert (job.title, job.place, job.posted) == ("R&D Chef", "Holland, MI", date(2026, 12, 2))
    assert ask(paycor.company, "8a78", internet) == "Acme Foods"


def test_paylocity():
    internet = Internet()
    item = {
        "JobId": 77,
        "JobTitle": "Cook",
        "PublishedDate": "2026-12-28T00:00:00",
        "JobLocation": {"City": "Grand Rapids", "State": "MI"},
    }
    data = json.dumps({"Jobs": [item], "x": "};"})
    page = f"<title>Acme - Job Opportunities</title><script>window.pageData = {data};\nwindow.other = {{}};</script>"
    internet.sites["recruiting.paylocity.com"] = lambda request: httpx.Response(200, html=page)
    assert paylocity.find(f"https://recruiting.paylocity.com/Recruiting/Jobs/All/{GUID}/Acme") == [GUID]
    (job,) = read(paylocity, GUID, internet)
    assert (job.title, job.place, job.posted) == ("Cook", "Grand Rapids, MI", date(2026, 12, 28))
    assert job.url == "https://recruiting.paylocity.com/Recruiting/Jobs/Details/77"


def test_paycom_uses_the_key_on_the_page():
    internet = Internet()
    internet.sites["www.paycomonline.net"] = lambda request: httpx.Response(
        200, html='<script>{"sessionJWT":"abc"}</script>'
    )

    def jobs(request):
        assert request.headers["Authorization"] == "abc"
        start = json.loads(request.content)["skip"]
        items = [
            {"jobId": n, "jobTitle": "Driver", "postedOn": "12/01/2026", "locations": "Troy, MI"}
            for n in range(start, min(start + 100, 120))
        ]
        return answer(jobPostingPreviewsCount=120, jobPostingPreviews=items)

    internet.sites["portal-applicant-tracking.us-cent.paycomonline.net"] = jobs
    key = "BF658002A0129305455F6888202B70D5"
    assert paycom.find(f"https://www.paycomonline.net/v4/ats/web.php/portal/{key}/career-page") == [key]
    assert paycom.find(f"https://www.paycomonline.net/v4/ats/web.php/jobs?clientkey={key}&session_nonce=1") == [key]
    found = read(paycom, key, internet)
    assert (len(found), found[0].posted) == (120, date(2026, 12, 1))


def test_dayforce_uses_a_key_and_its_cookie():
    internet = Internet()

    def site(request):
        if "sitecontext" in request.url.path:
            return answer(isoCultureCodes=["fr-CA", "en-US"], candidateCorrespondenceClientName="Acme Engineering")
        if request.url.path == "/api/auth/csrf":
            return httpx.Response(200, json={"csrfToken": "t1"}, headers={"Set-Cookie": "key=c1; Path=/"})
        assert request.headers["X-CSRF-TOKEN"] == "t1" and "key=c1" in request.headers["Cookie"]
        body = json.loads(request.content)
        assert (body["clientNamespace"], body["jobBoardCode"], body["cultureCode"]) == (
            "acme",
            "CANDIDATEPORTAL",
            "en-US",
        )
        start = body["paginationStart"]
        items = [
            {
                "jobPostingId": n,
                "jobTitle": "Architect",
                "postingStartTimestampUTC": "2026-12-24T08:00:00+00:00",
                "postingLocations": [{"formattedAddress": "Grand Rapids, MI, USA"}],
            }
            for n in range(start, min(start + 25, 60))
        ]
        return answer(maxCount=60, jobPostings=items)

    internet.sites["jobs.dayforcehcm.com"] = site
    assert dayforce.find("https://jobs.dayforcehcm.com/en-US/acme/CANDIDATEPORTAL") == ["acme/CANDIDATEPORTAL"]
    assert dayforce.find("https://jobs.dayforcehcm.com/Acme/CANDIDATEPORTAL") == ["acme/CANDIDATEPORTAL"]
    jobs = read(dayforce, "acme/CANDIDATEPORTAL", internet)
    assert len(jobs) == 60
    assert jobs[0].url == "https://jobs.dayforcehcm.com/en-US/acme/CANDIDATEPORTAL/jobs/0"


def test_isolved():
    internet = Internet()

    def site(request):
        if request.url.path == "/jobs/":
            return httpx.Response(
                200, html="<title>Acme Manufacturing Jobs</title><script>var x = {domainId : 4321};</script>"
            )
        assert request.url.path == "/core/jobs/4321"
        return answer(
            success=True,
            data={
                "jobs": [
                    {
                        "id": 9,
                        "title": "Machinist",
                        "city": "Troy",
                        "abbreviation": "MI",
                        "startDateRef": "Dec 12, 2026",
                    }
                ]
            },
        )

    internet.sites["acme.isolvedhire.com"] = site
    assert isolved.find("https://acme.isolvedhire.com/jobs/") == ["acme.isolvedhire.com"]
    (job,) = read(isolved, "acme.isolvedhire.com", internet)
    assert (job.title, job.place, job.posted) == ("Machinist", "Troy, MI", date(2026, 12, 12))


def test_zoho():
    internet = Internet()
    item = {
        "id": "55",
        "Posting_Title": "QA Tester",
        "City": "Dallas",
        "State": "Texas",
        "Remote_Job": True,
        "Date_Opened": "2026-12-20",
        "Publish": True,
    }
    data = escape(json.dumps([item, {**item, "id": "56", "Publish": False}]))
    page = f'<input type="hidden" id="jobs" value="{data}">'
    internet.sites["careers.acme.com"] = lambda request: httpx.Response(200, html=page)
    board = zoho.find_in_page("https://careers.acme.com/jobs/Careers", page)
    assert board == "careers.acme.com/jobs/Careers"
    (job,) = read(zoho, board, internet)
    assert (job.title, job.place, job.url) == (
        "QA Tester",
        "Dallas, Texas (remote)",
        "https://careers.acme.com/jobs/Careers/55",
    )


ROW = (
    '<tr class="data-row"><td class="colTitle"><span class="jobTitle hidden-phone"><a href="/job/Troy-Welder-{0}/14{0:05}/" class="jobTitle-link">Welder {0}</a></span>'
    '<div class="jobdetail-phone visible-phone"><span class="jobTitle visible-phone"><a class="jobTitle-link" href="/job/Troy-Welder-{0}/14{0:05}/">Welder {0}</a></span></div></td>'
    '<td class="colLocation"><span class="jobLocation">Troy, MI, US</span></td><td class="colDate"><span class="jobDate">Dec {1}, 2026</span></td></tr>'
)


def successfactors_site(number_of_jobs):
    def site(request):
        assert request.url.params["sortColumn"] == "referencedate" and request.url.params["sortDirection"] == "desc"
        path = request.url.path.strip("/").split("/")
        start = int(path[3]) if path[0] == "go" and len(path) > 3 else int(request.url.params.get("startrow", 0))
        rows = "".join(ROW.format(n, 28 - n // 10) for n in range(start, min(start + 25, number_of_jobs)))
        label = f'<span class="paginationLabel">Results <b>1 - 25</b> of <b>{number_of_jobs:,}</b></span>'
        return httpx.Response(
            200,
            html=f'<script src="//rmkcdn.successfactors.com/x.js"></script>{label}<table id="searchresults">{rows}</table>',
        )

    return site


@pytest.mark.parametrize(
    "link", ["https://career.acme.jobs/go/All-Jobs/3197201/", "https://career.acme.jobs/search?locale=en"]
)
@pytest.mark.parametrize("number_of_jobs, read_jobs", [(0, 0), (30, 30), (1310, 100)])
def test_successfactors(link, number_of_jobs, read_jobs):
    internet = Internet()
    internet.sites["career.acme.jobs"] = successfactors_site(number_of_jobs)
    board = successfactors.find_in_page(link, "rmkcdn.successfactors.com")
    jobs = read(successfactors, board, internet)
    assert len(jobs) == read_jobs
    if jobs:
        assert (jobs[0].id, jobs[0].title, jobs[0].place, jobs[0].posted) == (
            "1400000",
            "Welder 0",
            "Troy, MI, US",
            date(2026, 12, 28),
        )
    if number_of_jobs > read_jobs:
        assert jobs.total == number_of_jobs


def test_radancy_reads_every_page():
    internet = Internet()

    def site(request):
        number = int(request.url.params["CurrentPage"])
        rows = "".join(
            f'<li><a href="/job/troy/teller/1732/{n}" data-job-id="{n}"><h2>Teller {n}</h2><span class="job-location">Troy, Michigan</span></a></li>'
            for n in range((number - 1) * 100, min(number * 100, 250))
        )
        section = (
            f'<section id="search-results" data-total-job-results="250" data-total-pages="3"><ul>{rows}</ul></section>'
        )
        return answer(results=section, filters="", hasJobs=True)

    internet.sites["www.acmecareers.com"] = site
    page = '<link href="//tbcdn.talentbrew.com/x.css"><section id="search-results" data-total-job-results="250">'
    board = radancy.find_in_page("https://www.acmecareers.com/search-jobs", page)
    jobs = read(radancy, board, internet)
    assert len(jobs) == 250
    assert (jobs[7].title, jobs[7].place) == ("Teller 7", "Troy, Michigan")
    assert jobs[7].url == "https://www.acmecareers.com/job/troy/teller/1732/7"


class Phenom:
    """Jobs in two categories. The page of a category carries its first ten jobs."""

    def __init__(self, sorts=True, category=""):
        self.sorts, self.category = sorts, category
        kinds = ["Nursing", "Support", "Support"]
        self.jobs = [
            {
                "jobId": f"J{n}",
                "title": f"Job {n}",
                "category": kinds[n % 3],
                "city": "Troy",
                "state": "Michigan",
                "postedDate": f"2026-{12 - n // 30:02}-{28 - n % 28:02}T00:00:00.000+0000",
            }
            for n in range(330)
        ]

    def __call__(self, request):
        if request.method == "GET":
            found = self.find({"category": [self.category]} if self.category else {})
            data = {"eagerLoadRefineSearch": {"totalHits": len(found), "data": {"jobs": found[:10]}}}
            page = f'phApp = {{"country":"us","locale":"en_us","baseUrl":"https:\\/\\/jobs.acme.org\\/"}}; phApp.ddo = {json.dumps(data)}; /* widgets */'
            return httpx.Response(
                200, html=f"<script>{page}</script>", headers={"Set-Cookie": "PLAY_CSRF_TOKEN=k1; Path=/"}
            )
        assert request.headers["x-csrf-token"] == "k1"
        body = json.loads(request.content)
        found = self.find(body["selected_fields"])
        if self.sorts and body["sortBy"] == "Most recent":
            found = sorted(found, key=lambda job: job["postedDate"], reverse=True)
        return answer(
            refineSearch={"totalHits": len(found), "data": {"jobs": found[body["from"] : body["from"] + body["size"]]}}
        )

    def find(self, ticked):
        return [job for job in self.jobs if all(job.get(name) in values for name, values in ticked.items())]


@pytest.mark.parametrize(
    "site, link, total, read_jobs",
    [
        (Phenom(), "https://jobs.acme.org/us/en/search-results", 330, 100),
        (Phenom(sorts=False), "https://jobs.acme.org/us/en/search-results", 330, 330),
        (Phenom(category="Support"), "https://jobs.acme.org/c/support-jobs", 220, 100),
    ],
)
def test_phenom(site, link, total, read_jobs):
    internet = Internet()
    internet.sites["jobs.acme.org"] = site
    board = phenom.find_in_page(link, "phApp widgets")
    jobs = read(phenom, board, internet)
    assert (len({job.id for job in jobs}), getattr(jobs, "total", len(jobs))) == (read_jobs, total)
    assert jobs[0].url == f"https://jobs.acme.org/job/{jobs[0].id}"
    assert jobs[0].place == "Troy, Michigan"


def test_phenom_notices_a_page_that_it_does_not_understand():
    internet = Internet()
    site = internet.sites["jobs.acme.org"] = Phenom(category="Support")
    site.jobs[1]["category"] = "Other"  # now the jobs on the page don't share a category
    site.find = lambda ticked: site.jobs[:50] if ticked else site.jobs
    with pytest.raises(SourceError, match="its search has 330"):
        read(phenom, "jobs.acme.org/c/support-jobs", internet)


def test_a_system_on_the_company_s_own_address_is_recognised():
    internet = Internet()
    internet.sites["jobs.acme.org"] = Phenom(category="Support")
    (link,), (jobs,) = read_links("Acme https://jobs.acme.org/c/support-jobs", internet)
    assert (how(link), jobs.total) == (("phenom", "jobs.acme.org/c/support-jobs"), 220)


def read_us(source, board, internet):
    async def run():
        async with internet.web(only_us=True) as web:
            return await source.read(board, web)

    return asyncio.run(run())


@pytest.mark.parametrize("name, total", [("United States of America", 110), ("USA", 330)])
def test_phenom_is_asked_for_jobs_in_the_us(name, total):
    """The second site calls it something else, and then all jobs are read as before."""
    internet = Internet()
    site = internet.sites["jobs.acme.org"] = Phenom()
    for number, job in enumerate(site.jobs):
        job["country"] = name if number % 3 == 0 else "India"
    jobs = read_us(phenom, "jobs.acme.org/us/en/search-results", internet)
    assert (len(jobs), jobs.total) == (100, total)
    assert all(int(job.id[1:]) % 3 == 0 for job in jobs) == (total == 110)


def test_oracle_is_asked_for_jobs_in_the_us():
    asked = []

    def site(request):
        asked.append(str(request.url))
        here = "locationId=77" in asked[-1]
        items = [{"Id": n, "Title": "SRE", "PrimaryLocation": "United States"} for n in range(100)]
        places = [{"Id": 5, "Name": "TN, United States"}, {"Id": 77, "Name": "United States"}]
        search = {"TotalJobsCount": 150 if here else 900, "requisitionList": items, "locationsFacet": places}
        return answer(items=[search])

    internet = Internet()
    internet.sites["acme.fa.us2.oraclecloud.com"] = site
    assert read_us(oracle, "acme.fa.us2.oraclecloud.com/CX_1", internet).total == 150
    assert read(oracle, "acme.fa.us2.oraclecloud.com/CX_1", internet).total == 900
    # A place that was picked on the site is in the link
    link = "https://acme.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/jobs?location=Troy&locationId=9"
    assert oracle.find(link) == ["acme.fa.us2.oraclecloud.com/CX_1?locationId=9"]
    read_us(oracle, *oracle.find(link), internet)
    assert "locationId=9," in asked[-1]


def test_successfactors_is_asked_for_jobs_in_the_us():
    def site(request):
        here = request.url.params.get("locationsearch") == "US"
        rows = [
            f'<tr><td><a class="jobTitle-link" href="/job/x/{n}/">SRE</a></td>'
            f'<td class="jobLocation">{"Troy, MI, US" if here or n % 2 else "Pune, IN"}</td></tr>'
            for n in range(int(request.url.params.get("startrow", 0)), 200)[:25]
        ]
        label = f'<span class="paginationLabel">Results 1 to 25 of {120 if here else 200}</span>'
        return httpx.Response(200, html=f'{label}<table id="searchresults">{"".join(rows)}</table>')

    internet = Internet()
    internet.sites["careers.acme.com"] = site
    assert read_us(successfactors, "careers.acme.com/search/", internet).total == 120
    assert read(successfactors, "careers.acme.com/search/", internet).total == 200


def test_when_the_guess_was_wrong_the_page_is_read_like_any_other():
    internet = Internet()
    jobs = "".join(f'<li><a href="/job/{n}/">Software Engineer {n}</a></li>' for n in range(5))
    internet.add_page("https://acme.org/search-jobs", f"<script>var phApp = {{}}</script>{jobs}")
    (link,), (jobs,) = read_links("Acme https://acme.org/search-jobs", internet)
    assert (how(link), len(jobs)) == (("page", ""), 5)


def brassring_site(answer_to_more):
    """Ten jobs are in the page itself, and there are 70 in all."""

    def jobs(numbers):
        facts = {"jobtitle": "R&amp;D Engineer", "lastupdated": "30-Dec-2026", "formtext4": "Troy", "autoreq": None}
        return {
            "Job": [
                {
                    "Link": f"https://careers.acme.com/TGnewUI/Search/home/HomeWithPreLoad?jobid={number}",
                    "Questions": [{"QuestionName": k, "Value": v} for k, v in {"reqid": str(number), **facts}.items()],
                }
                for number in numbers
            ]
        }

    data = {"HotJobs": jobs(range(10)), "TotalCount": 70, "LocationCustomSolrFields": "FORMTEXT4"}
    page = f"""<input id="searchResults" value="{escape(json.dumps(data))}"><input id="CookieValue" value="^abc">
        <input name="__RequestVerificationToken" value="key">"""

    def site(request):
        if request.method == "GET":
            assert dict(request.url.params) == {"partnerid": "26656", "siteid": "5008"}
            return httpx.Response(200, html=page)
        question = json.loads(request.content)
        assert request.headers["rft"] == "key" and question["encryptedSessionValue"] == "^abc"
        start = 50 * (question["pageNumber"] - 1)
        return answer_to_more or answer(Jobs=jobs(range(start, min(start + 50, 70))))

    return site


@pytest.mark.parametrize("answer_to_more, readable", [(None, 70), (httpx.Response(403), 10)])
def test_brassring_starts_with_the_jobs_in_the_page(answer_to_more, readable):
    internet = Internet()
    internet.sites["careers.acme.com"] = brassring_site(answer_to_more)
    (board,) = brassring.find("https://careers.acme.com/TGNewUI/Search/Home/Home?partnerid=26656&amp;siteid=5008#home")
    jobs = read(brassring, board, internet)
    assert (len(jobs), getattr(jobs, "total", 70)) == (readable, 70)
    assert (jobs[0].title, jobs[0].place, jobs[0].posted) == ("R&D Engineer", "Troy", date(2026, 12, 30))


def eightfold_site(number, us=0, api="/api/pcsx/search"):
    """The newest `us` of them are in the US. It gives ten jobs at a time, whatever it is asked for."""

    def site(request):
        asked = request.url.params
        if request.url.path != api:
            return httpx.Response(403, json={"message": "Not authorized for PCSX"})
        assert (asked["domain"], asked["sort_by"]) == ("acme.com", "timestamp")
        places = [["Boise, Idaho, United States of America"]] * us + [["Singapore"]] * (number - us)
        rows = [
            {"id": n, "name": f"Job {n}", "locations": place, "workLocationOption": "onsite", "postedTs": 1798588800}
            for n, place in enumerate(places)
            if asked["location"] in place[0]
        ]
        start = int(asked["start"])
        found = {"positions": [row | {"positionUrl": f"/careers/job/{row['id']}"} for row in rows[start : start + 10]]}
        return answer(**(found | {"count": len(rows)} if "v2" in api else {"data": found | {"count": len(rows)}}))

    return site


@pytest.mark.parametrize("api", ["/api/pcsx/search", "/api/apply/v2/jobs"])
def test_eightfold(api):
    internet = Internet()
    internet.sites["careers.acme.com"] = eightfold_site(885 + 1500, us=885, api=api)
    page = '<script src="https://static.vscdn.net/x.js"></script><script>window._EF_GROUP_ID = "acme.com";</script>'
    board = eightfold.find_in_page("https://careers.acme.com/careers?start=0&pid=43301356&sort_by=hot", page)
    assert board == "careers.acme.com/acme.com"
    assert eightfold.find_in_page("https://careers.acme.com/careers", "<h1>Careers</h1>") is None

    jobs = read_us(eightfold, board, internet)
    assert (len(jobs), jobs.total, len({job.id for job in jobs})) == (100, 885, 100)
    assert jobs[7].url == "https://careers.acme.com/careers/job/7"
    assert (jobs[7].place, jobs[7].posted) == ("Boise, Idaho, United States of America", date(2026, 12, 30))
    assert read(eightfold, board, internet).total == 2385


def test_eightfold_with_few_jobs_and_a_search():
    internet = Internet()
    internet.sites["acme.eightfold.ai"] = eightfold_site(23, us=20)
    board = eightfold.find_in_page("https://acme.eightfold.ai/careers?domain=acme.com&location=Boise", "eightfold")
    assert board == "acme.eightfold.ai/acme.com?location=Boise"
    assert len(read_us(eightfold, board, internet)) == 20
    assert len(read_us(eightfold, "acme.eightfold.ai/acme.com", internet)) == 23  # and the places are sorted out later


def test_oracle_on_the_address_of_the_company():
    """This is how apply.ford.com works. The place that was picked there has another name in the link."""
    internet, asked = Internet(), []

    def server(request):
        asked.append(request.url.params["finder"])
        job = {"Id": "1", "Title": "Nurse", "PrimaryLocation": "Dearborn, MI, United States"}
        return answer(items=[{"TotalJobsCount": 1, "requisitionList": [job]}])

    internet.sites["efds.fa.em5.oraclecloud.com"] = server
    internet.sites["apply.acme.com"] = lambda request: httpx.Response(
        200, html='<a href="https://efds.fa.em5.oraclecloud.com:443/hcmUI/CandidateExperience">Home</a>'
    )
    link = (
        "https://apply.acme.com/en/sites/CX_1/jobs?lastSelectedFacet=LOCATIONS&selectedLocationsFacet=300000000425727"
    )
    (found,), (jobs,) = read_links(link, internet)
    assert how(found) == ("oracle", "efds.fa.em5.oraclecloud.com/CX_1?selectedLocationsFacet=300000000425727")
    assert [job.title for job in jobs] == ["Nurse"]
    assert all(",selectedLocationsFacet=300000000425727," in finder for finder in asked)


def test_smartrecruiters_is_asked_for_jobs_in_the_us():
    internet, asked = Internet(), []

    def server(request):
        asked.append(request.url.params.get("country"))
        total, start = 259 if asked[-1] == "us" else 4000, int(request.url.params["offset"])
        rows = range(start, min(start + 100, total))
        return answer(totalFound=total, content=[{"id": n, "name": f"Job {n}"} for n in rows])

    internet.sites["api.smartrecruiters.com"] = server
    assert len(read_us(smartrecruiters, "Acme", internet)) == 259
    assert asked == [None, "us", "us", "us"]


def test_a_link_that_asks_for_the_us_is_like_one_that_asks_for_nothing():
    """Then a board is easier to read than the page, and jobs in other countries are left out anyway."""

    def filters(query, only_us=True):
        return bool(_filters(f"https://acme.com/jobs?{query}", Internet().web(only_us=only_us)))

    wipro = "searchResultView=LIST&facetFilters=%7B%22jobLocationCountry%22%3A%5B%22United+States%22%5D%7D&pageNumber=0"
    for query in ("country=us", "country=United%20States", wipro):
        assert (filters(query), filters(query, only_us=False)) == (False, True)
    for query in ("country=ca", "q=devops&country=us", "location=Austin"):
        assert filters(query)
    assert not filters("start=0&sort_by=hot&show_all=1", only_us=False)
