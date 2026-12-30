"""Tells a job title from the other words on a page."""

from __future__ import annotations

import re

from .text import WRITTEN_DAY, clean

# Words for a person at work. A title has at least one of them.
_WORKERS = """
    accountant actuary adjuster administrator admin advisor adviser agent aide analyst animator apprentice architect
    artist assembler assistant associate attendant attorney auditor baker banker barista bartender biologist
    bookkeeper broker butcher buyer caregiver carpenter cashier chaplain chef chemist clerk coach consultant
    controller cook coordinator co-ordinator copywriter counsel counselor courier custodian dba dean dentist
    designer developer devops director dishwasher dispatcher doctor driver economist editor electrician engineer
    estimator evangelist examiner executive expert fabricator facilitator faculty fellow finisher foreman generalist
    grinder groundskeeper guard handler housekeeper hygienist illustrator inspector installer instructor integrator
    intern internship interpreter investigator janitor journeyman journeyperson laborer landscaper lawyer lead leader
    lecturer liaison librarian loader lpn machinist manager marketer mechanic merchandiser millwright modeler molder
    nurse officer operator packer painter paralegal pharmacist phlebotomist photographer physician picker pilot
    planner plumber porter president producer professor programmer psychologist receptionist recruiter registrar rep
    representative researcher rn roofer scheduler scientist sdet secretary selector sonographer specialist sre
    statistician stocker strategist superintendent supervisor surgeon tech technician technologist teacher teller
    tester therapist toolmaker trader trainee trainer translator tutor underwriter vp warehouseman welder worker
    writer
"""
_WORKER = re.compile(
    r"\b(?:" + "|".join(sorted(_WORKERS.split(), key=len, reverse=True)) + r")s?\b"
    r"|\b(?:co-?op|scrum master|product owner|business partner|(?:team|crew) member|head of|yard jockey)\b",
    re.IGNORECASE,
)
# These say too little on their own. "Electrician" is a job, "Manager" is a menu item.
_VAGUE = {
    *"admin agent analyst architect assistant associate consultant coordinator developer devops director engineer".split(),
    *"executive expert faculty intern internship lead leader manager officer operator programmer specialist".split(),
    *"supervisor technician tester trainee".split(),
}
# Words from sentences, menus and buttons.
_NOT_IN_A_TITLE = re.compile(
    r"\b(?:we|our|ours|you|your|my|they|their|who|what|why|how|when|where|is|are|was|were|be|will|can|join|meet"
    r"|become|hire|hires|hiring|looking|seeking|learn|read|see|click|view|find|explore|discover|browse|get|about"
    r"|thank|welcome|copyright|reserved|privacy|cookies?|log ?in|sign (?:in|up)|subscribe|r[e\u00e9]sum[e\u00e9]s?|cv"
    r"|speak|talk|exploring|imagine|empowering"
    r"|testimonials?|says?|said|apply|submit|upload|contact us|search jobs|all jobs|job alerts?|reports? to"
    r"|responsible|required|degree|must|should|including|years? of|\d\+? ?years?)\b",
    re.IGNORECASE,
)
# Headings above a list, bits of sentences, and the names of companies and people.
_NOT_A_TITLE = re.compile(
    r"\b(?i:opportunities|openings|positions|vacancies|careers|jobs|certification|blog)$|^(?i:home\W+)?(?i:careers?)\b"
    r"|; [a-z]|\(?\b\d{3}\)?[ .-]\d{3}[ .-]\d{4}\b|\b(?i:certification) \(|\b(?i:tech) (?i:services|solutions|field)\b"
    r"|^(?i:contact)\s*:|^(?:Counsel|Mentor|Assist|Provide|Manage|Develop|Coordinate|Collaborate|Maintain|Ensure|Perform"
    r"|Prepare|Advise|Represent|Handle|Conduct|Oversee|Supervise|Deliver) (?:and )?[a-z]"
)
_FIRST_NAMES = (
    "James John Robert Michael William David Richard Joseph Thomas Charles Daniel Matthew Anthony Mark Paul Steven Andrew"
    " Kevin Brian George Edward Ryan Jason Jeff Scott Eric Adam Ben Chris Tim Tom Mike Mary Maria Patricia Jennifer Linda"
    " Elizabeth Barbara Susan Jessica Sarah Karen Lisa Nancy Emily Ashley Kim Kelly Laura Megan Rachel Anna Amy Amanda"
)
_PERSON = re.compile(  # Maria Cook is a person, but a line cook is not
    rf"^(?:{'|'.join(_FIRST_NAMES.split())}) (?:Baker|Butcher|Carpenter|Cook|Painter|Porter|Coach|Driver|Potter)$"
)
_LABEL = re.compile(
    r"^(?:(?:job|position|role)(?: title| role| name)?|title|opening|vacancy)\s*(?::\s*|-\s+)", re.IGNORECASE
)
_BUTTON_AFTER = re.compile(
    r"\s+(?:apply(?: now| here)?|(?:view|see) (?:job|details)|(?:learn|read) more)$", re.IGNORECASE
)
_NUMBER = re.compile(r"^(?:\d{1,2}[.)]|[-\u2022\u2013\u2014*>\u00bb\u203a])\s*")
_DAY_FIRST = re.compile(rf"^(?:{WRITTEN_DAY.pattern.replace('?P<', '?P<_')})\s*[:|\u2013\u2014-]\s*")
_BADGE = re.compile(r"\s*\b(?:new|featured|urgent|hot)\b!?$", re.IGNORECASE)

