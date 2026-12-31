"""What several tests need: a website with one person who can log in."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent))

from jobradar import files, people, website
from jobradar.store import Store

ME, PASSWORD = "me@example.com", "correct horse battery"
FROM_THE_PAGE = {"X-Job-Radar": "1"}


@pytest.fixture
def store(tmp_path, monkeypatch):
    store = Store(tmp_path)
    people.add(store.private / "users.txt", ME, PASSWORD)
    files.write(store.lists_folder / "michigan.txt", "Acme https://acme.com\nhttps://globex.com/jobs\n")
    files.write(store.lists_folder / "dc.csv", "Agency,https://agency.gov/jobs\n")
    monkeypatch.setattr(website.subprocess, "run", lambda *arguments, **options: None)
    return store


@pytest.fixture
def visitor(store):
    return website.create(store.folder, secure=False).test_client()


@pytest.fixture
def client(visitor):
    log_in(visitor)
    return visitor


def log_in(visitor, email=ME, password=PASSWORD):
    return visitor.post("/login", data={"email": email, "password": password})
