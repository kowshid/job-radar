"""The lists of companies: the three kinds of files, and what people type in them."""

import io

import pytest
from openpyxl import Workbook, load_workbook

from jobradar import cli, links, lists
from jobradar.links import Link, Request
from jobradar.store import Store


def test_reads_links_however_they_are_typed():
    text = """
    https://www.sentinelone.com/jobs
    - Corewell Health: https://spectrumhealth.wd5.myworkdayjobs.com/CorewellHealthCareers/
    2) SentinelOne, www.sentinelone.com/jobs greenhouse:sentinellabs
    [Acme](https://a.com/x), https://b.com/y.
    BEUMER Group https://www.beumergroup.com/careers/jobs/ chrome
    nothing here, not even me@mail.com
    """
    found = [(request.company, request.url, request.system, request.board) for request in links.parse(text)]
    assert found == [
        ("", "https://www.sentinelone.com/jobs", "", ""),
        ("Corewell Health", "https://spectrumhealth.wd5.myworkdayjobs.com/CorewellHealthCareers/", "", ""),
        ("SentinelOne", "https://www.sentinelone.com/jobs", "greenhouse", "sentinellabs"),
        ("Acme", "https://a.com/x", "", ""),
        ("", "https://b.com/y", "", ""),
        ("BEUMER Group", "https://www.beumergroup.com/careers/jobs/", "chrome", ""),
    ]


def test_words_before_a_link_are_its_name():
    (request,) = links.parse("Acme careers page:https://acme.com/careers")
    assert (request.company, request.url, request.system) == ("Acme careers page", "https://acme.com/careers", "")


def test_brackets_in_a_link_belong_to_it():
    text = "https://jobs.acme.com/jobs/?&filter[category]=Information+Technology\nhttps://jobs.acme.com/jobs/?&filter[category]=Intern"
    assert [request.url for request in links.parse(text)] == text.split("\n")


@pytest.mark.parametrize(
    "url, board, name",
    [
        ("https://careers.acme-labs.com/jobs", "", "Acme Labs"),
        ("https://acme.wd5.myworkdayjobs.com/Careers", "acme.wd5.myworkdayjobs.com/Careers", "Acme"),
        (
            "https://recruiting.ultipro.com/INF1010INFT/JobBoard/a1",
            "recruiting.ultipro.com/INF1010INFT/JobBoard/a1",
            "recruiting.ultipro.com INF1010I",
        ),
        ("https://recruitingbypaycor.com/career/x?clientId=8a78", "8a7883c686c4", "recruitingbypaycor.com 8a7883c6"),
        ("https://jobs.lever.co/acme-labs", "acme-labs", "Acme Labs"),
        ("https://career.acme.jobs/go/All-Jobs/3197201/", "", "Acme"),
        ("https://careers.acme/global/en/search-results", "", "Acme"),
        ("https://www.acme.co.uk/careers", "", "Acme"),
    ],
)
def test_names_of_last_resort(url, board, name):
    assert links.name_from_address(url, board) == name


def in_file(kind, rows):
    """The same companies in each of the three kinds of files."""
    if kind == ".txt":
        return "\n".join(" ".join(row) for row in rows).encode()
    if kind == ".csv":
        return ("\ufeff" + "\r\n".join(";".join(row) for row in rows)).encode()
    book = Workbook()
    for row in rows:
        book.active.append(row)
    saved = io.BytesIO()
    book.save(saved)
    return saved.getvalue()


@pytest.mark.parametrize("kind", lists.KINDS)
def test_every_kind_of_file_can_be_read_and_changed(tmp_path, kind):
    rows = [["Company", "Careers"], ["Acme", "https://acme.com/careers"], ["", "https://globex.com/jobs/"]]
    (tmp_path / f"michigan{kind}").write_bytes(in_file(kind, rows))
    assert lists.names(tmp_path) == ["michigan"]

    asked = links.parse("Acme https://www.acme.com/careers/\nInitech https://initech.com/jobs lever:initech")
    assert [request.company for request in lists.add(tmp_path, "michigan", asked)] == ["Initech"]
    found = [(one.company, one.url) for one in lists.read(tmp_path, "michigan")]
    assert found == [
        ("Acme", "https://acme.com/careers"),
        ("", "https://globex.com/jobs/"),
        ("Initech", "https://initech.com/jobs"),
    ]
    lists.remove(tmp_path, "michigan", "https://globex.com/jobs")
    assert [one.company for one in lists.read(tmp_path, "michigan")] == ["Acme", "Initech"]
    assert [path.name for path in tmp_path.iterdir()] == [f"michigan{kind}"]


