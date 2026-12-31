"""Finds the jobs on an ordinary web page.

Many small companies have no hiring system. They write their jobs on a page, and every one does it
in another way: as links, as headings, in a table, or in parts that fold open. This reader skims the
page like a person does. It cuts the page into lines and looks for lines that sound like a job title
(see titles.py), and for links that look like the address of a job. Menus and footers are left out.

It can miss a job with an unusual title, and it can take a menu item for a job. Because only new
jobs go in the email, a wrong one does no harm after the first night.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from urllib.parse import parse_qsl, quote, urldefrag, urlencode, urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser

from .hidden import hidden_jobs
from .models import Job
from .places import names_a_place_abroad
from .text import clean, slug, written_day
from .titles import MODE, PLACE, can_be_title, is_title, split_title

PEOPLE_ONLY = "the site checks whether a person is asking, and says no to programs"
ENOUGH = 3  # with this many links to jobs, titles without such a link don't count

_SKIPPED = set("script style noscript template svg head nav footer select textarea object".split())
_INLINE = set("a abbr b bdi big cite code em font i label mark q s small span strong sub sup time u wbr button".split())
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_ICONS = re.compile("[\ue000-\uf8ff\u200b-\u200f\ufeff]")
_NO_SCRIPT = re.compile(r"<noscript\b.*?</noscript\s*>", re.IGNORECASE | re.DOTALL)

# Parts of a line with nothing between them, as in <span>Contract</span><span>Garden City, NY</span>. The page
# keeps them apart with its layout, so here they need a space.
_EDGE = "\ue000"
_GLUED = re.compile(f"(?<=[A-Za-z0-9)]){_EDGE}+(?=[A-Z][a-z]|\\()|(?<=[a-z)]){_EDGE}+(?=[A-Z0-9])")


@dataclass(eq=False)
class Box:
    """One element of the page, without everything that doesn't matter here."""

    tag: str
    href: str = ""
    parent: Box | None = None
    parts: list[Box | str] = field(default_factory=list)
    start: int = 0  # the lines in it are lines[start:stop]
    stop: int = 0

    def text(self) -> str:
        pieces: list[str] = []
        stack: list[Box | str] = [self]
        while stack:
            part = stack.pop()
            if isinstance(part, str):
                pieces.append(part)
            else:
                edge = "" if part.tag == "wbr" else _EDGE if part.tag in _INLINE else " "
                stack += [edge, *reversed(part.parts), edge]
        return clean(_ICONS.sub("", _GLUED.sub(" ", "".join(pieces))))

    def inside(self):
        """Every box in this one."""
        for part in self.parts:
            if isinstance(part, Box):
                yield part
                yield from part.inside()

    def above(self):
        """This box and every box around it, from small to large."""
        box: Box | None = self
        while box:
            yield box
            box = box.parent


@dataclass(eq=False)
class Line:
    """Text that stands on a line of its own."""

    box: Box
    parts: list[Box | str]
    text: str
    links: list[tuple[Box, str]]  # each link on it, and where it leads
    around: str  # where the link around the whole line leads

    def anchors(self) -> list[tuple[str, str]]:
        """What every link says, and where it leads."""
        return [(link.text(), url) for link, url in self.links] + ([(self.text, self.around)] if self.around else [])


@dataclass(eq=False)
class Spot:
    """A place on the page that names a job."""

    title: str
    line: int
    url: str = ""
    rest: str = ""  # what else the line says
    kind: str = ""  # how it is written, such as "h3" or "li"
    is_link: bool = False  # the title itself leads to `url`, and not a button near it
    again: list[Spot] = field(default_factory=list)  # other places on the page that name the same job


