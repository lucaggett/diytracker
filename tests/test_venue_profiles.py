"""Venue profiles (services/venue_profiles.py): the admin form, the public
pages, merges and deletes, and `flask venues seed`."""

import io
import json
import re

import pytest
from flask_migrate import downgrade, upgrade
from PIL import Image

from diytracker.models import (
    ActionLog,
    VenueAccessibility,
    VenueProfile,
    db,
    utcnow,
)
from diytracker.services import venue_geocode
from diytracker.services.transaction import unit_of_work
from diytracker.services.venue import delete_venue, merge_venues
from diytracker.services.venue_accessibility import (
    accessibility_problems,
    add_researched,
)
from diytracker.services.venue_profiles import profile_problems, save_profile

# Reused as a fixture: an app on an empty database, schema from migrations.
from tests.test_migrations import migration_app  # noqa: F401


@pytest.fixture
def set_profile(app):
    def _set(venue, **values):
        with unit_of_work():
            return save_profile(venue, values, "test")

    return _set


def edit(client, venue, **fields):
    data = {"name": venue.name, "city": venue.city, "plz": venue.plz, "canton": "ZH"}
    return client.post(
        f"/admin/venues/{venue.id}/edit",
        data=data | fields,
        content_type="multipart/form-data",
    )


def page(client, venue):
    return client.get(f"/en/venues/{venue.id}/").data.decode()


class TestSave:
    def test_only_changes_are_written_and_audited(self, make_venue, set_profile):
        venue = make_venue()
        assert set_profile(venue, website="", capacity=None) == {}
        assert venue.profile is None
        changes = set_profile(venue, website="https://kiff.ch", capacity=300)
        assert changes == {
            "website": (None, "https://kiff.ch"),
            "capacity": (None, 300),
        }
        assert set_profile(venue, website="https://kiff.ch") == {}
        assert set_profile(venue, capacity=None) == {"capacity": (300, None)}
        assert venue.profile.website == "https://kiff.ch"
        assert ActionLog.query.filter_by(action="venue.profile").count() == 2


class TestAdminForm:
    def test_saves_and_prefills(self, client, login, admin, make_venue):
        login(admin)
        venue = make_venue()
        response = edit(
            client, venue, website="https://kiff.ch", venue_type="club", capacity="300"
        )
        assert response.status_code == 302
        assert venue.profile.venue_type == "club"
        html = client.get(f"/admin/venues/{venue.id}/edit").data.decode()
        assert 'value="https://kiff.ch"' in html
        assert re.search(r'<option selected value="club">', html)
        # A post without the profile fields leaves the profile alone.
        edit(client, venue)
        assert venue.profile.capacity == 300

    @pytest.mark.parametrize(
        "fields",
        [
            {"website": "javascript:alert(1)"},
            {"venue_type": "castle"},
            {"capacity": "-5"},
            {"description": "x" * 1501},
        ],
    )
    def test_bad_values_are_refused(self, client, login, admin, make_venue, fields):
        login(admin)
        venue = make_venue()
        assert edit(client, venue, **fields).status_code == 200
        assert VenueProfile.query.count() == 0

    def test_picture(self, client, login, admin, make_venue, app, tmp_path):
        app.config["UPLOAD_FOLDER"] = str(tmp_path)
        login(admin)
        venue = make_venue()
        png = io.BytesIO()
        Image.new("RGB", (20, 20), "red").save(png, "PNG")
        png.seek(0)
        edit(client, venue, image=(png, "front.png"))
        stored = venue.profile.image
        assert stored.endswith(".png")
        edit(client, venue, image=(io.BytesIO(b"not an image"), "x.png"))
        assert venue.profile.image == stored
        edit(client, venue, remove_image="y")
        assert venue.profile.image is None

    def test_missing_filter(self, client, login, admin, make_venue, set_profile):
        login(admin)
        done = make_venue(name="Donehouse", coords="47.3,8.5")
        make_venue(name="Bareplace")
        set_profile(done, website="https://done.ch", status="active")
        for key in ("website", "coords", "status"):
            html = client.get(f"/admin/venues?missing={key}").data.decode()
            assert "Bareplace" in html
            assert "Donehouse" not in html
        assert "Donehouse" in client.get("/admin/venues").data.decode()


