"""Band pages for local acts (services/acts.py, /bands/<slug>/)."""

import json
import re

import pytest

from diytracker.models import Act, ActionLog, db
from diytracker.services.acts import (
    act_directory,
    classify_from_tags,
    classify_unrowed_from_tags,
    set_origin,
    split_lineup,
)
from diytracker.services.cache import bust_cache
from diytracker.services.transaction import unit_of_work


def _names(raw, event_name=None):
    return [name for name, _tags in split_lineup(raw, event_name)]


class TestSplitLineup:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Morbyda (DE) / Blackened Speed Metal", ["Morbyda"]),
            ("MADBALL [US] + Guests", ["MADBALL"]),
            ("PISSE [SYNTH PUNK, DE] - LE REZ-USINE x BONGO JOE", ["PISSE"]),
            (
                "FRI:\nJUGO ÜRDENS, ELOI(DJ Set)\nSA:\nTIAVO",
                ["JUGO ÜRDENS", "ELOI", "TIAVO"],
            ),
            ("- Devils Rage\n- Voice Of Ruin", ["Devils Rage", "Voice Of Ruin"]),
            ("PICTURE THIS @ Alhambra", ["PICTURE THIS"]),
            (
                "Hunted like thieves (CH) //Unified Move (CH)",
                ["Hunted like thieves", "Unified Move"],
            ),
            ("AC/DC, Rez-Usine", ["AC/DC", "Rez-Usine"]),
            ("Expellow CH, TBA, special guests", ["Expellow"]),
            ("Blaufinger x Plutopower2000", ["Blaufinger", "Plutopower2000"]),
            ("DJ Bravocado, Afterparty by Mr. Decay, ESA", ["ESA"]),
            ("FREITAG (Rock / Garage), Band A, band a", ["Band A"]),
        ],
    )
    def test_real_world_lineups(self, raw, expected):
        assert _names(raw) == expected

    def test_event_name_is_not_an_act(self):
        assert _names("Metal Monday, Vorax", event_name="Metal Monday") == ["Vorax"]

    def test_tags_stay_with_their_name(self):
        lineup = dict(split_lineup("Hunted (CH) // Madball [US]\nExpellow CH"))
        assert lineup == {"Hunted": ["CH"], "Madball": ["US"], "Expellow": ["CH"]}


class TestClassifyFromTags:
    @pytest.mark.parametrize(
        ("tags", "origin"),
        [
            (["CH"], "local"),
            (["ZH"], "local"),
            (["GRIND - ST GALLEN"], "local"),
            (["WEST SWITZERLAND HARDCORE"], "local"),
            (["KONSTANZ"], "local"),
            (["DE"], "foreign"),
            (["HARDCORE, DE"], "foreign"),
            (["BE"], "unknown"),
            (["FR"], "unknown"),
            (["CH", "DE"], "unknown"),
            ([], "unknown"),
        ],
    )
    def test_origin(self, tags, origin):
        assert classify_from_tags(tags)[0] == origin


@pytest.fixture
def local_band(app):
    def _mark(slug, name, origin="local", source="research", place="Zürich"):
        with unit_of_work():
            set_origin(slug, origin, source, name=name, place=place)
        bust_cache()

    return _mark


class TestPrecedence:
    def test_weaker_source_never_overwrites(self, app):
        with unit_of_work():
            assert set_origin("vorax", "local", "admin", name="Vorax")
            assert not set_origin("vorax", "foreign", "research", name="Vorax")
            assert not set_origin("vorax", "foreign", "tag", name="Vorax")
        assert Act.query.filter_by(slug="vorax").one().origin == "local"

    def test_stronger_source_overwrites(self, app):
        with unit_of_work():
            set_origin("vorax", "unknown", "tag", name="Vorax")
            assert set_origin("vorax", "local", "research", name="Vorax")
        assert Act.query.filter_by(slug="vorax").one().source == "research"

    def test_classify_writes_tag_rows_only_for_decided_acts(self, app, make_event):
        make_event(acts="Hunted (CH), Madball [US], Vorax")
        make_event(acts="Hunted (CH), Madball [US], Vorax")
        with unit_of_work():
            counts = classify_unrowed_from_tags()
        assert counts == {"local": 1, "foreign": 1}
        assert Act.query.filter_by(slug="vorax").first() is None