def find_jobs(html: str, address: str, today: date | None = None) -> list[Job]:
    """Every job on the page, with its link, place and day as far as the page tells them."""
    today = today or datetime.now(timezone.utc).date()
    lines = _lines(html, address)
    spots = _titles(lines)
    _use_buttons(spots, lines)
    spots += _unusual_titles(spots, lines)
    spots += _neighbours(spots, lines)
    spots += _same_label_below(spots, lines)
    spots = sorted(_without_menus(spots, lines), key=lambda spot: spot.line)
    numbers = [spot.line for spot in spots]
    spots = _once_each(spots)

    shared = Counter(_same(spot.url) for spot in spots if spot.url)
    jobs: dict[str, Job] = {}
    for spot in spots:
        around = []
        for where in (spot, *spot.again):
            around += [where.rest, *(line.text for line in _belonging(where, numbers, lines)[:14])]
        own_page = spot.url if shared[_same(spot.url)] == 1 else ""
        job = Job(
            id=_free_id(_name_in_address(own_page) or slug(spot.title), jobs),
            title=spot.title,
            url=own_page or to_text(address, spot.title),
            place=_place(around),
            posted=_posted(around, today),
        )
        jobs[job.id] = job
    _add_hidden_data(html, address, jobs)
    return list(jobs.values())


_JOBS = r"(?:jobs?|positions?|openings?|opportunities|vacancies|roles|results)\b"
_HOW_MANY = re.compile(
    rf"\b1 ?(?:-|\u2013|to) ?[\d,]+ (?:of|/) ([\d,]+)\b|^([\d,]+) (?:(?:open|matching|available|current) )?{_JOBS}.{{0,40}}$",
    re.IGNORECASE,
)


def how_many(html: str) -> int:
    """How many jobs there are, where a page says "Showing 1 to 20 of 555" or "1,951 jobs in USA". Otherwise 0."""
    found = [match for line in _lines(html, "") if (match := _HOW_MANY.search(line.text))]
    numbers = [(match[1] or match[2]).replace(",", "") for match in found]
    return max((int(number) for number in numbers if number), default=0)


_NUMBER = re.compile(rf"\b(\d{{1,3}}(?:,\d{{3}})+|\d+)\b(?=\W+(?:\w+\W+){{0,2}}{_JOBS})", re.IGNORECASE)


def says_it_has(html: str, number: int) -> bool:
    """Whether a page speaks of about this many jobs, as in "208 open positions"."""
    tree = _parse(html)
    found = _NUMBER.findall(clean(tree.body.text(separator=" "))) if tree.body else []
    return any(abs(int(told.replace(",", "")) - number) <= max(2, number * 0.05) for told in found)


def name_job(job: Job, jobs: dict[str, Job]) -> None:
    """Give a job from somewhere else the same id that it would have on the page."""
    own_page = "" if is_on_the_list_only(job) else _name_in_address(job.url)
    job.id = _free_id(own_page or slug(job.title), jobs)


def is_on_the_list_only(job: Job) -> bool:
    """Whether a job has no page of its own, so its link leads to words on the page with the list."""
    return ":~:text=" in job.url


def to_text(address: str, words: str) -> str:
    """A link that scrolls to these words on a page. Browsers read a "-" in it as a sign, so that is escaped."""
    return address + ("" if "#" in address else "#") + ":~:text=" + quote(words, safe="").replace("-", "%2D")


# From HTML to lines


def _lines(html: str, address: str) -> list[Line]:
    """Cut the page into lines. Blocks and <br> start a new line, bold text and links do not."""
    root, base = _simplify(html, address)
    lines: list[Line] = []

    def close(box: Box, run: list[Box | str]) -> None:
        text = Box("span", parts=run).text()
        if text:
            links = [inner for part in run if isinstance(part, Box) for inner in (part, *part.inside()) if inner.href]
            found = [(link, _target(link.href, base)) for link in links]
            around = next((_target(outer.href, base) for outer in box.above() if outer.href), "")
            lines.append(Line(box, run, text, found, around))

    def walk(box: Box) -> None:
        box.start = len(lines)
        run: list[Box | str] = []
        together = _is_one_title(box)
        for part in box.parts:
            if (
                together
                or isinstance(part, str)
                or (part.tag in _INLINE and all(inner.tag in _INLINE for inner in part.inside()))
            ):
                run.append(part)
                continue
            close(box, run)
            run = []
            walk(part)
        close(box, run)
        box.stop = len(lines)

    walk(root)
    return lines