class TestPublic:
    def test_venue_page(self, client, make_venue, make_event, set_profile):
        venue = make_venue()
        make_event(venue=venue)
        assert "Good to know" not in page(client, venue)
        set_profile(
            venue,
            website="https://kiff.ch",
            link_social_1="https://www.instagram.com/kiff",
            description="Loud <b>since</b> 1991",
            venue_type="youth_centre",
            capacity=300,
            payment="cash_only",
            getting_home="Night bus at 1",
        )
        html = page(client, venue)
        for text in ("Youth centre", "300", "Cash only", "Night bus at 1", "Instagram"):
            assert text in html
        assert "Loud &lt;b&gt;since" in html
        assert "Age limit" not in html
        (ld,) = [
            data
            for raw in re.findall(r'ld\+json"[^>]*>(.*?)</script>', html, re.DOTALL)
            if (data := json.loads(raw))["@type"] == "MusicVenue"
        ]
        assert ld["sameAs"] == ["https://kiff.ch", "https://www.instagram.com/kiff"]
        assert ld["maximumAttendeeCapacity"] == 300

    def test_closed_venue(self, client, make_venue, make_event, set_profile):
        closed = make_venue(name="Shutters", coords="47.3,8.5")
        here = make_venue(name="Openhouse", coords="47.4,8.6")
        make_event(venue=closed, days_from_now=-30)
        make_event(venue=here, days_from_now=-30)
        assert "Shutters" in client.get("/en/map").data.decode()
        set_profile(closed, status="closed", status_note="Torn down in 2026.")
        html = page(client, closed)
        assert "This venue has closed." in html
        assert "Torn down in 2026." in html
        assert "Shutters" not in client.get("/en/map").data.decode()
        assert "Shutters" not in page(client, here)
        listing = client.get("/en/venues/").data.decode()
        assert "Shutters" in listing.split("No longer there")[1]
        assert "Openhouse" in listing.split("No longer there")[0]

    def test_announced_show_beats_closed(
        self, client, make_venue, make_event, set_profile
    ):
        venue = make_venue(name="Shutters", coords="47.3,8.5")
        make_event(venue=venue)
        set_profile(venue, status="closed")
        assert "No longer there" not in client.get("/en/venues/").data.decode()
        assert "Shutters" in client.get("/en/map").data.decode()


class TestMergeAndDelete:
    def test_merge_fills_blanks(self, make_venue, set_profile):
        keep, lose = make_venue(), make_venue(name="Kasheme 2")
        set_profile(keep, website="https://keep.ch", status="active")
        set_profile(
            lose,
            website="https://lose.ch",
            capacity=80,
            status="closed",
            status_note="x",
        )
        with unit_of_work():
            merge_venues(keep, [lose], "test")
        (profile,) = VenueProfile.query.all()
        assert profile.venue_id == keep.id
        assert profile.website == "https://keep.ch"
        assert profile.capacity == 80
        assert (profile.status, profile.status_note) == ("active", None)
        log = ActionLog.query.filter_by(action="venue.merge").one()
        assert "https://lose.ch" in log.detail

    def test_merge_into_venue_without_profile(self, make_venue, set_profile):
        keep, lose = make_venue(), make_venue(name="Kasheme 2")
        set_profile(lose, status="moved", status_note="to Uster")
        with unit_of_work():
            merge_venues(keep, [lose], "test")
        (profile,) = VenueProfile.query.all()
        assert profile.venue_id == keep.id
        assert (profile.status, profile.status_note) == ("moved", "to Uster")

    def test_delete(self, make_venue, set_profile):
        venue = make_venue()
        set_profile(venue, capacity=80)
        with unit_of_work():
            delete_venue(venue)
        assert VenueProfile.query.count() == 0


