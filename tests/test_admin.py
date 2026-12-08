"""Admin dashboard, event/venue management, and exports."""

from datetime import datetime, timedelta

from diytracker.models import Event, Venue, db


def _force_dangling_venue(event_id):
    """Point an event at a venue id that doesn't exist. FK enforcement
    rejects this through the ORM, so drop to a raw connection with FKs off —
    the admin views must still tolerate legacy rows corrupted before
    enforcement was turned on."""
    with db.engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.exec_driver_sql("UPDATE event SET venue_id=999999 WHERE id=?", (event_id,))
        conn.commit()
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    db.session.expire_all()


class TestEventManagement:
    def test_edit_event_updates_fields(self, client, admin, login, make_event):
        login(admin)
        ev = make_event(name="Before")
        resp = client.post(
            f"/admin/edit_event/{ev.id}",
            data={
                "name": "After",
                "date": ev.date.strftime("%Y-%m-%d"),
                "doors": "22:00",
                "genre": ["Techno"],
                "acts": "DJ",
                "ticket_price": "25",
                "venue_id": str(ev.venue_id),
            },
        )
        assert resp.status_code == 302
        db.session.refresh(ev)
        assert ev.name == "After"
        assert ev.genre == "Techno"
        assert ev.parent_genres == ",Electronic,"

    def test_edit_event_sets_status(self, client, admin, login, make_event):
        login(admin)
        ev = make_event()
        assert ev.status == "scheduled"
        resp = client.post(
            f"/admin/edit_event/{ev.id}",
            data={
                "name": ev.name,
                "date": ev.date.strftime("%Y-%m-%d"),
                "doors": "19:00",
                "acts": ev.acts,
                "ticket_price": ev.ticket_price,
                "venue_id": str(ev.venue_id),
                "status": "cancelled",
            },
        )
        assert resp.status_code == 302
        db.session.refresh(ev)
        assert ev.status == "cancelled"

    def test_edit_requires_admin(self, client, make_user, login, make_event):
        ev = make_event()
        login(make_user(is_admin=False))
        assert client.get(f"/admin/edit_event/{ev.id}").status_code == 403

    def test_delete_event(self, client, admin, login, make_event):
        login(admin)
        ev = make_event()
        resp = client.post(f"/admin/delete_event/{ev.id}")
        assert resp.status_code == 302
        assert Event.query.get(ev.id) is None

    def test_edit_event_with_dangling_venue_id(self, client, admin, login, make_event):
        # Simulate an event whose venue was deleted out from under it before
        # FK enforcement existed — the edit page must not crash.
        login(admin)
        ev = make_event()
        _force_dangling_venue(ev.id)
        resp = client.get(f"/admin/edit_event/{ev.id}")
        assert resp.status_code == 200

    def test_edit_missing_event_404(self, client, admin, login):
        login(admin)
        assert client.get("/admin/edit_event/9999").status_code == 404

    def test_admin_dashboard_flags_events_with_missing_venue(
        self, client, admin, login, make_event
    ):
        login(admin)
        ev = make_event()
        _force_dangling_venue(ev.id)
        resp = client.get("/admin")
        assert resp.status_code == 200
        assert b"Events with missing venue" in resp.data
        assert ev.name.encode() in resp.data

    def test_admin_dashboard_lists_the_venue_name(
        self, client, admin, login, make_venue, make_event
    ):
        # The table used to read `event.venue_name`, which Event does not
        # have — Jinja rendered the column blank instead of raising.
        login(admin)
        make_event(venue=make_venue(name="Rote Fabrik"))
        resp = client.get("/admin")
        assert resp.status_code == 200
        assert b"Rote Fabrik" in resp.data

    def test_admin_dashboard_lists_a_festival_that_is_still_running(
        self, client, admin, login, make_event
    ):
        from datetime import date, timedelta

        login(admin)
        make_event(
            name="Running Fest",
            days_from_now=-2,
            is_festival=True,
            end_date=date.today() + timedelta(days=2),
        )
        assert b"Running Fest" in client.get("/admin").data

    def test_admin_dashboard_survives_a_dangling_venue(
        self, client, admin, login, make_event
    ):
        login(admin)
        ev = make_event()
        _force_dangling_venue(ev.id)
        assert client.get("/admin").status_code == 200

    def test_admin_dashboard_hides_missing_venue_section_when_clean(
        self, client, admin, login, make_event
    ):
        login(admin)
        make_event()
        resp = client.get("/admin")
        assert resp.status_code == 200
        assert b"Events with missing venue" not in resp.data

    def test_edit_event_legacy_url_redirects(self, client, admin, login, make_event):
        login(admin)
        ev = make_event()
        resp = client.get(f"/edit_event/{ev.id}")
        assert resp.status_code == 301
        assert resp.headers["Location"].endswith(f"/admin/edit_event/{ev.id}")