def _is_one_title(box: Box) -> bool:
    """Whether a heading only has a <br> in it to look nice, as in "Senior Software<br>Engineer"."""
    if box.tag not in _HEADINGS or not any(inner.tag == "br" for inner in box.inside()):
        return False
    if any(inner.tag not in _INLINE and inner.tag != "br" for inner in box.inside()):
        return False
    pieces = [""]
    stack: list[Box | str] = [box]
    while stack:
        part = stack.pop()
        if isinstance(part, str):
            pieces[-1] += part
        elif part.tag == "br":
            pieces.append("")
        else:
            stack.extend(reversed(part.parts))
    return bool(split_title(" ".join(pieces))[0]) and not any(split_title(piece)[0] for piece in pieces)


def _parse(html: str) -> LexborHTMLParser:
    """Without the parts for browsers that run no scripts, because a tag left open in one can swallow the page."""
    return LexborHTMLParser(_NO_SCRIPT.sub("", html))


def _simplify(html: str, address: str) -> tuple[Box, str]:
    tree = _parse(html)
    root = Box("body")
    stack = [(tree.body, root)] if tree.body else []
    while stack:
        node, box = stack.pop()
        child = node.child
        while child:
            tag = (child.tag or "").lower()
            if tag == "-text":
                box.parts.append(child.text_content or "")
            elif tag[:1].isalpha() and not _skip(child, tag):
                inner = Box(tag, (child.attributes.get("href") or "").strip() if tag == "a" else "", box)
                box.parts.append(inner)
                stack.append((child, inner))
            child = child.next
    return root, _base(tree, address)


def _skip(node, tag: str) -> bool:
    if tag == "header":  # the top of the page, not the top of a job
        return node.css_first("nav") is not None
    return tag in _SKIPPED or node.attributes.get("role") in ("navigation", "contentinfo", "dialog")


def _base(tree: LexborHTMLParser, address: str) -> str:
    tag = tree.css_first("base[href]")
    return urljoin(address, tag.attributes.get("href") or "") if tag else address


def _target(href: str, base: str) -> str:
    """Where a link leads, or "" when that is this page, a mail address or a script."""
    try:
        url = urljoin(base, href)
        return url if url.startswith("http") and urlsplit(url).netloc and _address(url) != _address(base) else ""
    except ValueError:
        return ""


def _address(url: str) -> str:
    """Without the part after "#", unless that names a job, as in /careers#op-711381-project-manager or /#/jobs/12."""
    page, _, mark = url.partition("#")
    return url if re.search(r"\d{4}|^!?/\w", mark) else page


# Titles


def _titles(lines: list[Line]) -> list[Spot]:
    spots = []
    for number, line in enumerate(lines):
        found = [(_best_title(link)[0], line.text, url) for link, url in line.links]
        found = [(title, rest.replace(title, "", 1).strip(), url) for title, rest, url in found if title]
        if not found:
            words = [part for part in line.parts if isinstance(part, str) or not _BUTTON.match(part.text())]
            title, rest = _best_title(Box("span", parts=words))
            if title:
                found = [(title, rest, line.around or (line.links[0][1] if len(line.links) == 1 else ""))]
        spots += [Spot(title, number, url, rest, line.box.tag, bool(url)) for title, rest, url in found]
    return spots


def _best_title(box: Box) -> tuple[str, str]:
    """The title in a link or a line, and what else it says."""
    title, rest = split_title(box.text())
    if title and not rest:
        return title, ""
    for inner in box.inside():  # maybe only a part of it is the title, such as the bold words
        text = inner.text()
        found, more = split_title(text) if " " in text else ("", "")
        if found and not more:
            return found, rest
    return title, rest


# Links that look like the address of a job