class TestBandPage:
    def test_local_band_with_upcoming_show(self, client, make_event, local_band):
        ev = make_event(acts="Vorax, Madball")
        local_band("vorax", "Vorax")
        resp = client.get("/en/bands/vorax/")
        html = resp.data.decode()
        assert resp.status_code == 200
        assert "<h1" in html and "Vorax" in html
        assert f'href="/en/events/{ev.id}/"' in html
        ld = json.loads(
            re.search(
                r'application/ld\+json"[^>]*>(.*?)</script>', html, re.DOTALL
            ).group(1)
        )
        assert ld["@type"] == "MusicGroup"
        assert ld["foundingLocation"]["name"] == "Zürich"

    def test_local_band_with_two_past_shows(self, client, make_event, local_band):
        make_event(acts="Vorax", days_from_now=-40)
        make_event(acts="VORAX (CH)", days_from_now=-10)
        local_band("vorax", "Vorax")
        resp = client.get("/bands/vorax/")
        assert resp.status_code == 200
        assert client.get("/fr/bands/vorax/").status_code == 200

    def test_local_band_with_one_past_show_has_no_page(
        self, client, make_event, local_band
    ):
        make_event(acts="Vorax", days_from_now=-40)
        local_band("vorax", "Vorax")
        assert client.get("/bands/vorax/").status_code == 404

    @pytest.mark.parametrize("origin", ["foreign", "unknown", "not_a_band"])
    def test_non_local_has_no_page(self, client, make_event, local_band, origin):
        for _ in range(3):
            make_event(acts="Madball")
        local_band("madball", "Madball", origin=origin)
        assert client.get("/bands/madball/").status_code == 404

    def test_unclassified_has_no_page(self, client, make_event):
        for _ in range(3):
            make_event(acts="Madball")
        assert client.get("/bands/madball/").status_code == 404

    def test_spelling_variants_share_one_page(self, app, make_event):
        make_event(acts="REQUIEM")
        make_event(acts="Requiem")
        make_event(acts="Requiem")
        assert act_directory()["requiem"]["name"] == "Requiem"

    def test_event_page_links_only_local_bands(self, client, make_event, local_band):
        ev = make_event(name="Doom Night", acts="Vorax, Madball")
        local_band("vorax", "Vorax")
        html = client.get(f"/en/events/{ev.id}/").data.decode()
        assert 'href="/en/bands/vorax/"' in html
        assert "/bands/madball/" not in html
        ld = json.loads(
            re.search(
                r'application/ld\+json"[^>]*>(.*?)</script>', html, re.DOTALL
            ).group(1)
        )
        urls = {p["name"]: p.get("url") for p in ld["performer"]}
        assert urls["Vorax"].endswith("/bands/vorax/")
        assert urls["Madball"] is None

    def test_sitemap_lists_band_pages(self, client, make_event, local_band):
        make_event(acts="Vorax, Madball")
        local_band("vorax", "Vorax")
        data = client.get("/sitemap.xml").data.decode()
        assert "http://localhost/bands/vorax/" in data
        assert "/bands/madball/" not in data

    def test_bands_is_reserved(self, client):
        assert client.get("/bands/").status_code == 404


class TestAdminBands:
    def test_requires_admin(self, client, make_user, login):
        login(make_user(is_admin=False))
        assert client.get("/admin/bands").status_code == 403

    def test_lists_unknowns_first(self, client, admin, login, make_event, local_band):
        make_event(acts="Vorax, Madball")
        local_band("vorax", "Vorax")
        login(admin)
        html = client.get("/admin/bands").data.decode()
        assert html.index("Madball") < html.index("Vorax")

    def test_marking_local_publishes_page(self, client, admin, login, make_event):
        make_event(acts="Madball")
        login(admin)
        resp = client.post(
            "/admin/bands",
            data={
                "slug": "madball",
                "name": "Madball",
                "origin": "local",
                "place": "Bern",
            },
        )
        assert resp.status_code == 302
        act = Act.query.filter_by(slug="madball").one()
        assert (act.origin, act.source, act.place) == ("local", "admin", "Bern")
        assert ActionLog.query.filter_by(action="act.origin").count() == 1
        assert client.get("/bands/madball/").status_code == 200


class TestCommands:
    def test_import_keeps_admin_rows(self, app, tmp_path):
        with unit_of_work():
            set_origin("vorax", "local", "admin", name="Vorax")
        path = tmp_path / "origins.csv"
        path.write_text(
            "slug,name,origin,place,evidence\n"
            "vorax,Vorax,foreign,Hamburg (DE),x\n"
            "requiem,Requiem,local,Siebnen (SZ),https://heavymetal.ch/artists/310\n",
            encoding="utf-8",
        )
        result = app.test_cli_runner().invoke(args=["acts", "import", str(path)])
        assert result.exit_code == 0, result.output
        assert Act.query.filter_by(slug="vorax").one().origin == "local"
        requiem = db.session.execute(
            db.select(Act).filter_by(slug="requiem")
        ).scalar_one()
        assert (requiem.origin, requiem.source) == ("local", "research")

    def test_import_rejects_bad_origin(self, app, tmp_path):
        path = tmp_path / "origins.csv"
        path.write_text(
            "slug,name,origin,place,evidence\nx,X,swiss,,\n", encoding="utf-8"
        )
        result = app.test_cli_runner().invoke(args=["acts", "import", str(path)])
        assert result.exit_code != 0