class TestVenueManagement:
    def test_venue_list(self, client, admin, login, make_venue):
        login(admin)
        make_venue(name="Rote Fabrik")
        resp = client.get("/admin/venues")
        assert resp.status_code == 200
        assert b"Rote Fabrik" in resp.data

    def test_edit_venue(self, client, admin, login, make_venue):
        login(admin)
        v = make_venue(name="Old Name")
        resp = client.post(
            f"/admin/venues/{v.id}/edit",
            data={
                "name": "New Name",
                "city": "Basel",
                "plz": "4000",
                "canton": "BS",
            },
        )
        assert resp.status_code == 302
        db.session.refresh(v)
        assert v.name == "New Name"
        assert v.city == "Basel"

    def test_edit_venue_busts_the_page_cache(
        self, client, admin, login, make_venue, make_event
    ):
        from diytracker.services.cantons import canton_directory

        login(admin)
        v = make_venue(name="Rote Fabrik", city="Zürich", canton="ZH")
        make_event(venue=v)
        assert "Zürich" in {i["name"] for i in canton_directory().values()}

        client.post(
            f"/admin/venues/{v.id}/edit",
            data={
                "name": "Rote Fabrik",
                "city": "Basel",
                "plz": "4000",
                "canton": "BS",
            },
        )
        assert "Basel-Stadt" in {i["name"] for i in canton_directory().values()}

    def test_delete_empty_venue(self, client, admin, login, make_venue):
        login(admin)
        v = make_venue()
        resp = client.post(f"/admin/venues/{v.id}/delete")
        assert resp.status_code == 302
        assert Venue.query.get(v.id) is None

    def test_cannot_delete_venue_with_events(self, client, admin, login, make_event):
        login(admin)
        ev = make_event()
        venue_id = ev.venue_id
        resp = client.post(f"/admin/venues/{venue_id}/delete", follow_redirects=True)
        assert b"Cannot delete venue" in resp.data
        assert Venue.query.get(venue_id) is not None

    def test_generate_accessibility_link(self, client, admin, login, make_venue):
        login(admin)
        v = make_venue()
        resp = client.post(f"/admin/venues/{v.id}/accessibility-link")
        assert resp.status_code == 302
        db.session.refresh(v)
        assert v.accessibility_token is not None

    def test_accessibility_link_rejects_get(self, client, admin, login, make_venue):
        # A GET must not rotate the token: a cross-site <img> could otherwise
        # invalidate the venue's live link from an admin's browser.
        login(admin)
        v = make_venue()
        token = v.generate_accessibility_token()
        db.session.commit()
        resp = client.get(f"/admin/venues/{v.id}/accessibility-link")
        assert resp.status_code == 405
        db.session.refresh(v)
        assert v.accessibility_token == token


class TestExportsAndStatus:
    def test_excel_export(self, client, admin, login, make_event):
        login(admin)
        make_event()
        resp = client.get("/admin/export-excel")
        assert resp.status_code == 200
        assert "spreadsheetml" in resp.headers["Content-Type"]
        assert resp.headers["Content-Disposition"].startswith("attachment")
        # XLSX is a zip archive -> starts with PK.
        assert resp.data[:2] == b"PK"

    def test_scrape_status_idle(self, client, admin, login):
        login(admin)
        resp = client.get("/admin/scrape-status")
        assert resp.get_json() == {"running": False}

    def test_export_requires_admin(self, client, make_user, login):
        login(make_user(is_admin=False))
        assert client.get("/admin/export-excel").status_code == 403