_JOB_WORD = re.compile(
    r"(?:^|[-_.])(?:jobs?|careers?|positions?|openings?|opportunit(?:y|ies)|vacanc(?:y|ies)|requisitions?|postings?"
    r"|listings?|roles?|employment|jobdetails?|viewjob|jobdescription|hiring)(?:$|[-_.])",
    re.IGNORECASE,
)
_WIDE_WORD = re.compile(r"career|employment|opportunit|hiring", re.IGNORECASE)  # pages about working there, too
_JOB_PARAMETER = re.compile(
    r"^(?:job|jobs|jobid|job_id|jid|gh_jid|gni|req|reqid|req_id|requisitionid|opportunityid|positionid|position"
    r"|postingid|posting|vacancy|vacancyid|openingid|jobcode|id|p)$",
    re.IGNORECASE,
)
_NOT_A_JOB = re.compile(
    r"^(?:categor(?:y|ies)|tags?|locations?|departments?|teams?|news|blog|press|events?|articles?|insights?"
    r"|services?|solutions?|products?|industr(?:y|ies)|about(?:-us)?|contact(?:-us)?|benefits|culture|faqs?|login"
    r"|sign-?in|register|search|saved(?:-jobs)?|(?:job-)?alerts?|talent-?(?:network|community)|upload-resume"
    r"|testimonials|students|privacy(?:-policy)?|terms|policy|page|feed|rss|sitemap"
    r"|(?:our|why|life|how|what|meet|working|who)-.*)$",
    re.IGNORECASE,
)
_BUTTON = re.compile(
    r"^(?:(?:apply|view|see|read|learn|more|show|open|click|get|full|job|position|role|quick|easy|submit|save|share"
    r"|email|send|continue|start|now|here|online|today|details?|description|this|the|to|for|via|info|information"
    r"|resume|candidate|application)\b\W*)+$",
    re.IGNORECASE,
)


@lru_cache(maxsize=20_000)
def _shape(url: str) -> tuple[tuple, bool] | None:
    """What an address looks like if it can be the page of one job, and whether it has a job number.

    /careers/listing/devops-engineer and /careers/listing/recruiter have the same shape.
    """
    parts = urlsplit(_address(url))
    path = f"{parts.path}/{parts.fragment.lstrip('!')}".split("/")
    steps = [re.sub(r"\.(?:html?|php|aspx?|jsp|cfm)$", "", step, flags=re.IGNORECASE) for step in path if step]
    if steps and steps[-1].lower() in ("apply", "application"):
        steps.pop()
    query = parse_qsl(parts.query)
    # In "entry-level-planner-hiring-event", the word is part of a title.
    words = [index for index, step in enumerate(steps) if _JOB_WORD.search(step) and step.count("-") <= 3]
    ids = [value for name, value in query if _JOB_PARAMETER.match(name) and value]
    if ids and (words or not steps or any("job" in name.lower() for name, _ in query)):
        return (parts.netloc, "?", len(steps)), any(re.search(r"\d{3}", value) for value in ids)
    if not words:
        return None
    if words[-1] == len(steps) - 1 >= 2 and re.search(r"\d{4}|[0-9A-F]{16}", steps[-2]):  # /city/title/1234567/job
        return (parts.netloc, steps[-1].lower(), len(steps)), True
    word = next((index for index in reversed(words) if index + 1 < len(steps)), None)
    if word is None:
        return None
    after = steps[word + 1 :]
    if any(_NOT_A_JOB.match(step) for step in after):
        return None
    return (parts.netloc, steps[word].lower(), len(after)), any(re.search(r"\d{3}", step) for step in after)


@lru_cache(maxsize=20_000)
def _same(url: str) -> str:
    """Two links can lead to one job, one of them straight to its form."""
    return re.sub(r"/(?:apply|application)/?$", "", _address(url)).rstrip("/")


def _use_buttons(spots: list[Spot], lines: list[Line]) -> None:
    """A title often stands above a button such as "View job". Then that is the title's link."""
    numbers = [spot.line for spot in spots]
    for spot in spots:
        if not spot.url:
            near = [anchor for line in _belonging(spot, numbers, lines) for anchor in line.anchors()]
            near = [url for text, url in near if url and _BUTTON.match(text)]
            spot.url = next((url for url in near if _shape(url)), near[0] if near else "")


