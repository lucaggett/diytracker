"""Merged venues and deleted duplicate events keep their URLs alive with a 301
to the page that replaced them (services/redirects.py)."""

import pytest

from diytracker.models import Event, UrlRedirect, Venue, db
from diytracker.services.redirects import lookup_redirect, record_redirect
from diytracker.services.transaction import unit_of_work
from diytracker.services.venue import merge_group


class TestRecordRedirect:
    def test_lookup(self, app):
        with unit_of_work():
            record_redirect("venue", 5, 7)
        assert lookup_redirect("venue", 5) == 7
        assert lookup_redirect("event", 5) is None
        assert lookup_redirect("venue", 6) is None

    def test_chains_collapse(self, app):
        with unit_of_work():
            record_redirect("venue", 1, 2)
        with unit_of_work():
            record_redirect("venue", 2, 3)
        assert lookup_redirect("venue", 1) == 3
        assert lookup_redirect("venue", 2) == 3

    def test_rewriting_an_old_id_replaces_it(self, app):
        with unit_of_work():
            record_redirect("event", 1, 2)
        with unit_of_work():
            record_redirect("event", 1, 4)
        assert lookup_redirect("event", 1) == 4
        assert UrlRedirect.query.filter_by(kind="event", old_id=1).count() == 1

    def test_no_loop_when_target_was_redirected(self, app):
        # 2 was merged into 1 earlier; now 1 goes into 2 (a reused ID).
        with unit_of_work():
            record_redirect("venue", 2, 1)
        with unit_of_work():
            record_redirect("venue", 1, 2)
        assert lookup_redirect("venue", 1) == 2
        assert lookup_redirect("venue", 2) is None

    def test_rejects_unknown_kind(self, app):
        with pytest.raises(ValueError, match="unknown redirect kind"):
            record_redirect("label", 1, 2)

    def test_rejects_self_redirect(self, app):
        with pytest.raises(ValueError, match="itself"):
            record_redirect("venue", 3, 3)


class TestVenueRedirects:
    def test_merged_venue_301s_to_survivor(self, client, make_venue):
        survivor = make_venue(name="Post Squat")
        loser = make_venue(name="Post-Squat")
        loser_id = loser.id
        merge_group(survivor, [loser])
        db.session.commit()

        resp = client.get(f"/venues/{loser_id}/")
        assert resp.status_code == 301
        assert resp.headers["Location"].endswith(f"/venues/{survivor.id}/")

    def test_localized_redirect_keeps_locale(self, client, make_venue):
        survivor = make_venue(name="Post Squat")
        loser = make_venue(name="Post-Squat")
        loser_id = loser.id
        merge_group(survivor, [loser])
        db.session.commit()

        resp = client.get(f"/fr/venues/{loser_id}/")
        assert resp.status_code == 301
        assert resp.headers["Location"].endswith(f"/fr/venues/{survivor.id}/")

    def test_unknown_venue_still_404s(self, client):
        assert client.get("/venues/99999/").status_code == 404


class TestEventRedirects:
    def test_admin_delete_with_duplicate_redirects(
        self, client, admin, login, make_event
    ):
        login(admin)
        keep = make_event(name="Show")
        dup = make_event(name="Show (dup)")
        dup_id = dup.id
        resp = client.post(
            f"/admin/delete_event/{dup_id}", data={"replaced_by": keep.id}
        )
        assert resp.status_code == 302
        assert db.session.get(Event, dup_id) is None

        resp = client.get(f"/events/{dup_id}/")
        assert resp.status_code == 301
        assert resp.headers["Location"].endswith(f"/events/{keep.id}/")

    def test_admin_delete_without_duplicate_404s(
        self, client, admin, login, make_event
    ):
        login(admin)
        ev_id = make_event().id
        client.post(f"/admin/delete_event/{ev_id}")
        assert client.get(f"/events/{ev_id}/").status_code == 404

    def test_admin_delete_rejects_missing_target(
        self, client, admin, login, make_event
    ):
        login(admin)
        ev_id = make_event().id
        client.post(f"/admin/delete_event/{ev_id}", data={"replaced_by": 99999})
        # Nothing was deleted and no redirect was written.
        assert db.session.get(Event, ev_id) is not None
        assert UrlRedirect.query.count() == 0


class TestAddRedirectCommand:
    def test_adds_redirect_for_missing_venue(self, app, make_venue):
        target = make_venue()
        result = app.test_cli_runner().invoke(
            args=["add-redirect", "venue", "4242", str(target.id)]
        )
        assert result.exit_code == 0, result.output
        assert lookup_redirect("venue", 4242) == target.id

    def test_refuses_when_old_page_exists(self, app, make_venue):
        a, b = make_venue(name="A"), make_venue(name="B")
        result = app.test_cli_runner().invoke(
            args=["add-redirect", "venue", str(a.id), str(b.id)]
        )
        assert result.exit_code != 0
        assert db.session.get(Venue, a.id) is not None
        assert UrlRedirect.query.count() == 0
