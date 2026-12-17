"""City landing pages (services/cities.py) and what venue pages show besides
their own upcoming shows (services/venue_pages.py)."""

import json
import re

import pytest

from diytracker.models import Act, db


def section(html, heading):
    """The HTML from an <h2> with *heading* up to the next <h2>."""
    for part in html.split("<h2")[1:]:
        if heading in part.split("</h2>")[0]:
            return part
    return ""


def description(html):
    return re.search(r'<meta name="description" content="([^"]*)"', html).group(1)


@pytest.fixture
def make_city(make_venue, make_event):
    """Venues and past shows in one city; returns the venues."""

    def _make(city="Winterthur", canton="ZH", venues=2, shows=5, days=-30):
        made = [
            make_venue(name=f"{city} Venue {i}", city=city, canton=canton)
            for i in range(venues)
        ]
        for i in range(shows):
            make_event(
                name=f"{city} Show {i}", venue=made[i % venues], days_from_now=days - i
            )
        return made

    return _make


class TestCityPages:
    def test_renders_past_shows_and_venues(self, client, make_city):
        venues = make_city()
        resp = client.get("/en/winterthur/")
        html = resp.data.decode()
        assert resp.status_code == 200
        assert "DIY &amp; punk concerts in Winterthur" in html
        for venue in venues:
            assert f'href="/en/venues/{venue.id}/"' in section(html, "Venues")
        assert "Winterthur Show 0" in section(html, "Past shows")
        assert 'href="/en/zuerich/"' in html
        assert "2 venues and 5 past shows" in description(html)

    def test_upcoming_show_leads_and_fills_description(
        self, client, make_city, make_event
    ):
        venues = make_city()
        make_event(name="Next Up", venue=venues[0], days_from_now=3)
        html = client.get("/en/winterthur/").data.decode()
        assert "Next Up" in html
        assert "Next Up" not in section(html, "Past shows")
        assert description(html).startswith("1 upcoming")

    @pytest.mark.parametrize(("venues", "shows"), [(1, 8), (2, 4)])
    def test_small_city_has_no_page(self, client, make_city, venues, shows):
        make_city(venues=venues, shows=shows)
        assert client.get("/winterthur/").status_code == 404

    def test_placeholder_and_empty_venues_do_not_count(
        self, client, make_venue, make_city, make_event
    ):
        make_city(venues=1, shows=5)
        make_venue(name="Never Used", city="Winterthur")
        unknown = make_venue(name="Unknown venue", city="Winterthur")
        make_event(venue=unknown, days_from_now=-3)
        assert client.get("/winterthur/").status_code == 404

    @pytest.mark.parametrize(
        ("city", "canton", "city_path", "canton_path"),
        [
            ("Zurich", "ZH", "/zurich/", "/zuerich/"),
            ("Fribourg/Freiburg", "FR", "/fribourg-freiburg/", "/fribourg/"),
        ],
    )
    def test_city_named_like_canton_stays_with_the_canton(
        self, client, make_city, city, canton, city_path, canton_path
    ):
        make_city(city=city, canton=canton)
        assert client.get(f"/en{city_path}").status_code == 404
        html = client.get(f"/en{canton_path}").data.decode()
        assert "Canton" in html
        assert not section(html, "Cities")

    def test_spellings_of_a_city_share_a_page(self, client, make_city):
        make_city(city="Biel", canton="BE", venues=1, shows=3)
        make_city(city="Bienne", canton="BE", venues=1, shows=3)
        assert client.get("/biel-bienne/").status_code == 200

    def test_same_name_in_two_cantons_is_two_cities(self, client, make_city):
        (ag, *_rest) = make_city(city="Buchs", canton="AG", shows=8)
        (sg, *_rest) = make_city(city="Buchs", canton="SG", shows=5)
        html = client.get("/en/buchs/").data.decode()
        assert f'href="/en/venues/{ag.id}/"' in html
        assert f'href="/en/venues/{sg.id}/"' not in html
        # The smaller town's venue must not link to the other one's page.
        assert (
            'href="/en/buchs/"' not in client.get(f"/en/venues/{sg.id}/").data.decode()
        )

    @pytest.mark.parametrize(
        ("path", "phrase"),
        [
            ("/biel-bienne/", "Punk-Konzerte in Biel<"),
            ("/fr/biel-bienne/", "punk à Bienne<"),
            ("/it/biel-bienne/", "punk a Bienne<"),
            ("/en/biel-bienne/", "punk concerts in Biel/Bienne<"),
        ],
    )
    def test_name_and_preposition_are_localized(self, client, make_city, path, phrase):
        # One request per test: they share an app context, which keeps the
        # first request's language.
        make_city(city="Biel/Bienne", canton="BE")
        assert phrase in client.get(path).data.decode()

    def test_listed_on_canton_page_sitemap_and_llms(self, client, make_city):
        make_city()
        canton = client.get("/en/zuerich/").data.decode()
        assert 'href="/en/winterthur/"' in section(canton, "Cities")
        for path in ("/sitemap.xml", "/llms.txt"):
            assert "http://localhost/winterthur/" in client.get(path).data.decode()

    def test_calendar_feed(self, client, make_city, make_venue, make_event):
        venues = make_city()
        make_event(name="Here", venue=venues[0])
        make_event(name="Elsewhere", venue=make_venue(city="Bern", canton="BE"))
        body = client.get("/calendar.ics?city=winterthur").data.decode()
        assert "Here" in body
        assert "Elsewhere" not in body
        assert "Elsewhere" in client.get("/calendar.ics").data.decode()
        assert client.get("/calendar.ics?city=atlantis").status_code == 404

    def test_past_event_links_to_city(self, client, make_city, make_event):
        venues = make_city()
        event = make_event(venue=venues[0], days_from_now=-5)
        html = client.get(f"/en/events/{event.id}/").data.decode()
        assert 'href="/en/winterthur/"' in html


