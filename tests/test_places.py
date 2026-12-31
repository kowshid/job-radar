"""Which jobs are in the US."""

import pytest

from jobradar.models import Job, Newest
from jobradar.places import in_the_us, is_abroad, names_a_place_abroad

IN_THE_US = """
Austin, TX | Austin, TX 78701 | Austin TX | TX-Austin | TX - Austin | US-TX-Austin | USA TX Austin | United States
US - National | Remote, US | Remote (US) | Michigan | Grand Rapids, Michigan | Grand Rapids, MI, USA | Remote - Michigan
Collegeville, PA 19426, USA | New York, NY, US +1 more\u2026 | Atlanta, US +5 more\u2026 | Washington, DC | Washington DC | Washington, D.C.
Dallas/Fort Worth, TX | New England | San Juan, PR | Puerto Rico | Hill Air Force Base, UT, US | Newark, DE | Denver, CO
East Point, Georgia | Paris, Texas | Lebanon, PA | Peru, IN | Mexico, MO | Santa Fe, New Mexico | Ontario, CA | Vernon, CA
Little Canada, MN | Jersey City, NJ | Indianapolis, IN | Boise, ID | Chicago, IL | Dover, DE | Richmond, CA | London, KY
Toronto, Canada; Austin, TX | United States or Canada | Berlin, Germany; Remote, US | NJ, TX
"""
NOT_CLEAR = """
Remote | Hybrid | On-site | Multiple Locations | 3 Locations | Grand Rapids | Main Campus | Birtley, Dur | Corporate Office
Milan | Dublin | Holland | Jersey City | South Jordan | Mount Lebanon | North America | Field based | Lake Zurich | IT | HR
Building 5, IT | Warren | Troy | Plymouth | Butterworth Hospital | 25 Michigan St NE | Georgia
"""
ABROAD = """
Hyderabad, Telang\u0101na, India | Krakow, Lesser Poland, Poland | Germany | Remote, Germany | Remote - Germany | Germany (Remote)
Uppsala, SE | Barueri, BR | Araraquara, BR | Bogota, CO | Casablanca, MA | Mississauga, CA | Bangalore, IN +1 more\u2026 | Lisboa, PT
Toronto, ON | Toronto, Ontario, CA | Toronto, ON, CAN | CA-ON-Toronto | Prince George, British Columbia | Winnipeg, Manitoba
Vadodara | Bengaluru | Pune | London | London, GB | London, UK | London, England | Charmes, France | BUCHAREST, Romania; Romania
Czech Republic | Estonia | Tel Aviv-Yafo, Tel Aviv District, Israel | Shanghai, Shanghai, China | EMEA | Remote, EMEA
IN - Bangalore | IND-Pune | MEX - Monterrey | Canada | Toronto Canada | Cambridge, Ontario (CLS0064) | Walldorf, DE | Berlin, DE
S\u00e3o Paulo, S\u00e3o Paulo, Brazil | Brno, Jihomoravsk\u00fd kraj, Czechia | Delta, British Columbia | Vancouver, BC, CA | Mexico City
"""


def places(text):
    return [place.strip() for line in text.split("\n") for place in line.split(" | ") if place.strip()]


@pytest.mark.parametrize("place", ["", *places(IN_THE_US), *places(NOT_CLEAR)])
def test_these_jobs_stay(place):
    assert not is_abroad(place)


@pytest.mark.parametrize("place", places(ABROAD))
def test_these_jobs_are_abroad(place):
    assert is_abroad(place)


def test_lines_on_a_page_that_are_no_places():
    lines = "Team - BI | Level: SR | Reports to, DE | Perm | Butterworth | Hub | Sale | Shift, IT | 16 MB | Power BI - Reporting"
    assert not [line for line in lines.split(" | ") if names_a_place_abroad(line)]
    lines = "Dublin, IE | Bengaluru, KA, IND | Remote, Poland | Winnipeg, MB | Munich | Sydney, NSW, AUS"
    assert [line for line in lines.split(" | ") if not names_a_place_abroad(line)] == []


def test_a_site_that_ends_with_the_country_means_countries():
    def kept(*all_places):
        return [job.place for job in in_the_us([Job(str(n), "SRE", "", place) for n, place in enumerate(all_places)])]

    assert kept("Boston, MA", "MA") == ["Boston, MA", "MA"]
    assert kept("Atlanta, GA, US", "MA", "Denver, CO", "") == ["Atlanta, GA, US", "Denver, CO", ""]


def test_the_number_of_open_jobs_stays_known():
    jobs = in_the_us(Newest([Job("1", "SRE", "", "Pune, India"), Job("2", "SRE", "", "Troy, MI")], 500))
    assert ([job.id for job in jobs], jobs.total) == (["2"], 500)