def test_the_rest_of_a_text_file_stays_as_it_is(tmp_path):
    path = tmp_path / "dc.txt"
    path.write_text("# agencies\n\nAcme https://acme.com\n# contractors\nhttps://globex.com")
    lists.add(tmp_path, "dc", [Request("https://initech.com", "Initech", "greenhouse", "initech")])
    lists.remove(tmp_path, "dc", "http://www.acme.com/")
    assert (
        path.read_text()
        == "# agencies\n\n# contractors\nhttps://globex.com\nInitech https://initech.com greenhouse:initech\n"
    )


def test_columns_with_names(tmp_path):
    """This is what the list of the first version looks like."""
    path = tmp_path / "michigan.csv"
    path.write_text(
        'company,url,system,board,added\n"Smith, Jones",https://a.com,Lever,smith,2026-12-29\n,https://b.com,,,\n'
    )
    first, second = lists.read(tmp_path, "michigan")
    assert (first.company, first.system, first.board) == ("Smith, Jones", "lever", "smith")
    assert (second.url, second.system) == ("https://b.com", "")
    lists.add(tmp_path, "michigan", [Request("https://c.com", "C")])
    assert path.read_text().splitlines()[-1] == "C,https://c.com,,,"


def test_a_link_behind_a_word_in_excel(tmp_path):
    book = Workbook()
    book.active.append(["Acme"])
    book.active["A1"].hyperlink = "https://acme.com/careers"
    book.save(tmp_path / "ohio.xlsx")
    lists.add(tmp_path, "ohio", [Request("https://globex.com", "Globex")])
    assert [(one.company, one.url) for one in lists.read(tmp_path, "ohio")] == [
        ("Acme", "https://acme.com/careers"),
        ("Globex", "https://globex.com"),
    ]
    assert load_workbook(tmp_path / "ohio.xlsx").active["A2"].value == "Globex"


def test_names_of_lists(tmp_path):
    assert [lists.title(name) for name in ("michigan", "dc", "new-york", "Washington DC")] == [
        "Michigan",
        "DC",
        "New York",
        "Washington DC",
    ]
    assert lists.create(tmp_path, " Washington  DC ") == "Washington DC"
    for wrong in ("washington dc", "../secret", ".hidden", "", "x" * 41):
        with pytest.raises(lists.ListError):
            lists.create(tmp_path, wrong)
    (tmp_path / "~$ohio.xlsx").touch()  # Excel makes these while a file is open
    (tmp_path / "notes.md").touch()
    assert lists.names(tmp_path) == ["Washington DC"]


@pytest.mark.parametrize("name, content", [("jobs.pdf", b""), ("jobs.xlsx", b"not a workbook")])
def test_files_that_are_something_else(name, content):
    with pytest.raises(lists.ListError):
        lists.from_file(name, content)


def test_what_is_known_about_a_link_survives_a_round_trip(tmp_path):
    link = Link("https://a.com", 'Smith, Jones & "Co"', "lever", "smith")
    links.save(tmp_path / "links.csv", [link])
    assert links.load(tmp_path / "links.csv") == {"a.com": link}


def test_what_somebody_typed_counts_more_than_what_was_found_out(tmp_path):
    store = Store(tmp_path)
    store.remember([Link("https://a.com/", "Found", "lever", "found"), Link("https://b.com", "", "page", "")])
    store.lists_folder.mkdir()
    (store.lists_folder / "dc.txt").write_text("https://a.com\nTyped https://b.com chrome\nhttps://careers.c-labs.com")
    found = [(link.name, link.system, link.board) for link in store.links("dc")]
    assert found == [("Found", "lever", "found"), ("Typed", "chrome", ""), ("C Labs", "unknown", "")]


def test_add_and_remove_in_the_terminal(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("JOBRADAR_DATA", str(tmp_path))
    monkeypatch.setattr(cli, "run_look", lambda options: 0)
    assert cli.main(["add", "--list", "michigan", "Acme https://acme.com", "Acme West https://west.acme.com"]) == 0
    assert cli.main(["add", "--list", "Michigan", "https://acme.com", "Globex https://globex.com"]) == 0
    assert cli.main(["remove", "--list", "michigan", "acm"]) == 1
    assert cli.main(["remove", "--list", "michigan", "acme"]) == 0
    assert cli.main(["remove", "--list", "michigan", "https://globex.com/"]) == 0
    assert cli.main(["remove", "--list", "ohio", "Acme"]) == 1
    said = capsys.readouterr()
    assert said.out.splitlines() == [
        "Added 2 to Michigan.",
        "Added 1 to Michigan. 1 were on it already.",
        "No company on Michigan has this name or link. Do you mean Acme or Acme West?",
        "Removed Acme from Michigan.",
        "Removed Globex from Michigan.",
    ]
    assert said.err == "There is no list called ohio. These are there: michigan.\n"
    assert (tmp_path / "lists/michigan.txt").read_text() == "Acme West https://west.acme.com\n"