def _unusual_titles(spots: list[Spot], lines: list[Line]) -> list[Spot]:
    """Jobs without a word for a person at work, such as "Data Analytics".

    They count when their link looks like the links of the other jobs, or like others with a job number.
    """
    taken = {_same(spot.url) for spot in spots if spot.url}
    named_lines = {spot.line for spot in spots}
    groups: dict[tuple, dict[str, list[tuple[str, int, str, bool]]]] = defaultdict(lambda: defaultdict(list))
    for number, line in enumerate(lines):
        for text, url in line.anchors():
            if shape := _shape(url):
                groups[shape[0]][_same(url)].append((text, number, url, shape[1]))
    found = []
    for shape, group in groups.items():
        named = len(taken & group.keys())
        numbered = sum(links[0][3] for links in group.values())
        needed = 0.7 if _WIDE_WORD.search(shape[1]) else 0.3
        if (named and named >= needed * len(group)) or numbered >= max(2, 0.7 * len(group)):
            # In the cards of the other jobs, the title can be the second line, under the name of a department.
            places = [
                at for key in taken & group.keys() for at, link in enumerate(group[key]) if link[1] in named_lines
            ]
            usual = Counter(places).most_common(1)[0][0] if places else 0
            for key in group.keys() - taken:
                texts = [(text, number) for text, number, _, _ in group[key]]
                texts = texts[usual:] + texts[:usual]
                if all(_BUTTON.match(text) for text, _ in texts):  # the title stands above the button
                    others = {spot.line for spot in spots} | {
                        link[1] for other in group if other != key for link in group[other]
                    }
                    texts = [_top_of_card(lines, texts[0][1], others)]
                for text, number in texts:
                    if 3 <= len(text) <= 110 and not _BUTTON.match(text) and not re.search(r"\(\d[\d,.]*\+?\)$", text):
                        found.append(Spot(text, number, group[key][0][2], "", lines[number].box.tag))
                        break
    return found


def _top_of_card(lines: list[Line], number: int, others: set[int]) -> tuple[str, int]:
    """The first line of the largest box around a line that has no other job in it."""
    top = number
    for box in lines[number].box.above():
        if others.intersection(range(box.start, box.stop)):
            break
        top = box.start
    return lines[top].text, top


def _neighbours(spots: list[Spot], lines: list[Line]) -> list[Spot]:
    """Where most items of a list or most cards in a row start with a job title, the others are jobs too."""
    numbers = sorted(spot.line for spot in spots)
    items: dict[Box, Spot] = {}
    for spot in spots:
        item = _own_box(spot.line, numbers, lines)
        if item and item.start == spot.line and not (spot.url and _shape(spot.url)):
            items[item] = spot
    found = []
    for holder, tag in {(item.parent, item.tag): None for item in items}:
        row = [part for part in holder.parts if isinstance(part, Box) and part.tag == tag and part.start < part.stop]
        named = [item for item in row if item in items]
        if len(named) >= max(3, 0.6 * len(row)):
            for item in row:
                text = lines[item.start].text
                if item not in items and can_be_title(text) and not _BUTTON.match(text):
                    found.append(Spot(text, item.start, "", "", items[named[0]].kind))
    return found


_LABEL = re.compile(r"^([A-Za-z][A-Za-z /&]{2,30}?)\s*:")


def _same_label_below(spots: list[Spot], lines: list[Line]) -> list[Spot]:
    """Where the line under every title starts with the same label, such as "Location:", that label marks a job."""

    def label_below(number: int) -> str:
        found = _LABEL.match(lines[number + 1].text) if number + 1 < len(lines) else None
        return found[1].lower() if found else ""

    plain = {spot.line: spot for spot in spots if not (spot.url and _shape(spot.url))}
    label, number = Counter(label_below(line) for line in plain).most_common(1)[0] if plain else ("", 0)
    if not label or number < max(3, 0.6 * len(plain)):
        return []
    kind = next(spot.kind for line, spot in plain.items() if label_below(line) == label)
    return [
        Spot(line.text, place, "", "", kind)
        for place, line in enumerate(lines)
        if place not in plain and label_below(place) == label and can_be_title(line.text)
    ]