class TestSeed:
    @pytest.fixture
    def seed(self, app, tmp_path):
        def _run(*venues, dry_run=False):
            path = tmp_path / "venues.json"
            path.write_text(json.dumps({"venues": venues}))
            args = ["venues", "seed", str(path), *(["--dry-run"] if dry_run else [])]
            result = app.test_cli_runner().invoke(args=args)
            assert result.exit_code == 0, result.output
            return result.output

        return _run

    def test_dry_run_then_write_once(self, seed, make_venue):
        venue = make_venue()
        entry = {
            "name": "kasheme",
            "city": "Zürich",
            "profile": {"website": "https://kasheme.ch"},
        }
        assert "1 venues to fill in" in seed(entry, dry_run=True)
        assert VenueProfile.query.count() == 0
        assert "1 venues filled in" in seed(entry)
        assert venue.profile.website == "https://kasheme.ch"
        assert "0 venues filled in" in seed(entry)

    def test_fills_blanks_and_keeps_the_rest(self, seed, make_venue, set_profile):
        venue = make_venue(address=None)
        set_profile(venue, capacity=80, status="active")
        output = seed(
            {
                "name": "Kasheme",
                "city": "Zürich",
                "venue": {"address": "Neugasse 56", "plz": "9999"},
                "profile": {
                    "capacity": 120,
                    "status": "closed",
                    "status_note": "gone",
                    "age_limit": "18",
                },
            }
        )
        assert "kept capacity 80 (file: 120)" in output
        assert venue.address == "Neugasse 56"
        assert venue.plz != "9999"
        assert venue.profile.capacity == 80
        assert (venue.profile.status, venue.profile.status_note) == ("active", None)
        assert venue.profile.age_limit == "18"

    def test_bad_and_unknown_entries_are_skipped(self, seed, make_venue):
        make_venue()
        output = seed(
            {"name": "Kasheme", "city": "Zürich", "profile": {"website": "ftp://x"}},
            {"name": "Nowhere", "city": "Bern", "profile": {"capacity": 10}},
        )
        assert "not an http(s) link" in output
        assert "no such venue" in output
        assert VenueProfile.query.count() == 0

    def test_problems(self):
        assert profile_problems({"status": "closed", "capacity": 10}) == []
        assert len(profile_problems({"colour": "red", "food": "maybe"})) == 2

    def test_shipped_file_is_valid(self):
        from diytracker.paths import ROOT

        path = ROOT / "data" / "venue_profiles.json"
        entries = json.loads(path.read_text(encoding="utf-8"))["venues"]
        for entry in entries:
            assert profile_problems(entry["profile"]) == [], entry["name"]
            if "accessibility" in entry:
                problems = accessibility_problems(entry["accessibility"])
                assert problems == [], entry["name"]
            assert entry["sources"], entry["name"]
        keys = [(entry["name"], entry["city"]) for entry in entries]
        assert len(keys) == len(set(keys))


ACCESS = {
    "accessible_toilet": "yes",
    "source_url": "https://kasheme.ch/info",
    "source_checked": "2026-12-18",
}


