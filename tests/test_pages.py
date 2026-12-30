"""Ordinary web pages. The files in tests/pages copy the ways in which real companies list their jobs."""

import asyncio
from datetime import date
from pathlib import Path

import pytest

from fake_sites import Internet
from jobradar.pages import company, find_jobs, how_many, next_page
from jobradar.sources import chrome, page
from jobradar.titles import is_title, split_title

HERE = "https://acme.com/careers/"
TODAY = date(2026, 12, 29)


def jobs_on(name):
    html = (Path(__file__).parent / "pages" / f"{name}.html").read_text()
    return find_jobs(html, HERE, TODAY)


def summary(name):
    return [(job.title, job.place, job.posted.isoformat() if job.posted else "") for job in jobs_on(name)]


def test_a_list_of_links_ignores_the_news_and_the_categories():
    jobs = jobs_on("blog-list")
    assert [job.title for job in jobs] == [
        "PI System Engineer",
        "Process Engineer",
        "Data Analytics",
        "Network Architect",
    ]
    assert jobs[0].url == "https://acme.com/careers/listing/pi-system-engineer/"
    assert jobs[0].place == "Troy, MI"


def test_dates_and_see_position_buttons():
    assert summary("dates-and-buttons") == [("Sr. Java Developer", "", "2026-11-16"), ("QA Lead", "", "2026-10-02")]


def test_a_list_at_the_top_and_the_texts_below():
    jobs = jobs_on("list-and-details")
    assert summary("list-and-details")[0] == ("Business Systems Analysts", "Novi, MI", "2026-07-17")
    assert [job.id for job in jobs] == ["business-systems-analysts", "database-administrators", "software-developers"]
    assert jobs[0].url == HERE + "#:~:text=Business%20Systems%20Analysts"


def test_only_headings():
    assert summary("headings") == [
        ("Senior Software Engineer", "Rochester Hills, MI", "2026-07-27"),
        ("ERP Business Analyst", "Remote / Onsite", "2026-07-20"),
    ]


def test_no_headings_at_all():
    jobs = jobs_on("plain-text")
    assert [job.title for job in jobs] == ["Web Developer", "Project Manager - Healthcare", "Salesforce Developer"]
    assert jobs[1].url.endswith("#:~:text=Project%20Manager%20%2D%20Healthcare")  # a bare "-" has a meaning there


def test_parts_that_fold_open_with_unusual_titles_in_between():
    titles = [job.title for job in jobs_on("accordion")]
    assert len(titles) == 7
    assert "Data Analytics" in titles and "Artificial Intellignce" in titles


def test_cards_that_only_work_with_a_script():
    assert summary("cards-without-links") == [
        ("Senior Architect", "", "2026-12-07"),
        ("FEA Ansys Engineer", "", "2026-09-02"),
        ("AWS L2", "", "2026-10-07"),
        ("Lead - AWS Site Reliability", "", "2026-08-31"),
    ]


def test_bold_titles_with_the_same_label_under_each():
    titles = [job.title for job in jobs_on("bold-titles")]
    assert titles == [
        "Java Developer (TJD24)",
        "SAP SD/MM Functional",
        "Cloud Solution Architect",
        "QA Automation Engineer",
    ]


def test_one_long_paragraph():
    assert summary("one-long-paragraph") == [("Computer Systems Analyst", "Grand Rapids, MI 49546", "2026-12-28")]


def test_the_date_in_front_of_the_title():
    jobs = jobs_on("date-first")
    assert summary("date-first")[0] == ("Software Developers", "", "2026-07-06")
    assert [job.id for job in jobs] == [f"acme.com/careers/jobdetail.asp?id={number}" for number in (84, 81, 75)]


def test_links_to_another_part_of_the_page():
    jobs = jobs_on("links-within-the-page")
    assert [(job.id, job.place) for job in jobs] == [
        ("acme.com/careers#op-711381-bridge-project-manager", "Farmington Hills, Michigan, United States"),
        ("acme.com/careers#op-706959-engineering-interns-summer-2027", "Farmington Hills, Michigan, United States"),
        ("acme.com/careers#op-599683-bridge-project-manager-", "Flint, Michigan, United States"),
    ]
    assert jobs[0].url == "https://acme.com/careers/#op-711381-bridge-project-manager"


def test_links_to_pdf_files():
    jobs = jobs_on("pdf-links")
    assert [job.title for job in jobs][1:3] == ["Sr. Scrum Master", "Sr. Software Developer - Java, Spring"]
    assert jobs[1].url == "https://www.acme.com/_files/ugd/a2.pdf"


def test_the_same_title_in_two_places_is_two_jobs():
    jobs = jobs_on("title-twice")
    assert [(job.id, job.place) for job in jobs] == [
        ("full-stack-net-developer", "Massachusett, USA"),
        ("net-developer", "Texas, USA"),
        ("java-developer", "Dallas, TX"),
        ("net-developer-2", "Ohio, USA"),
    ]