class TestAnalyticsStats:
    def test_requires_admin(self, client, make_user, login):
        login(make_user(is_admin=False))
        assert client.get("/admin/analytics/stats").status_code == 403

    def test_pending_when_no_cache(self, client, admin, login, tmp_path, monkeypatch):
        from diytracker.services import analytics

        login(admin)
        monkeypatch.setattr(analytics, "STATS_PATH", tmp_path / "stats.json")
        resp = client.get("/admin/analytics/stats")
        assert resp.status_code == 202
        assert resp.get_json() == {"status": "pending"}

    def test_serves_cached_stats(self, client, admin, login, tmp_path, monkeypatch):
        import json

        from diytracker.services import analytics

        login(admin)
        stats_path = tmp_path / "stats.json"
        stats_path.write_text(
            json.dumps(
                {
                    "generated_at": "2026-07-13T12:00:00",
                    "window_days": 30,
                    "totals": {"today": {"hits": 1, "visitors": 1}},
                    "growth_30d": {},
                    "daily": [],
                }
            )
        )
        monkeypatch.setattr(analytics, "STATS_PATH", stats_path)
        resp = client.get("/admin/analytics/stats")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["status"] == "ok"
        assert data["totals"]["today"] == {"hits": 1, "visitors": 1}
        assert data["age_seconds"] < 60

    def test_serves_stale_stats_without_starting_work(
        self, client, admin, login, tmp_path, monkeypatch
    ):
        import os
        import threading

        from diytracker.services import analytics

        login(admin)
        stats_path = tmp_path / "stats.json"
        stats_path.write_text('{"totals": {}, "daily": []}')
        old = stats_path.stat().st_mtime - 86400
        os.utime(stats_path, (old, old))
        monkeypatch.setattr(analytics, "STATS_PATH", stats_path)
        threads_before = threading.active_count()
        resp = client.get("/admin/analytics/stats")
        assert resp.status_code == 200
        assert resp.get_json()["age_seconds"] > 86000
        assert threading.active_count() == threads_before


class TestStatisticsPage:
    def test_requires_admin(self, client):
        resp = client.get("/admin/statistics")
        assert resp.status_code == 302

    def test_renders_sections(self, client, admin, login, make_event):
        login(admin)
        make_event(name="Some Show", ticket_price="15.-")
        resp = client.get("/admin/statistics")
        assert resp.status_code == 200
        assert b"Most viewed events" in resp.data
        assert b"Events over time" in resp.data
        assert b"By genre" in resp.data
        assert b"By canton" in resp.data
        assert b"Top venues" in resp.data
        assert b"Ticket prices" in resp.data
        # No view data yet — the popularity table shows its empty state.
        assert b"No upcoming events with view data yet." in resp.data

    def test_shows_popularity_rows(self, client, admin, login, make_event):
        from datetime import date

        from diytracker.services.event_views import persist_event_day_counts

        login(admin)
        ev = make_event(name="Viewed Show", days_from_now=5)
        persist_event_day_counts({(ev.id, date(2026, 7, 1)): (12, 7)})
        resp = client.get("/admin/statistics")
        assert b"Viewed Show" in resp.data
        # The test client browses in English (Accept-Language), so public
        # links carry the locale prefix.
        assert f'href="/en/events/{ev.id}/"'.encode() in resp.data

    def test_past_events_only_with_toggle(self, client, admin, login, make_event):
        from datetime import date

        from diytracker.services.event_views import persist_event_day_counts

        login(admin)
        ev = make_event(name="Bygone Show", days_from_now=-5)
        persist_event_day_counts({(ev.id, date(2026, 7, 1)): (12, 7)})

        resp = client.get("/admin/statistics")
        assert b"Bygone Show" not in resp.data
        assert b'aria-checked="false"' in resp.data

        resp = client.get("/admin/statistics?past=1")
        assert b"Bygone Show" in resp.data
        assert b'aria-checked="true"' in resp.data

    def test_most_visited_pages(self, client, admin, login, tmp_path, monkeypatch):
        import json

        from diytracker.services import page_views

        path = tmp_path / "page_views.json"
        monkeypatch.setattr(page_views, "PAGE_VIEWS_PATH", path)
        login(admin)

        resp = client.get("/admin/statistics")
        assert b"Most visited pages" in resp.data

        path.write_text(
            json.dumps(
                {
                    "window_days": 30,
                    "pages": [{"path": "/events/7/", "hits": 42, "visitors": 17}],
                }
            )
        )
        resp = client.get("/admin/statistics")
        assert b'href="/events/7/"' in resp.data
        assert b">42<" in resp.data