class TestResearchedAccessibility:
    def add(self, venue):
        with unit_of_work():
            return add_researched(venue, ACCESS, "test")

    def test_page_names_the_source_until_the_venue_answers(self, client, make_venue):
        venue = make_venue()
        assert self.add(venue)
        url = f"/venues/{venue.id}/accessibility"
        html = client.get(url).data.decode()
        assert 'href="https://kasheme.ch/info"' in html
        assert "18.12.2026" in html

        with unit_of_work():
            token = venue.generate_accessibility_token()
        client.post(f"/accessibility/{token}", data={"accessible_toilet": "no"})
        assert venue.accessibility.accessible_toilet == "no"
        assert venue.accessibility.source_url is None
        assert venue.accessibility.source_checked is None
        assert "kasheme.ch/info" not in client.get(url).data.decode()

    def test_venue_answers_are_never_touched(self, make_venue):
        venue = make_venue()
        with unit_of_work():
            db.session.add(
                VenueAccessibility(
                    venue=venue, accessible_toilet="no", updated_at=utcnow()
                )
            )
        assert not self.add(venue)
        assert venue.accessibility.accessible_toilet == "no"

    def test_merge_prefers_the_venues_own_answers(self, make_venue):
        keep, lose = make_venue(), make_venue(name="Kasheme Bar")
        self.add(keep)
        with unit_of_work():
            db.session.add(
                VenueAccessibility(
                    venue=lose, accessible_toilet="no", updated_at=utcnow()
                )
            )
        with unit_of_work():
            merge_venues(keep, [lose], "test")
        rows = VenueAccessibility.query.all()
        assert [(r.venue_id, r.accessible_toilet) for r in rows] == [(keep.id, "no")]

    def test_problems(self):
        assert accessibility_problems(ACCESS) == []
        assert len(accessibility_problems({"accessible_toilet": "maybe"})) == 3
        assert accessibility_problems(ACCESS | {"colour": "red"})


def hit(street, plz="8005", city="Zürich", lat=47.38, lon=8.52):
    return {"label": f"{street} <b>{plz} {city}</b>", "lat": lat, "lon": lon}


class TestGeocode:
    @pytest.fixture
    def geocode(self, app, monkeypatch):
        def _run(*hits, args=()):
            monkeypatch.setattr(venue_geocode, "search", lambda text: list(hits))
            result = app.test_cli_runner().invoke(args=["venues", "geocode", *args])
            assert result.exit_code == 0, result.output
            return result.output

        return _run

    @pytest.mark.parametrize(
        ("address", "expected"),
        [
            ("Hauptgasse 25, 4600 Olten, CH", ("Hauptgasse", "25")),
            ("1, rue César Soulié", ("rue César Soulié", "1")),
            ("Rue de la Grotte, 3", ("Rue de la Grotte", "3")),
            ("Toni-Areal, Förrlibuckstrasse 109", ("Förrlibuckstrasse", "109")),
            ("Murtenstrasse 141A", ("Murtenstrasse", "141a")),
            ("Theaterplatz", None),
            ("4600 Olten", None),
        ],
    )
    def test_split_address(self, address, expected):
        assert venue_geocode.split_address(address) == expected

    def test_exact_match_only(self, geocode, make_venue):
        venue = make_venue(address="Neugasse 56", plz="8005", coords=None)
        assert "no exact match" in geocode(
            hit("Neugasse 5"), hit("Neugasse 56", plz="9000")
        )
        assert not venue.coords
        exact = hit("Neugasse 56")
        assert "1 of 1 venues can be placed" in geocode(exact, args=["--dry-run"])
        assert not venue.coords
        assert "1 of 1 venues placed" in geocode(exact, hit("Neugasse 57"))
        assert venue.coords == "47.38000,8.52000"
        assert "0 of 0" in geocode(exact)

    def test_bilingual_street(self, geocode, make_venue):
        venue = make_venue(address="Quai du Bas 30", city="Biel/Bienne", plz="")
        geocode(hit("Quai du Bas / Unterer Quai 30", "2503", "Biel/Bienne"))
        assert (venue.plz, venue.coords) == ("2503", "47.38000,8.52000")

    def test_without_postcode(self, geocode, make_venue):
        venue = make_venue(address="Neugasse 56", plz="", coords=None)
        both = (hit("Neugasse 56"), hit("Neugasse 56", plz="8004"))
        assert "several matches" in geocode(*both)
        geocode(hit("Neugasse 56"), hit("Neugasse 56", plz="9000", city="St. Gallen"))
        assert venue.plz == "8005"


def test_migration_goes_down_and_up(migration_app):  # noqa: F811
    upgrade()
    downgrade(revision="0012_merge_aliases")
    assert "venue_profile" not in db.inspect(db.engine).get_table_names()
    upgrade()
    assert "venue_profile" in db.inspect(db.engine).get_table_names()