def test_cards_inside_links():
    assert summary("cards-in-links") == [
        ("IT Service Management Analyst", "Grand Rapids, Michigan (hybrid)", ""),
        ("Senior Software Engineer", "Grand Rapids, Michigan", ""),
        ("Cyber Security", "Holland, Michigan (hybrid)", ""),
    ]


def test_a_table():
    assert summary("table") == [
        ("Oracle DBA", "Lansing, MI", "2026-12-01"),
        ("Java Developer", "Detroit, MI", "2026-12-14"),
        ("SAP FICO", "Remote", "2026-12-15"),
    ]


def test_a_heading_that_breaks_over_two_lines():
    assert summary("heading-in-two-lines") == [
        ("Senior Software Engineer", "Grand Rapids, MI", ""),
        ("Electrical Engineer", "Grand Rapids, MI", ""),
        ("Test Technician", "Holland, MI", ""),
    ]


def test_an_old_page_where_tables_hold_everything():
    """The menu is in the same table as the job, and a button far from the title says "Submit Resume"."""
    assert [job.title for job in jobs_on("layout-in-tables")] == ["Software Engineer"]


def test_words_that_only_the_layout_keeps_apart():
    """This page also has a tag left open in <noscript>, which hides everything below it from a simple reader."""
    assert summary("open-noscript") == [
        ("Databricks Administrator", "Austin, TX", "2026-12-29"),
        ("Senior Network Engineer", "Richfield, MN", "2026-12-28"),
        ("ServiceNow Developer", "Orlando, FL", ""),
    ]


def test_cards_with_a_line_above_the_title():
    """The department stands above the title, and one title has no word for a person at work."""
    names = ["Application Developer", "Data Engineer", "Enterprise Architecture", "Project Manager"]
    cards = "".join(
        f'<a href="/careers/JobDetail?jobId={1000 + n}"><p>Consulting</p><h3>{name}</h3><p>Troy, MI</p></a>'
        for n, name in enumerate(names)
    )
    assert [job.title for job in find_jobs(f"<main>{cards}</main>", HERE)] == names


def test_a_title_that_speaks_of_hiring():
    """The address of each job is /town/title/number/job, and the word "hiring" in a title is not a part of that."""
    names = ["CAD Technician", "Structural Engineer", "Planner - Hiring Event with Acme"]
    links = "".join(
        f'<li><a href="/tampa-fl/{name.lower().replace(" ", "-")}/A7E48037EBA94407B7919C08F7E3A3E{n}/job/"><h2>{name}</h2></a></li>'
        for n, name in enumerate(names)
    )
    assert [job.title for job in find_jobs(f"<ul>{links}</ul>", HERE)] == names


@pytest.mark.parametrize(
    "words, number",
    [
        ("Displaying <b>1</b> to <b>10</b> of <b>1,843</b> matching jobs", 1843),
        ("<h1>1,951 Jobs in USA</h1><p>Engineering</p><p>45 jobs</p>", 1951),
        ("208 Open positions", 208),
        ("We have filled 300 positions", 0),
    ],
)
def test_how_many_jobs_a_page_says_it_has(words, number):
    assert how_many(f"<p>{words}</p>") == number


def test_one_card_among_the_menus():
    ((title, _, posted),) = summary("one-card")
    assert (title, posted) == ("Robotics Engineer", "2026-12-22")


def test_a_page_without_jobs():
    assert jobs_on("no-jobs") == []


def test_hidden_data_for_google_fills_the_gaps():
    data = """{"@context": "https://schema.org", "@type": "ItemList", "itemListElement": [
        {"@type": "ListItem", "item": {"@type": "JobPosting", "title": "Data Engineer", "datePosted": "2026-12-20",
         "jobLocation": {"address": {"addressLocality": "Troy", "addressRegion": "MI"}}}},
        {"@type": "ListItem", "item": {"@type": "JobPosting", "title": "Summer Program", "url": "/careers/summer-program-77"}}]}"""
    html = f'<h2>Data Engineer</h2><p>Build pipelines.</p><script type="application/ld+json">{data}</script>'
    first, second = find_jobs(html, HERE, TODAY)
    assert (first.title, first.place, first.posted) == ("Data Engineer", "Troy, MI", date(2026, 12, 20))
    assert (second.title, second.url) == ("Summer Program", "https://acme.com/careers/summer-program-77")


@pytest.mark.parametrize(
    "words, day",
    [
        ("Posted 3 days ago", "2026-12-26"),
        ("Posted: today", "2026-12-29"),
        ("Posted 1 year ago", "2025-12-29"),
        ("Date posted 14 December 2026", "2026-12-14"),
        ("Dec. 14, 2026", "2026-12-14"),
        ("27/11/2026", "2026-11-27"),
        ("Closing date: 01/15/2027", ""),
        ("Founded in 1999", ""),
    ],
)
def test_dates_however_they_are_written(words, day):
    (job,) = find_jobs(f"<div><h3>Java Developer</h3><p>{words}</p></div>", HERE, TODAY)
    assert (job.posted.isoformat() if job.posted else "") == day


