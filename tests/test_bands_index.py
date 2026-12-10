"""The /bands/ directory (public.bands_index, services/bands.band_directory)."""

import pytest

from diytracker.models import BandProfile, db
from diytracker.services import bands
from diytracker.services.acts import set_origin
from diytracker.services.cache import bust_cache
from diytracker.services.transaction import unit_of_work


@pytest.fixture
def scene(app, make_event, make_venue):
    """Three local bands and one from abroad.

    Vorax: Zürich, punk, a show in 5 days. Glut: Bern, metal, a show in
    20 days. Asche: Zürich, two past shows only. Madball: US, no page.
    """
    zh = make_venue(name="Kasheme", city="Zürich", canton="ZH")
    be = make_venue(name="Reitschule", city="Bern", plz="3011", canton="BE")
    make_event(acts="Vorax, Madball", venue=zh, genre="Punk", days_from_now=5)
    make_event(acts="Glut", venue=be, genre="Metal", days_from_now=20)
    make_event(acts="Asche", venue=zh, genre="Punk", days_from_now=-40)
    make_event(acts="Asche", venue=zh, genre="Punk", days_from_now=-80)
    with unit_of_work():
        set_origin("vorax", "local", "research", name="Vorax", place="Zürich")
        set_origin("glut", "local", "research", name="Glut", place="Bern")
        set_origin("asche", "local", "research", name="Asche", place="Zürich")
        set_origin("madball", "foreign", "research", name="Madball", place="US")
    bust_cache()


def _names(html):
    return [name for name in ("Vorax", "Glut", "Asche", "Madball") if name in html]


class TestDirectory:
    def test_local_band_pages_only_upcoming_first(self, scene):
        entries = bands.band_directory()
        assert [e["slug"] for e in entries] == ["vorax", "glut", "asche"]
        vorax, glut, asche = entries
        assert vorax["upcoming"] == 1 and vorax["cantons"] == ["zuerich"]
        assert vorax["genres"] == [("punk", "Punk")]
        assert glut["cantons"] == ["bern"]
        assert asche["next_date"] is None and asche["shows"] == 2

    def test_logo_from_profile(self, scene):
        with unit_of_work():
            db.session.add(
                BandProfile(
                    act_id=bands.act_for("glut").id, logo="static/uploads/g.png"
                )
            )
        bust_cache()
        entries = {e["slug"]: e for e in bands.band_directory()}
        assert entries["glut"]["logo"] == "static/uploads/g.png"
        assert entries["vorax"]["logo"] is None


class TestPage:
    def test_lists_bands_in_order(self, client, scene):
        html = client.get("/bands/").data.decode()
        assert _names(html) == ["Vorax", "Glut", "Asche"]
        assert html.index("Vorax") < html.index("Glut") < html.index("Asche")
        assert 'href="/bands/vorax/"' in html

    def test_canton_filter(self, client, scene):
        html = client.get("/bands/?canton=bern").data.decode()
        assert 'href="/bands/glut/"' in html
        assert 'href="/bands/vorax/"' not in html
        assert 'href="/bands/asche/"' not in html

    def test_genre_filter(self, client, scene):
        html = client.get("/bands/?genre=punk").data.decode()
        assert 'href="/bands/vorax/"' in html and 'href="/bands/asche/"' in html
        assert 'href="/bands/glut/"' not in html

    def test_unknown_filter_is_404(self, client, scene):
        assert client.get("/bands/?canton=atlantis").status_code == 404
        assert client.get("/bands/?genre=polka-step").status_code == 404

    def test_filtered_canonical_is_unfiltered(self, client, scene):
        html = client.get("/bands/?canton=bern").data.decode()
        assert 'rel="canonical" href="http://localhost/bands/"' in html

    @pytest.mark.parametrize("prefix", ["/en", "/fr", "/it"])
    def test_localized(self, client, scene, prefix):
        resp = client.get(f"{prefix}/bands/")
        assert resp.status_code == 200
        assert f'href="{prefix}/bands/vorax/"' in resp.data.decode()

    def test_logo_shown(self, client, scene):
        with unit_of_work():
            db.session.add(
                BandProfile(
                    act_id=bands.act_for("vorax").id, logo="static/uploads/v.png"
                )
            )
        bust_cache()
        assert 'src="/static/uploads/v.png"' in client.get("/bands/").data.decode()

    def test_empty_filter_result(self, client, scene):
        html = client.get("/en/bands/?canton=bern&genre=punk").data.decode()
        assert "No bands match these filters." in html


class TestLinks:
    def test_nav_links_to_directory(self, client, scene):
        assert 'href="/bands/"' in client.get("/").data.decode()

    def test_band_page_links_back_to_directory(self, client, scene):
        html = client.get("/en/bands/vorax/").data.decode()
        assert 'href="/en/bands/"' in html
        assert "Back to calendar" in html

    def test_sitemap(self, client, scene):
        assert "/bands/</loc>" in client.get("/sitemap.xml").data.decode()