STATES = dict(
    pair.split("=")
    for pair in (
        "AL=Alabama AK=Alaska AZ=Arizona AR=Arkansas CA=California CO=Colorado CT=Connecticut DE=Delaware FL=Florida "
        "GA=Georgia HI=Hawaii ID=Idaho IL=Illinois IN=Indiana IA=Iowa KS=Kansas KY=Kentucky LA=Louisiana ME=Maine "
        "MD=Maryland MA=Massachusetts MI=Michigan MN=Minnesota MS=Mississippi MO=Missouri MT=Montana NE=Nebraska "
        "NV=Nevada NH=New_Hampshire NJ=New_Jersey NM=New_Mexico NY=New_York NC=North_Carolina ND=North_Dakota OH=Ohio "
        "OK=Oklahoma OR=Oregon PA=Pennsylvania RI=Rhode_Island SC=South_Carolina SD=South_Dakota TN=Tennessee "
        "TX=Texas UT=Utah VT=Vermont VA=Virginia WA=Washington WV=West_Virginia WI=Wisconsin WY=Wyoming "
        "DC=District_of_Columbia"
    ).split()
)
_STATE = "|".join([*STATES, *(name.replace("_", " ") for name in STATES.values()), "USA", "United States"])
_CITY = r"[A-Z][\w.'-]*(?: [A-Z][\w.'-]*){0,3}"
# Without a comma it needs a ZIP code, because "Job ID" is not a place in Idaho.
PLACE = re.compile(
    rf"\b{_CITY}(?:, ?(?:{_STATE})\b| (?:{_STATE})(?= \d{{5}}\b))(?:,? \d{{5}})?(?:,? (?:USA?|United States)\b)?"
)
_PLACE_AT_END = re.compile(rf", ({_CITY} (?:{'|'.join(STATES)}))$")  # ", Austin TX"
MODE = re.compile(r"\b(?:remote|hybrid|on-?site)\b", re.IGNORECASE)

# What often follows a title on the same line.
_REST = re.compile(
    rf"\s*[,|(\u2013\u2014-]*\s*(?:{WRITTEN_DAY.pattern.replace('?P<', '?P<_')}"
    r"|\b(?:job|req(?:uisition)?|position|posting) ?(?:id|code|no|number|#)\b.*|\bposted\b.*|\blocations?\s*:.*"
    r"|\((?:multiple|several|many|\d+) (?:openings|positions|roles|vacancies)\).*"
    r"|\((?:remote|hybrid|on-?site)\).*|[|\u2013\u2014-]\s*(?:remote|hybrid|on-?site)\b.*)",
    re.IGNORECASE,
)


def split_title(text: str) -> tuple[str, str]:
    """Return the job title in a short text, and what else it says. ("", "") when it has no title."""
    text = clean(text)
    if day := _DAY_FIRST.match(text):  # 7/6/2026 - Software Developer
        title, rest = split_title(text[day.end() :])
        return title, f"{day[0]} {rest}".strip()
    text = _NUMBER.sub("", text)
    label = _LABEL.match(text)
    text = _BUTTON_AFTER.sub("", text[label.end() if label else 0 :])
    text = _BADGE.sub("", text).strip(" :|,-\u2013\u2014\u2022\u00b7")
    if not 2 <= len(text) <= 160:
        return "", ""
    if label and can_be_title(text) and not (_REST.search(text) or PLACE.search(text) or is_title(text)):
        return text, ""
    if " | " in text or "|" in text:
        parts = [part.strip() for part in text.split("|") if part.strip()]
        titles = [part for part in parts if is_title(part)]
        if titles:
            return titles[0], ", ".join(part for part in parts if part != titles[0])
    rest = _REST.search(text)
    if rest and rest.start() > 3 and is_title(text[: rest.start()].strip(" ,-|(")):
        return text[: rest.start()].strip(" ,-|("), text[rest.start() :].strip(" ,-|()")
    if place := PLACE.search(text) or _PLACE_AT_END.search(text):
        before = text[: place.start()].strip(" ,-|(\u2013\u2014")
        if is_title(before):
            return before, text[place.start() :].strip(" ,()")
    return (text, "") if is_title(text) else ("", "")


def can_be_title(text: str) -> bool:
    """For words that stand where the other jobs have their titles, such as "AWS L2" or "Data Analytics"."""
    return (
        3 <= len(text) <= 80
        and len(text.split()) <= 12
        and not re.search(r"[@$?!:.]$|@|https?:|\(\d[\d,.]*\+?\)$", text)
        and not _NOT_IN_A_TITLE.search(text)
        and not _NOT_A_TITLE.search(text)
        and not WRITTEN_DAY.search(text)
        and not PLACE.fullmatch(text)
    )


def is_title(text: str) -> bool:
    words = text.split()
    if not 1 <= len(words) <= 14 or len(text) > 110:
        return False
    if len(words) == 1 and text.lower().rstrip("s") in _VAGUE:
        return False
    if re.search(r"[@$?!]|https?:|\(\d[\d,.]*\+?\)$|\.\s+[A-Z][a-z]+ [a-z]+ ", text) or text.count(",") > 3:
        return False
    if text.endswith(".") and len(words) > 4 or _NOT_A_TITLE.search(text) or _PERSON.match(text):
        return False
    # "us" but not "US", and "an engineer" but not "engenheiro(a)" or "A&P mechanic"
    if re.search(r"\bus\b|(?<![(/])\ban?\b(?![)/&])", text) or _NOT_IN_A_TITLE.search(text):
        return False
    return bool(_WORKER.search(text)) and not WRITTEN_DAY.search(text)