class TestVenuePage:
    def test_past_shows_without_cancelled_ones(self, client, make_venue, make_event):
        venue = make_venue()
        make_event(name="Old Show", venue=venue, days_from_now=-10)
        make_event(name="Never Was", venue=venue, days_from_now=-9, status="cancelled")
        html = client.get(f"/en/venues/{venue.id}/").data.decode()
        assert "Old Show" in section(html, "Past shows")
        assert "Never Was" not in html
        assert "past shows: 1." in description(html)

    def test_upcoming_show_is_not_listed_as_past(self, client, make_event):
        event = make_event(name="Soon")
        html = client.get(f"/en/venues/{event.venue_id}/").data.decode()
        assert "Soon" in section(html, "Upcoming events")
        assert not section(html, "Past shows")
        assert "upcoming shows: 1, next on" in description(html)

    def test_json_ld_lists_upcoming_shows(self, client, make_venue, make_event):
        venue = make_venue()
        make_event(name="Over", venue=venue, days_from_now=-5)
        soon = make_event(name="Soon", venue=venue, status="cancelled")
        html = client.get(f"/en/venues/{venue.id}/").data.decode()
        blocks = re.findall(
            r'<script type="application/ld\+json"[^>]*>(.*?)</script>', html, re.DOTALL
        )
        (ld,) = [
            data for data in map(json.loads, blocks) if data["@type"] == "MusicVenue"
        ]
        (event,) = ld["event"]
        assert event["name"] == "Soon"
        assert event["url"].endswith(f"/events/{soon.id}/")
        assert event["eventStatus"] == "https://schema.org/EventCancelled"
        assert event["location"]["name"] == venue.name

    def test_venue_without_shows(self, client, make_venue):
        resp = client.get(f"/en/venues/{make_venue().id}/")
        assert resp.status_code == 200
        assert description(resp.data.decode()) == "Kasheme — 8001 Zürich, ZH"

    def test_local_bands_that_played(self, client, make_venue, make_event):
        for name, origin in (
            ("Homegrown", "local"),
            ("Tourists", "foreign"),
            ("Not Yet", "local"),
        ):
            slug = name.lower().replace(" ", "-")
            db.session.add(Act(slug=slug, name=name, origin=origin, source="admin"))
        db.session.commit()
        venue = make_venue()
        for days in (-20, -10):
            make_event(venue=venue, days_from_now=days, acts="Homegrown, Tourists")
        make_event(venue=venue, acts="Not Yet")
        html = client.get(f"/en/venues/{venue.id}/").data.decode()
        bands = section(html, "Local bands that played here")
        assert 'href="/en/bands/homegrown/"' in bands
        assert "Tourists" not in bands
        assert "Not Yet" not in bands

    def test_flyer_wall(self, client, make_venue, make_event):
        venue = make_venue()
        event = make_event(
            venue=venue, days_from_now=-10, flyer="static/uploads/wall.png"
        )
        html = client.get(f"/en/venues/{venue.id}/").data.decode()
        assert f'href="/en/events/{event.id}/"' in section(html, "Flyer wall")

    def test_nearby_prefers_the_city(self, client, make_venue, make_event):
        venue = make_venue(name="Here")
        for name, city in (("Same City", "Zürich"), ("Same Canton", "Uster")):
            make_event(venue=make_venue(name=name, city=city))
        make_venue(name="No Shows")
        html = client.get(f"/en/venues/{venue.id}/").data.decode()
        nearby = section(html, "More venues in Zürich")
        assert "Same City" in nearby
        assert "Same Canton" not in nearby
        assert "No Shows" not in nearby

    def test_nearby_falls_back_to_the_canton(self, client, make_venue, make_event):
        venue = make_venue(name="Alone", city="Uster")
        make_event(venue=make_venue(name="Same Canton", city="Zürich"))
        make_event(venue=make_venue(name="Far", city="Bern", canton="BE"))
        html = client.get(f"/en/venues/{venue.id}/").data.decode()
        nearby = section(html, "More venues in Zürich")
        assert "Same Canton" in nearby
        assert "Far" not in nearby