class TestEditEventLabel:
    def test_edit_event_assigns_and_clears_label(
        self, client, admin, login, make_event, make_user, make_label
    ):
        label = make_label(make_user(email="promo@example.com", is_promoter=True))
        login(admin)
        ev = make_event()
        base = {
            "name": ev.name,
            "date": ev.date.strftime("%Y-%m-%d"),
            "doors": "19:00",
            "acts": ev.acts,
            "ticket_price": ev.ticket_price,
            "venue_id": str(ev.venue_id),
        }
        client.post(
            f"/admin/edit_event/{ev.id}", data={**base, "label_id": str(label.id)}
        )
        db.session.refresh(ev)
        assert ev.label_id == label.id
        client.post(f"/admin/edit_event/{ev.id}", data={**base, "label_id": ""})
        db.session.refresh(ev)
        assert ev.label_id is None


class TestEditEventKeepsHashInSync:
    """event_hash is the dedup key the queue approval checks against. The
    edit form never recomputed it, so after any edit the hash described an
    event that no longer existed and a re-scrape of the edited show was
    approved as a fresh one.
    """

    def _edit(self, client, event, **overrides):
        data = {
            "name": event.name,
            "date": event.date.strftime("%Y-%m-%d"),
            "doors": "19:00",
            "genre": ["Punk"],
            "acts": event.acts or "",
            "ticket_price": event.ticket_price,
            "ticket_link": "",
            "status": "scheduled",
            "label_id": "",
            "venue_id": str(event.venue_id),
        }
        data.update(overrides)
        return client.post(
            f"/admin/edit_event/{event.id}", data=data, follow_redirects=True
        )

    def test_rename_updates_the_hash(self, client, admin, login, make_event):
        login(admin)
        event = make_event(name="Original Name", genre="Punk")
        old_hash = event.event_hash

        self._edit(client, event, name="Renamed Show")

        assert event.name == "Renamed Show"
        assert event.event_hash != old_hash

    def test_hash_matches_a_fresh_computation(self, client, admin, login, make_event):
        from diytracker.services.events import compute_event_hash

        login(admin)
        event = make_event(name="Original Name", genre="Punk")

        self._edit(client, event, name="Renamed Show", ticket_price="42")

        assert event.event_hash == compute_event_hash(
            "Renamed Show",
            event.date,
            event.doors,
            "Punk",
            event.acts,
            "",
            "42",
            event.venue_id,
        )

    def test_editing_into_an_existing_event_is_refused_not_fatal(
        self, client, admin, login, make_event, make_venue
    ):
        """Recomputing the hash means an edit can now collide with the UNIQUE
        index. That must be a flash, not an IntegrityError 500.
        """
        login(admin)
        venue = make_venue()
        first = make_event(name="Show One", venue=venue, genre="Punk", acts="A")
        second = make_event(name="Show Two", venue=venue, genre="Punk", acts="A")
        shared = {
            "date": (datetime.now() + timedelta(days=10)).strftime("%Y-%m-%d"),
            "acts": "A",
            "ticket_price": "20",
        }
        # Normalise the first event's hash through the same form, so the two
        # are genuinely one keystroke apart.
        self._edit(client, first, **shared)

        resp = self._edit(client, second, name="Show One", **shared)

        assert resp.status_code == 200
        assert b"already on the calendar" in resp.data
        # Nothing was written: the losing event keeps its own identity.
        assert second.name == "Show Two"
        assert Event.query.count() == 2

    def test_failed_venue_resolution_writes_nothing(
        self, client, admin, login, make_event
    ):
        """The view used to mutate the event before resolving the venue, so
        the bail-out path left half-applied edits in the flushed transaction.
        """
        login(admin)
        event = make_event(name="Untouched")

        self._edit(client, event, name="Should Not Stick", venue_id="99999")

        db.session.expire_all()
        assert db.session.get(Event, event.id).name == "Untouched"
