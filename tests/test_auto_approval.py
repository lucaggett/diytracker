"""services/auto_approval.py: every gate, the lists, the trial and the switch.

The band names are invented; keep it that way, also for the blocklist cases.
"""

from datetime import date, time, timedelta

import pytest

from diytracker.models import ActionLog, Event, ScrapedEvent, ScreenedName, db
from diytracker.services import auto_approval as aa
from diytracker.services import queue_approval as qa
from diytracker.services.acts import set_origin
from diytracker.services.cache import cache
from diytracker.services.transaction import unit_of_work


@pytest.fixture
def scene(app, make_venue, make_event):
    """A small venue with approved punk shows by two local bands."""
    venue = make_venue(name="Kellerloch", city="Aarau", plz="5000", canton="AG")
    for i in range(4):
        make_event(
            name=f"Kellerloch Nacht {i}",
            venue=venue,
            days_from_now=-30 - i,
            acts="Rostige Nägel, Möwen",
        )
    for slug, name in (("rostige-naegel", "Rostige Nägel"), ("moewen", "Möwen")):
        set_origin(slug, "local", "admin", name=name)
    db.session.commit()
    cache.clear()
    return venue


@pytest.fixture
def staged(scene):
    def _make(**kw):
        values = {
            "source": "kellerloch",
            "source_id": str(ScrapedEvent.query.count() + 1),
            "title": "Rostige Nägel, Möwen",
            "performers": "Rostige Nägel, Möwen",
            "styles": "Punk",
            "start_date": date.today() + timedelta(days=20),
            "doors_open": time(20, 0),
            "venue_name": "Kellerloch",
            "city": "Aarau",
            "postal_code": "5000",
            "region": "AG",
        }
        values.update(kw)
        rec = ScrapedEvent(**values)
        db.session.add(rec)
        db.session.commit()
        return rec

    return _make


@pytest.fixture
def check(app):
    def _check(rec):
        verdict = aa.Screener().check(rec)
        return verdict.outcome, {code for code, _text in verdict.reasons}

    return _check


def _list(kind, name, verdict):
    with unit_of_work():
        return aa.list_name(kind, name, verdict, "test")


class TestGates:
    def test_a_known_local_show_qualifies(self, staged, check):
        assert check(staged()) == ("approve", {"ok"})

    @pytest.mark.parametrize(
        ("change", "code"),
        [
            ({"styles": None}, "genre"),
            ({"styles": "Schlager"}, "genre"),
            ({"venue_name": "Neue Halle"}, "venue_rate"),
            ({"event_status": "https://schema.org/EventCancelled"}, "status"),
            ({"start_date": date.today() - timedelta(days=1)}, "date"),
            ({"start_date": date.today() + timedelta(days=900)}, "date"),
            ({"performers": "Möwen, Unbekannte Kapelle"}, "unknown"),
            ({"title": "Möwen + Unbekannte Kapelle"}, "unknown"),
            # What split_lineup() drops or reads as a description must not
            # slip through unchecked.
            ({"performers": "Möwen\nSpecial Guest: Geheimtipp"}, "unread"),
            ({"performers": "Möwen / Geheimtipp"}, "unread"),
            ({"performers": "Möwen (feat. Geheimtipp)"}, "unread"),
            # A band only named in the title, next to a known line-up.
            ({"title": "Geheimtipp Plattentaufe"}, "unknown"),
        ],
    )
    def test_anything_doubtful_is_held(self, staged, check, change, code):
        outcome, codes = check(staged(**change))
        # Only an unchecked name is missing: flagged. Never approved.
        assert outcome == ("flag" if codes == {"unknown"} else "hold")
        assert code in codes

    def test_descriptions_of_known_bands_are_readable(self, staged, check):
        rec = staged(
            title="Möwen (CH) – Kellerloch, Aarau – 01.02.2027",
            performers="Möwen (CH) / Punk",
        )
        assert check(rec)[0] == "approve"

    def test_no_local_band_is_held(self, staged, check):
        set_origin("moewen", "foreign", "admin")
        db.session.commit()
        cache.clear()
        assert check(staged(title="Möwen", performers="Möwen"))[1] == {"no_local"}

    def test_a_show_already_on_the_calendar_is_held(
        self, staged, check, make_event, make_venue
    ):
        other = make_venue(name="Anderswo", city="Bern", plz="3000", canton="BE")
        make_event(name="Ganz anderer Titel", venue=other, days_from_now=20)
        assert check(staged())[0] == "approve"
        make_event(
            name="Noch ein Titel", venue=other, days_from_now=20, acts="Möwen, X"
        )
        assert check(staged())[1] == {"duplicate"}


