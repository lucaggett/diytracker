"""The /venues/ directory, the per-venue calendar feed and the history on
venue pages (services/venue_pages.py)."""

import pytest

from diytracker.models import Act, db
from diytracker.services.cache import bust_cache
from diytracker.services.redirects import record_redirect
from diytracker.services.venue_pages import venue_directory


@pytest.fixture
def scene(make_venue, make_event):
    """Kiff: AG, metal, a show in 20 days. Horst: TG, punk, one in 5 days.
    Sedel: LU, two past punk shows. Grotte: LU, one past show. Plus a venue
    without shows, one whose only show was cancelled, and the placeholder.
    """
    venues = {
        name: make_venue(name=name, city=city, canton=canton)
        for name, city, canton in (
            ("Grotte", "Luzern", "LU"),
            ("Sedel", "Luzern", "LU"),
            ("Kiff", "Aarau", "AG"),
            ("Horst", "Kreuzlingen", "TG"),
            ("Empty", "Bern", "BE"),
            ("Calledoff", "Bern", "BE"),
            ("Unknown venue", "Bern", "BE"),
        )
    }
    make_event(venue=venues["Kiff"], genre="Metal", days_from_now=20)
    make_event(venue=venues["Horst"], genre="Punk", days_from_now=5)
    for days in (-40, -80):
        make_event(venue=venues["Sedel"], genre="Punk", days_from_now=days)
    make_event(venue=venues["Grotte"], genre="Metal", days_from_now=-3)
    make_event(venue=venues["Calledoff"], days_from_now=-3, status="cancelled")
    make_event(venue=venues["Unknown venue"], days_from_now=3)
    bust_cache()
    return venues


class TestDirectory:
    def test_order_and_who_is_listed(self, scene):
        entries = venue_directory()
        assert [e["name"] for e in entries] == ["Horst", "Kiff", "Sedel", "Grotte"]
        horst, _kiff, sedel, _grotte = entries
        assert horst["upcoming"] == 1
        assert horst["canton"] == "thurgau"
        assert horst["genres"] == [("punk", "Punk")]
        assert sedel["next_date"] is None
        assert sedel["shows"] == 2


class TestPage:
    def test_sections(self, client, scene):
        html = client.get("/en/venues/").data.decode()
        coming, quiet = html.split("Nothing announced right now")
        assert f'href="/en/venues/{scene["Horst"].id}/"' in coming
        assert f'href="/en/venues/{scene["Sedel"].id}/"' in quiet
        assert f'href="/en/venues/{scene["Sedel"].id}/"' not in coming
        assert f"/venues/{scene['Empty'].id}/" not in html

    @pytest.mark.parametrize(
        ("query", "expected"),
        [
            ("canton=luzern", {"Sedel", "Grotte"}),
            ("genre=punk", {"Horst", "Sedel"}),
            ("canton=luzern&genre=punk", {"Sedel"}),
            ("canton=aargau&genre=punk", set()),
        ],
    )
    def test_filters(self, client, scene, query, expected):
        html = client.get(f"/en/venues/?{query}").data.decode()
        shown = {n for n, v in scene.items() if f'href="/en/venues/{v.id}/"' in html}
        assert shown == expected
        assert ("No venues match" in html) == (not expected)

    @pytest.mark.parametrize("query", ["canton=atlantis", "genre=polka-step"])
    def test_unknown_filter_is_404(self, client, scene, query):
        assert client.get(f"/venues/?{query}").status_code == 404

    def test_linked_from_nav_map_sitemap_and_llms(self, client, scene):
        assert 'href="/venues/"' in client.get("/").data.decode()
        assert client.get("/map").data.decode().count('href="/venues/"') == 2
        for path in ("/sitemap.xml", "/llms.txt"):
            assert "http://localhost/venues/" in client.get(path).data.decode()


class TestFeed:
    def test_only_this_venue(self, client, make_venue, make_event):
        here, there = make_venue(name="Here"), make_venue(name="There")
        make_event(name="Show Here", venue=here)
        make_event(name="Show There", venue=there)
        # Both, in turn: the cache key has to tell the feeds apart.
        for venue, own, other in (
            (here, "Show Here", "Show There"),
            (there, "Show There", "Show Here"),
        ):
            body = client.get(f"/calendar.ics?venue={venue.id}").data.decode()
            assert own in body
            assert other not in body

    def test_merged_venue_keeps_its_feed(self, client, make_venue, make_event):
        venue = make_venue()
        make_event(name="Still On", venue=venue)
        record_redirect("venue", 9999, venue.id)
        db.session.commit()
        assert "Still On" in client.get("/calendar.ics?venue=9999").data.decode()

    @pytest.mark.parametrize("value", ["12345", "kiff"])
    def test_unknown_venue_is_404(self, client, make_event, value):
        make_event()
        assert client.get(f"/calendar.ics?venue={value}").status_code == 404


class TestVenuePage:
    def test_history_by_year_genres_and_regulars(self, client, make_venue, make_event):
        db.session.add(Act(slug="vorax", name="Vorax", origin="local", source="admin"))
        db.session.commit()
        venue = make_venue()
        for days in (-400, -800):
            make_event(
                name=f"Show {-days}", venue=venue, days_from_now=days, acts="Vorax"
            )
        html = client.get(f"/en/venues/{venue.id}/").data.decode()
        assert html.count('<details class="mb-3"') == 2
        assert html.count('<details class="mb-3" open>') == 1
        assert html.index("Show 400") < html.index("Show 800")
        assert "(2×)" in html
        assert f"/calendar.ics?venue={venue.id}" in html
        assert 'href="/en/venues/"' in html