def test_titles():
    for title in (
        "Senior Software Engineer",
        "Vice President of Business Development",
        ".Net Developer",
        "Shift Lead Production - 2nd Shift",
        "Senior Manager, Medical Device Development",
        "Electrician",
        "HR Business Partner",
        "Co-op, Mechanical Engineering",
        "A&P Mechanic",
        "Engenheiro(a) DevOps",
        "Nurse Tech",
        "Line Cook",
        "full stack Java developer with AWS",
    ):
        assert is_title(title), title
    for other in (
        "Careers",
        "Engineer",
        "Join our team of engineers",
        "Business Analyst (5)",
        "What Our Engineers Say",
        "You report to the Plant Manager.",
        "Our Leadership Team",
        "5+ years of experience as a developer",
        "Speak with an Acme Expert",
        "Attorney Opportunities",
        "Careers + Internships",
        "Pentangle Tech Services",
        "Contact: Jane Doe, President - Ph: (346) 555-0100",
        "Mentor and train associates",
        "drops; lead the migration as developer",
        "Maria Cook",
    ):
        assert not is_title(other), other
    assert split_title("1. Data Engineer (Hybrid)") == ("Data Engineer", "Hybrid")
    assert split_title("Job title:Certified Scrum Master") == ("Certified Scrum Master", "")
    assert split_title("Staff Engineer Software Apply Now") == ("Staff Engineer Software", "")
    assert split_title("Position: Sales Manager, Grand Rapids, MI") == ("Sales Manager", "Grand Rapids, MI")
    assert split_title("Pharma Quality Assurance Engineer, Austin TX") == (
        "Pharma Quality Assurance Engineer",
        "Austin TX",
    )
    assert split_title("JOB TITLE: Big Data Developer (multiple openings)") == (
        "Big Data Developer",
        "multiple openings",
    )


@pytest.mark.parametrize(
    "address, links, following",
    [
        ("https://a.com/jobs", ["/jobs/page/2", "/jobs/page/3"], "https://a.com/jobs/page/2"),
        ("https://a.com/jobs/page/2", ["/jobs", "/jobs/page/3"], "https://a.com/jobs/page/3"),
        (
            "https://a.com/jobs/?type=it",
            ["?type=it&page=2#results", "?type=hr&page=2"],
            "https://a.com/jobs/?type=it&page=2",
        ),
        ("https://a.com/jobs?startrow=25", ["?startrow=0", "?startrow=50"], "https://a.com/jobs?startrow=50"),
        ("https://a.com/jobs/page/3", ["/jobs/page/1", "/jobs/page/2"], ""),
        (
            "https://a.com/SearchJobs",
            ["/SearchJobs/?jobRecordsPerPage=10&jobOffset=10"],
            "https://a.com/SearchJobs/?jobRecordsPerPage=10&jobOffset=10",
        ),
        ("https://a.com/jobs", ["/blog/page/2", "https://b.com/jobs/page/2"], ""),
    ],
)
def test_next_page(address, links, following):
    assert next_page("".join(f'<a href="{link}">x</a>' for link in links), address) == following


@pytest.mark.parametrize(
    "head, address, name",
    [
        ("<title>Careers | Acme Solutions</title>", "https://www.acmesolutions.com/careers", "Acme Solutions"),
        (
            '<meta property="og:site_name" content="American House"><title>Jobs</title>',
            "https://ahcdetroit.org/x",
            "American House",
        ),
        ("<title>Grand Rapids Public Museum - Careers</title>", "https://grpm.org/x", "Grand Rapids Public Museum"),
        ("<title>Careers</title>", "https://www.novozen.com/careers", ""),
        ("<title>Careers | Acme Labs</title>", "https://a.com/careers", ""),
        ("<title>Jobs | Knape & Vogt</title>", "https://knapeandvogt.com/pages/careers", "Knape & Vogt"),
        ("<title>Current Openings | IBM Careers</title>", "https://www.ibm.com/careers", "IBM Careers"),
    ],
)
def test_company_names(head, address, name):
    assert company(f"<html><head>{head}</head></html>", address) == name


def read(source, address, internet):
    async def run():
        async with internet.web() as web:
            return await source.read(address, web)

    return asyncio.run(run())


def listing(numbers, more=""):
    return "".join(f'<li><a href="/job/{n}/">Software Engineer {n}</a></li>' for n in numbers) + more


def test_a_page_is_followed_to_its_end():
    internet = Internet()
    pages = [listing(range(n * 10, n * 10 + 10), f'<a href="?page={n + 2}">Next</a>') for n in range(5)]
    internet.add_page("https://acme.com/jobs", *pages, listing(range(40, 50), '<a href="?page=7">Next</a>'))
    assert len(read(page, "https://acme.com/jobs", internet)) == 50


def test_buttons_are_pressed_while_they_bring_new_jobs():
    internet = Internet()
    internet.add_page(
        "https://acme.com/jobs", "", drawn=[listing(range(10 * n)) for n in range(1, 5)] + [listing(range(40))] * 20
    )
    assert len(read(chrome, "https://acme.com/jobs", internet)) == 40