def _own_box(number: int, numbers: list[int], lines: list[Line]) -> Box | None:
    """The largest box around a line without the title of another job. `numbers` are the lines of all titles, in order."""
    own = None
    for box in lines[number].box.above():
        inside = numbers[bisect_left(numbers, box.start) : bisect_left(numbers, box.stop)]
        if box.parent is None or any(other != number for other in inside):
            break
        own = box
    return own


def _without_menus(spots: list[Spot], lines: list[Line]) -> list[Spot]:
    """Leave out what only sounds like a job, such as "Technology Consultant" in a list of services."""
    linked = [spot for spot in spots if spot.url and _shape(spot.url)]
    if len({_same(spot.url) for spot in linked}) >= ENOUGH:
        return linked

    def in_menu(spot: Spot) -> bool:
        if not spot.is_link or _shape(spot.url) or re.search(r"\.(?:pdf|docx?)\b", spot.url, re.IGNORECASE):
            return False
        if _on_a_card(spot, lines):
            return False
        for box in lines[spot.line].box.above():
            beside = [link.text() for link in box.inside() if link.href]
            if len(beside) >= 3:
                return sum(is_title(text) or bool(_BUTTON.match(text)) for text in beside) < len(beside) / 2
        return False

    return [spot for spot in spots if not in_menu(spot)]


_JOB_FACT = re.compile(
    r"^(?:full|part)[- ]?time\b|^posted\b|^(?:just now|today|yesterday)$|\b\d+\+? (?:hour|day|week|month)s? ago\b"
    r"|\$ ?\d|\bper (?:hour|year)\b",
    re.IGNORECASE,
)


def _on_a_card(spot: Spot, lines: list[Line]) -> bool:
    """Whether a few words near a title say something that only belongs to a job, such as "Full-Time"."""
    for box in lines[spot.line].box.above():
        if box.stop - box.start > 10:
            break
        if any(len(line.text) <= 40 and _JOB_FACT.search(line.text) for line in lines[box.start : box.stop]):
            return True
    return False


def _once_each(spots: list[Spot]) -> list[Spot]:
    """Many pages name a job twice, for example in a list at the top and again above its text."""
    kinds = Counter(spot.kind for spot in spots if not (spot.url and _shape(spot.url)))
    main = kinds.most_common(1)[0][0] if kinds else ""
    first: dict[str, Spot] = {}  # by address, or by title
    kept: list[Spot] = []
    for spot in spots:
        own_page = spot.url and _shape(spot.url)
        name = _same(spot.url) if own_page else spot.title.lower()
        if name in first and (own_page or spot.kind != main or _shape(first[name].url or "")):
            first[name].again.append(spot)
            continue
        if own_page or spot.kind == main:
            first[name] = first[spot.title.lower()] = spot
        kept.append(spot)
    return kept


# What the page says about each job


def _belonging(spot: Spot, numbers: list[int], lines: list[Line]) -> list[Line]:
    """The lines that go with a title: those in its own box, or else those up to the next title."""
    own = _own_box(spot.line, numbers, lines)
    if own and own.stop - own.start > 1:
        return lines[spot.line + 1 : own.stop][:60] + lines[max(own.start, spot.line - 10) : spot.line]
    following = bisect_left(numbers, spot.line + 1)
    end = numbers[following] if following < len(numbers) else len(lines)
    return lines[spot.line + 1 : min(end, spot.line + 60)]


_TERMS = re.compile(
    r"^(?:(?:permanent|contract(?: to hire)?|temporary|direct hire|full[- ]?time|part[- ]?time|internship)\b\W*)+",
    re.IGNORECASE,
)