class TestLists:
    @pytest.mark.parametrize(
        ("kind", "name", "change"),
        [
            ("band", "MOWEN", {}),
            ("band", "Möwen", {"performers": "X", "description": "mit Möwen"}),
            ("venue", "Kellerloch", {}),
            ("organizer", "Krach AG", {"organizer": "Krach AG Zürich"}),
        ],
    )
    def test_a_blocked_name_always_stops_a_show(
        self, staged, check, kind, name, change
    ):
        _list(kind, name, ScreenedName.BLOCKED)
        assert check(staged(**change)) == ("blocked", {"blocked"})

    def test_a_blocked_name_only_matches_whole_words(self, staged, check):
        _list("band", "Möw", ScreenedName.BLOCKED)
        assert check(staged())[0] == "approve"

    def test_clearing_every_name_lets_the_show_through(self, staged, check):
        rec = staged(title="Möwen, Neue Band", performers="Möwen, Neue Band")
        verdict = aa.Screener().check(rec)
        assert verdict.only_names_missing
        assert [item["name"] for item in verdict.unknown] == ["Neue Band"]
        with unit_of_work():
            aa.clear_name("Neue Band", "foreign", "test")
        assert check(rec)[0] == "approve"

    def test_a_cleared_title_covers_the_next_edition(self, staged, check):
        rec = staged(title="Lärmfestival 3", performers="Möwen")
        assert check(rec)[1] == {"unknown"}
        with unit_of_work():
            aa.clear_name("Lärmfestival 3", "not_a_band", "test", is_title=True)
        assert check(rec)[0] == "approve"
        later = date.today() + timedelta(days=50)
        rec = staged(title="Lärmfestival 4", performers="Möwen", start_date=later)
        assert check(rec)[0] == "approve"

    def test_a_blocked_band_cannot_be_cleared_by_the_quick_button(self, app):
        _list("band", "Neue Band", ScreenedName.BLOCKED)
        with unit_of_work():
            assert aa.clear_name("Neue Band", "local", "test") is None
        assert ScreenedName.query.one().verdict == ScreenedName.BLOCKED

    def test_a_large_house_needs_half_local_bands(self, staged, check):
        _list("venue", "KELLERLOCH", ScreenedName.LARGE)
        with unit_of_work():
            aa.clear_name("Fern", "foreign", "test")
            aa.clear_name("Weit Weg", "foreign", "test")
        assert check(staged(title="Möwen, Fern", performers="Möwen, Fern"))[0] == (
            "approve"
        )
        day = date.today() + timedelta(days=40)
        line = "Möwen, Fern, Weit Weg"
        rec = staged(title=line, performers=line, start_date=day)
        assert check(rec)[1] == {"few_local"}

    def test_capacity_alone_makes_a_house_large(self, staged, scene):
        from diytracker.models import VenueProfile

        db.session.add(VenueProfile(venue_id=scene.id, capacity=600))
        db.session.commit()
        assert aa.Screener()._is_large(staged())


class TestModes:
    def test_the_default_is_a_trial_that_publishes_nothing(self, app, staged):
        staged()
        before = Event.query.count()
        assert aa.mode() == aa.TRIAL
        assert aa.publish_approved() == 0
        assert Event.query.count() == before

    def test_on_publishes_what_qualifies_and_nothing_else(self, app, staged):
        app.config["AUTO_APPROVE"] = "on"
        try:
            yes = staged()
            no = staged(
                title="Unbekannt",
                performers="Unbekannt",
                start_date=date.today() + timedelta(days=30),
            )
            assert aa.publish_approved() == 1
            assert aa.publish_approved() == 0
        finally:
            app.config["AUTO_APPROVE"] = "trial"
        assert (yes.status, yes.auto_verdict) == ("published", "published")
        assert (no.status, no.auto_verdict) == ("pending", None)
        event = db.session.get(Event, yes.approved_event_id)
        assert event.submitter_id is None
        entry = ActionLog.query.filter_by(action="queue.approve").one()
        assert entry.actor == aa.ACTOR

    def test_the_trial_is_compared_with_the_admins_decisions(self, staged, admin):
        first = staged()
        with unit_of_work():
            qa.approve(first, qa.ApprovalValues.from_staged(first), admin)
        day = date.today() + timedelta(days=30)
        second = staged(title="Unbekannt", performers="Unbekannt", start_date=day)
        with unit_of_work():
            qa.reject(second, admin)
        summary = aa.trial_summary()
        assert summary["approve"] == {"published": 1, "rejected": 0}
        assert summary["flag"] == {"published": 0, "rejected": 1}


class TestPages:
    def test_queue_shows_the_verdict(self, client, login, admin, staged):
        login(admin)
        staged()
        _list("band", "Geheimtipp", ScreenedName.BLOCKED)
        staged(
            title="Geheimtipp",
            performers="Geheimtipp",
            start_date=date.today() + timedelta(days=25),
        )
        staged(
            title="Möwen, Neue Band",
            performers="Möwen, Neue Band",
            start_date=date.today() + timedelta(days=30),
        )
        html = client.get("/queue").get_data(as_text=True)
        assert "Fits, but check the bands:</span> Neue Band" in html
        assert "Would be approved automatically" in html
        assert "On the blocklist: Geheimtipp" in html

    def test_band_check_from_the_page(self, client, login, admin, staged):
        login(admin)
        rec = staged(title="Möwen, Neue Band", performers="Möwen, Neue Band")
        html = client.get("/admin/auto-approval").get_data(as_text=True)
        assert 'value="Neue Band"' in html
        client.post(
            "/admin/auto-approval/names",
            data={"name": "Neue Band", "kind": "band", "decision": "local"},
        )
        assert aa.Screener().check(rec).outcome == "approve"

    def test_block_and_remove(self, client, login, admin):
        login(admin)
        data = {"name": "Krach AG", "kind": "organizer", "decision": "blocked"}
        client.post("/admin/auto-approval/names", data=data | {"note": "why"})
        row = ScreenedName.query.one()
        assert (row.kind, row.verdict, row.note) == ("organizer", "blocked", "why")
        client.post(f"/admin/auto-approval/names/{row.id}/remove")
        assert ScreenedName.query.count() == 0

    def test_a_bad_decision_is_refused(self, client, login, admin):
        login(admin)
        data = {"name": "X1", "kind": "band", "decision": "nonsense"}
        assert client.post("/admin/auto-approval/names", data=data).status_code == 400

    def test_submitters_have_no_access(self, client, login, make_user):
        login(make_user())
        assert client.get("/admin/auto-approval").status_code != 200