def _place(texts: list[str]) -> str:
    texts = [_TERMS.sub("", text) or text for text in texts]
    for text in texts:
        if label := re.match(r"(?:job |work )?locations?\s*[:\-]\s*(.{2,})$", text, re.IGNORECASE):
            place = PLACE.search(label[1]) if len(label[1]) > 60 else None
            return place[0] if place else clean(label[1][:80])
    for text in texts:
        if len(text) <= 120 and (place := PLACE.search(text)):
            mode = MODE.search(text)
            return place[0] + (f" ({mode[0].lower()})" if mode else "")
    if abroad := next((text for text in texts if names_a_place_abroad(text)), ""):
        return abroad
    return next((text for text in texts if len(text) <= 30 and MODE.search(text)), "")


_POSTED = re.compile(r"\b(?:posted|published|opened|added|post(?:ing)? date|date)\b(?: on)?\W*(.{4,40})", re.IGNORECASE)
_OTHER_DAY = re.compile(r"clos|expir|deadline|until|start|due|end|copyright|\u00a9", re.IGNORECASE)
_AGO = re.compile(r"(\d+)\+? ?(hour|day|week|month|year)s? ago|\b(today|yesterday|just now)\b", re.IGNORECASE)
_DAYS = {"hour": 0, "day": 1, "week": 7, "month": 30, "year": 365}


def _posted(texts: list[str], today: date) -> date | None:
    for text in texts:
        told = _POSTED.search(text)
        if told and (ago := _AGO.search(told[1])):
            days = int(ago[1]) * _DAYS[ago[2].lower()] if ago[1] else int(ago[3].lower() == "yesterday")
            return today - timedelta(days=days)
        if told:
            day = written_day(told[1])
        else:
            text = PLACE.sub("", text).strip(" ,|")  # "Austin, TX December 29, 2026"
            day = written_day(text) if len(text) <= 30 and not _OTHER_DAY.search(text) else None
        if day and today - timedelta(days=1500) <= day <= today + timedelta(days=1):
            return day
    return None


def _name_in_address(url: str) -> str:
    """The address itself, without tracking codes, when it leads to one job."""
    if not url or not _shape(url):
        return ""
    parts = urlsplit(_same(url))
    query = [(name, value) for name, value in parse_qsl(parts.query) if not name.lower().startswith("utm_")]
    mark = f"#{parts.fragment}" if parts.fragment else ""
    return parts.netloc.lower() + parts.path.rstrip("/") + (f"?{urlencode(query)}" if query else "") + mark


def _free_id(name: str, jobs: dict[str, Job]) -> str:
    number, free = 1, name
    while free in jobs:
        number += 1
        free = f"{name}-{number}"
    return free


def _add_hidden_data(html: str, address: str, jobs: dict[str, Job]) -> None:
    """Some pages also describe their jobs in a hidden block for Google, which knows more than the text."""
    by_title = {job.title.lower(): job for job in jobs.values()}
    for hidden in hidden_jobs(html):
        job = by_title.get(hidden.title.lower())
        if job:
            job.place, job.posted = job.place or hidden.place, job.posted or hidden.posted
        elif hidden.title:
            own_page = urljoin(address, hidden.url) if hidden.url else ""
            hidden.id = _free_id(_name_in_address(own_page) or slug(hidden.title), jobs)
            hidden.url = own_page or to_text(address, hidden.title)
            jobs[hidden.id] = by_title[hidden.title.lower()] = hidden


_WAITING = re.compile(
    r"just a moment|one moment,? please|request is being verified|verify(?:ing)? (?:that )?you are (?:a )?human"
    r"|checking your browser|are you a robot|enable javascript and cookies|access denied|attention required"
    r"|confirm (?:that )?you(?:.re| are) (?:a )?human",
    re.IGNORECASE,
)


def is_waiting_room(html: str) -> bool:
    """Whether this is not the page itself, but a check that comes before it."""
    if not _WAITING.search(html):
        return False
    tree = _parse(html)
    for node in tree.css("script, style"):
        node.decompose()
    text = clean(tree.body.text(separator=" ")) if tree.body else ""
    title = tree.css_first("title")
    return len(text) < 600 and bool(_WAITING.search(f"{title.text() if title else ''} {text}"))


_NO_NAME = re.compile(
    r"^(?:careers?|jobs?|home|welcome|(?:job|current|open|all|our|available)?\s*(?:openings?|positions?|opportunities"
    r"|jobs|careers|listings?|vacancies)|job search|search jobs|career opportunities|join us|work with us)$",
    re.IGNORECASE,
)


def company(html: str, address: str) -> str:
    """The name of the company behind a page, or "" when the page doesn't tell."""
    tree = _parse(html)
    tag = tree.css_first('meta[property="og:site_name"]')
    names = [clean(tag.attributes.get("content"))] if tag else []
    title = tree.css_first("title")
    if title:
        names += [clean(part) for part in re.split(r"\s[|\u2013\u2014\u00b7\u2022\u00bb:-]\s|\|", title.text())]
    # Titles say many things, so the name has to look like the address: "Acme Solutions" at acmesolutions.com.
    names = [name for name in names if name and "." not in name.strip(".") and not _NO_NAME.match(name)]
    site = max(urlsplit(address).netloc.lower().removeprefix("www.").split(".")[:-1] or [""], key=len)
    site = re.sub(r"[^a-z0-9]", "", site)
    for name in names:
        letters = re.sub(r"[^a-z0-9]", "", name.lower().replace("&", "and"))
        initials = "".join(word[0] for word in re.findall(r"[A-Za-z0-9]+", name)).lower()
        if initials == site or (min(len(letters), len(site)) >= 3 and (letters in site or site in letters)):
            return name
    return (
        names[0] if tag and names and names[0] == clean(tag.attributes.get("content")) and len(names[0]) <= 60 else ""
    )


# The next page of a list

_PAGE_PARAMETER = re.compile(
    r"^(?:page|pg|paged|page_?(?:num|number|no|index)|currentpage|pr|startrow|start|offset|joboffset|from)$",
    re.IGNORECASE,
)
_SIZE_PARAMETER = re.compile(r"^(?:\w*per_?page|page_?size|size|limit|s)$", re.IGNORECASE)
_NEXT = re.compile(r"^(?:next(?: page)?\b\W*|[>\u00bb\u203a]+)$", re.IGNORECASE)


def next_page(html: str, address: str) -> str:
    """The address of the next page of the list, or ""."""
    tree = _parse(html)
    base, here = _base(tree, address), urldefrag(address)[0]
    current, frame = _page_number(here)
    later: dict[int, str] = {}
    for node in tree.css("a[href], link[rel~=next]"):
        try:
            link = urldefrag(urljoin(base, (node.attributes.get("href") or "").strip()))[0]
            number, same = _page_number(link)
        except ValueError:
            continue
        says_next = "next" in (node.attributes.get("rel") or "").lower().split() or (
            same.split("?")[0] == frame.split("?")[0]
            and _NEXT.match(clean(node.text()) or node.attributes.get("aria-label") or "")
        )
        if says_next and link != here and _site(same) == _site(frame):
            return link
        if number is not None and same == frame and number > (current if current is not None else 1):
            later.setdefault(number, link)
    return later[min(later)] if later else ""


def _site(frame: str) -> str:
    return frame.split("/")[0].split("?")[0]


def _page_number(address: str) -> tuple[int | None, str]:
    """The number of a page in a list, and its address without that number."""
    parts = urlsplit(address)
    number, path, rest = None, parts.path.rstrip("/"), []
    for name, value in parse_qsl(parts.query, keep_blank_values=True):
        if _PAGE_PARAMETER.match(name) and value.isdigit():
            number = int(value)
        elif not _SIZE_PARAMETER.match(name):
            rest.append((name, value))
    if in_path := re.fullmatch(r"(.*)/page/(\d+)", path):
        path, number = in_path[1], int(in_path[2])
    return number, f"{parts.netloc}{path}?{urlencode(sorted(rest))}"
