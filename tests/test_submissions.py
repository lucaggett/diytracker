"""Event submission & scrape-queue approval flow (the app's core workflow)."""

from datetime import date, datetime, time, timedelta

from diytracker.models import Event, Genre, ScrapedEvent, Venue, db


def _future(days=14):
    return (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d")


class TestSubmitEvent:
    def test_submit_creates_event_and_new_venue(self, client, make_user, login):
        login(make_user())
        resp = client.post(
            "/submit",
            data={
                "name": "New Show",
                "date": _future(),
                "doors": "20:00",
                "genre": ["Punk", "Hardcore"],
                "acts": "The Band",
                "ticket_price": "15",
                "venue_id": "new",
                "venue_name": "The Cave",
                "venue_city": "Bern",
                "venue_plz": "3000",
                "venue_canton": "BE",
            },
        )
        assert resp.status_code == 302
        ev = Event.query.filter_by(name="New Show").one()
        assert ev.venue.name == "The Cave"
        assert ev.genre_names == "Punk, Hardcore"
        assert ev.parent_genre_names == ["Hardcore", "Punk"]  # display order

    def test_returned_form_keeps_the_picked_genres(self, client, make_user, login):
        # A form sent back with an error hands the genres back to the picker.
        login(make_user())
        resp = client.post(
            "/submit",
            data={"name": "", "date": _future(), "genre": ["Punk", "Zeuhl"]},
        )
        assert resp.status_code == 200
        assert 'preselectedGenres: ["Punk", "Zeuhl"]' in resp.get_data(as_text=True)
        assert Event.query.count() == 0

    def test_submit_reuses_existing_venue(self, client, make_user, login, make_venue):
        login(make_user())
        venue = make_venue(name="Dachstock", city="Bern", plz="3000")
        client.post(
            "/submit",
            data={
                "name": "Reuse Show",
                "date": _future(),
                "doors": "21:00",
                "ticket_price": "10",
                "venue_id": str(venue.id),
            },
        )
        ev = Event.query.filter_by(name="Reuse Show").one()
        assert ev.venue_id == venue.id
        assert Venue.query.count() == 1

    def test_new_venue_missing_details_is_rejected(self, client, make_user, login):
        login(make_user())
        resp = client.post(
            "/submit",
            data={
                "name": "Bad",
                "date": _future(),
                "doors": "20:00",
                "ticket_price": "5",
                "venue_id": "new",
                "venue_name": "No City Venue",  # missing city + plz
            },
            follow_redirects=True,
        )
        assert b"required venue details" in resp.data
        assert Event.query.count() == 0

    def test_genre_that_is_a_tag_is_filed_as_the_tag(
        self, client, make_user, login, make_venue
    ):
        from diytracker.services.tags import resolve_tags

        resolve_tags(["Spoken Word"])
        db.session.commit()
        login(make_user())
        venue = make_venue()
        client.post(
            "/submit",
            data={
                "name": "Words Night",
                "date": _future(),
                "doors": "20:00",
                "ticket_price": "5",
                "genre": ["Punk", "spoken word"],
                "venue_id": str(venue.id),
            },
        )
        event = Event.query.filter_by(name="Words Night").one()
        assert event.genre_names == "Punk"
        assert [t.name for t in event.tags] == ["Spoken Word"]

    def test_missing_venue_details_keep_the_rest_of_the_form(
        self, client, make_user, login
    ):
        """The error used to redirect to an empty form: everything typed
        was lost. The flyer reader fills a new venue's name and city but
        rarely a postcode, so this was the common path."""
        login(make_user())
        resp = client.post(
            "/submit",
            data={
                "name": "Keep Me Show",
                "date": _future(),
                "doors": "20:00",
                "ticket_price": "5",
                "acts": "Vorax, Brandneu",
                "band__brandneu": "new:foreign",
                "venue_id": "new",
                "venue_name": "Neuer Keller",
                "venue_city": "Bern",  # no PLZ
            },
        )
        html = resp.data.decode()
        assert resp.status_code == 200
        assert "required venue details" in html
        assert 'value="Keep Me Show"' in html
        assert "Vorax, Brandneu" in html
        assert '"band__brandneu": "new:foreign"' in html
        assert 'value="Neuer Keller"' in html
        assert Event.query.count() == 0

    def test_nonexistent_selected_venue_rejected(self, client, make_user, login):
        login(make_user())
        resp = client.post(
            "/submit",
            data={
                "name": "Bad",
                "date": _future(),
                "doors": "20:00",
                "ticket_price": "5",
                "venue_id": "9999",
            },
            follow_redirects=True,
        )
        assert b"does not exist" in resp.data
        assert Event.query.count() == 0

    def test_submit_requires_login(self, client):
        resp = client.post("/submit", data={"name": "x"})
        assert resp.status_code == 302
        assert "/login" in resp.headers["Location"]


class TestEventQueue:
    def _make_scraped(self, **kw):
        defaults = {
            "source": "metalgigs",
            "url": "https://metalgigs.ch/konzerte/show-1",
            "title": "Scraped Show",
            "performers": "Headliner",
            "styles": "Metal",
            "start_date": date.today() + timedelta(days=20),
            "doors_open": time(19, 0),
            "venue_name": "Hall",
            "city": "Aarau",
            "postal_code": "5000",
            "region": "AG",
        }
        defaults.update(kw)
        rec = ScrapedEvent(**defaults)
        db.session.add(rec)
        db.session.commit()
        return rec

    def test_queue_lists_pending_scraped_events(self, client, admin, login):
        login(admin)
        self._make_scraped(title="Pending One")
        resp = client.get("/queue")
        assert resp.status_code == 200
        assert b"Pending One" in resp.data

    def test_flagged_duplicate_hidden_from_queue(self, client, admin, login):
        login(admin)
        self._make_scraped(title="Clean Row")
        self._make_scraped(
            title="Flagged Dup",
            url="https://metalgigs.ch/konzerte/dup",
            needs_review=True,
            review_reason="Calendar: Clean Row @ Aarau",
        )
        resp = client.get("/queue")
        assert b"Clean Row" in resp.data
        assert b"Flagged Dup" not in resp.data

    def test_approving_creates_event_and_marks_scraped(self, client, admin, login):
        login(admin)
        rec = self._make_scraped()
        resp = client.post("/queue", data={"scraped_id": str(rec.id)})
        assert resp.status_code == 302

        ev = Event.query.one()
        assert ev.name == "Scraped Show"
        assert ev.venue.name == "Hall"

        db.session.refresh(rec)
        assert rec.status == ScrapedEvent.STATUS_PUBLISHED
        assert rec.approved_event_id == ev.id

    def test_second_copy_is_gated_until_confirmed(self, client, admin, login):
        login(admin)
        # Two distinct scraped rows for the same show.
        common = {
            "title": "Same Gig",
            "styles": "Punk",
            "venue_name": "Hall",
            "city": "Aarau",
            "postal_code": "5000",
            "region": "AG",
            "start_date": date.today() + timedelta(days=20),
            "doors_open": time(19, 0),
            "performers": "Headliner",
        }
        rec_a = self._make_scraped(url="https://metalgigs.ch/konzerte/a", **common)
        rec_b = self._make_scraped(url="https://metalgigs.ch/konzerte/b", **common)

        # They collide with each other in the queue, so even the first approval
        # needs the admin's confirmation that they are different shows.
        client.post(
            "/queue", data={"scraped_id": str(rec_a.id), "confirm_duplicate": "1"}
        )
        assert Event.query.count() == 1

        # The second now matches the published copy on the calendar: gated.
        resp = client.post("/queue", data={"scraped_id": str(rec_b.id)})
        assert resp.status_code == 200
        assert b"already listed" in resp.data
        assert Event.query.count() == 1

        # Confirmed, it publishes: the admin's decision is final (the old hash
        # backstop used to overrule it).
        client.post(
            "/queue", data={"scraped_id": str(rec_b.id), "confirm_duplicate": "1"}
        )
        assert Event.query.count() == 2

    # --- the approval gates -------------------------------------------------

    def test_blank_plz_reuses_the_existing_venue(
        self, client, admin, login, make_venue
    ):
        # The incident in one test: petzi and eventbot send no postal code, and
        # the old exact (name, city, plz) lookup answered that with a new venue.
        login(admin)
        existing = make_venue(name="Kiff", city="Aarau", plz="5001", canton="AG")
        rec = self._make_scraped(venue_name="KiFF", city="Aarau", postal_code="")
        client.post("/queue", data={"scraped_id": str(rec.id)})
        assert Venue.query.count() == 1
        assert Event.query.one().venue_id == existing.id

    def test_ambiguous_venue_blocks_and_writes_nothing(
        self, client, admin, login, make_venue
    ):
        login(admin)
        make_venue(name="X-tra Musikcafé", city="Zürich", plz="8005")
        rec = self._make_scraped(venue_name="x-tra", city="Zürich", postal_code="")
        resp = client.post("/queue", data={"scraped_id": str(rec.id)})
        assert resp.status_code == 200
        assert b"Which venue is this?" in resp.data
        assert Event.query.count() == 0
        assert Venue.query.count() == 1
        db.session.refresh(rec)
        assert rec.status == ScrapedEvent.STATUS_PENDING

    def test_confirming_a_venue_reuses_it(self, client, admin, login, make_venue):
        login(admin)
        chosen = make_venue(name="X-tra Musikcafé", city="Zürich", plz="8005")
        rec = self._make_scraped(venue_name="x-tra", city="Zürich", postal_code="")
        client.post(
            "/queue",
            data={"scraped_id": str(rec.id), "confirm_venue_id": str(chosen.id)},
        )
        assert Venue.query.count() == 1
        assert Event.query.one().venue_id == chosen.id

    def test_confirming_new_creates_the_second_venue(
        self, client, admin, login, make_venue
    ):
        login(admin)
        make_venue(name="X-tra Musikcafé", city="Zürich", plz="8005")
        rec = self._make_scraped(venue_name="x-tra", city="Zürich", postal_code="")
        client.post(
            "/queue", data={"scraped_id": str(rec.id), "confirm_venue_id": "new"}
        )
        assert Venue.query.count() == 2
        assert Event.query.one().venue.name == "x-tra"

    def test_unknown_confirm_venue_id_is_refused(self, client, admin, login):
        login(admin)
        rec = self._make_scraped()
        resp = client.post(
            "/queue",
            data={"scraped_id": str(rec.id), "confirm_venue_id": "4242"},
            follow_redirects=True,
        )
        assert b"no longer exists" in resp.data
        assert Event.query.count() == 0

    def test_calendar_collision_blocks_the_approval(
        self, client, admin, login, make_venue, make_event
    ):
        login(admin)
        venue = make_venue(name="Hall", city="Aarau", plz="5000", canton="AG")
        make_event(name="Scraped Show", venue=venue, days_from_now=20)
        rec = self._make_scraped()
        resp = client.post("/queue", data={"scraped_id": str(rec.id)})
        assert resp.status_code == 200
        assert b"already listed" in resp.data
        assert Event.query.count() == 1
        db.session.refresh(rec)
        assert rec.status == ScrapedEvent.STATUS_PENDING

    def test_confirmed_duplicate_publishes_and_is_audited(
        self, client, admin, login, make_venue, make_event
    ):
        login(admin)
        venue = make_venue(name="Hall", city="Aarau", plz="5000", canton="AG")
        make_event(name="Scraped Show", venue=venue, days_from_now=20)
        rec = self._make_scraped(performers="A Different Lineup")
        client.post(
            "/queue", data={"scraped_id": str(rec.id), "confirm_duplicate": "1"}
        )
        assert Event.query.count() == 2

        from diytracker.models import ActionLog

        entry = ActionLog.query.filter_by(action="queue.approve").one()
        assert "override_duplicate=" in entry.detail

    def test_same_night_show_blocks_the_approval(
        self, client, admin, login, make_venue, make_event
    ):
        # Nothing about this event matches the staged row — different title,
        # venue and city — so the duplicate matcher stays silent. The night's
        # lineup is shown anyway, because that is the copy it cannot catch.
        login(admin)
        other = make_venue(name="Rote Fabrik", city="Zürich", plz="8038", canton="ZH")
        make_event(name="Unrelated Gig", venue=other, days_from_now=20)
        rec = self._make_scraped()
        resp = client.post("/queue", data={"scraped_id": str(rec.id)})
        assert resp.status_code == 200
        assert b"Already on the calendar that night" in resp.data
        assert b"Unrelated Gig" in resp.data
        assert Event.query.count() == 1
        db.session.refresh(rec)
        assert rec.status == ScrapedEvent.STATUS_PENDING

    def test_confirming_the_night_publishes_and_is_audited(
        self, client, admin, login, make_venue, make_event
    ):
        login(admin)
        other = make_venue(name="Rote Fabrik", city="Zürich", plz="8038", canton="ZH")
        make_event(name="Unrelated Gig", venue=other, days_from_now=20)
        rec = self._make_scraped()
        client.post(
            "/queue", data={"scraped_id": str(rec.id), "confirm_same_date": "1"}
        )
        assert Event.query.count() == 2

        from diytracker.models import ActionLog

        entry = ActionLog.query.filter_by(action="queue.approve").one()
        assert "same_date_checked=1" in entry.detail

    def test_empty_night_asks_nothing(self, client, admin, login):
        # An empty list is nothing to double-check, so the step is skipped
        # rather than shown as a click-through.
        login(admin)
        rec = self._make_scraped()
        resp = client.post("/queue", data={"scraped_id": str(rec.id)})
        assert resp.status_code == 302
        assert Event.query.count() == 1

    def test_duplicate_section_is_not_repeated_in_the_night_list(
        self, client, admin, login, make_venue, make_event
    ):
        # The one calendar event that night is the flagged duplicate itself:
        # it belongs in the duplicate section, and confirming that is enough.
        login(admin)
        venue = make_venue(name="Hall", city="Aarau", plz="5000", canton="AG")
        make_event(name="Scraped Show", venue=venue, days_from_now=20)
        rec = self._make_scraped(performers="A Different Lineup")
        resp = client.post(
            "/queue", data={"scraped_id": str(rec.id), "confirm_duplicate": "1"}
        )
        assert resp.status_code == 302
        assert Event.query.count() == 2

    def test_weakly_flagged_row_stays_in_the_queue(self, client, admin, login):
        login(admin)
        self._make_scraped(
            title="Different Show",
            review_reason="Calendar: Something Else @ Aarau",
        )
        resp = client.get("/queue")
        assert b"Different Show" in resp.data
        assert b"Also that night" in resp.data

    def test_invalid_scraped_id_flashes_error(self, client, admin, login):
        login(admin)
        resp = client.post("/queue", data={"scraped_id": "99"}, follow_redirects=True)
        assert b"Invalid event selection" in resp.data
        assert Event.query.count() == 0

    def test_already_approved_id_rejected(self, client, admin, login):
        login(admin)
        rec = self._make_scraped(status="published")
        resp = client.post(
            "/queue", data={"scraped_id": str(rec.id)}, follow_redirects=True
        )
        assert b"Invalid event selection" in resp.data
        assert Event.query.count() == 0

    def test_override_fields_take_precedence(self, client, admin, login):
        login(admin)
        rec = self._make_scraped(title="Original Name")
        client.post(
            "/queue",
            data={
                "scraped_id": str(rec.id),
                "override_name": "Edited Name",
                "override_genre": "Techno",
            },
        )
        ev = Event.query.one()
        assert ev.name == "Edited Name"
        assert ev.genre_names == "Techno"

    def test_edit_row_has_genre_picker_and_venue_autofill(self, client, admin, login):
        login(admin)
        self._make_scraped(styles="Black Metal / crust, Konzert")
        html = client.get("/queue").get_data(as_text=True)
        picker = html.split('name="override_genre"')[1].split("</select>")[0]
        assert "data-genre-picker" in picker
        # Pre-split, noise dropped, each one selected so it posts without JS.
        assert picker.count("selected") == 2
        assert ">Black Metal<" in picker and ">crust<" in picker
        assert 'list="queue-venues"' in html
        assert "js/queue.js" in html
        # Keeps the admin's place in a long queue after approve/delete.
        assert "js/keep_scroll.js" in html
        assert "choices.min.js" in html

    def test_picked_genres_post_as_several_values(self, client, admin, login):
        login(admin)
        rec = self._make_scraped(styles="Metal")
        client.post(
            "/queue",
            data={
                "scraped_id": str(rec.id),
                "override_genre": ["Punk", " ", "Hardcore"],
            },
        )
        assert Event.query.one().genre_names == "Punk, Hardcore"

    def test_empty_genre_pick_keeps_scraped_genres(self, client, admin, login):
        login(admin)
        rec = self._make_scraped(styles="Doom Metal")
        client.post("/queue", data={"scraped_id": str(rec.id), "override_genre": ""})
        assert Event.query.one().genre_names == "Doom Metal"

    def test_source_filter(self, client, admin, login):
        login(admin)
        self._make_scraped(
            title="MG", source="metalgigs", url="https://metalgigs.ch/konzerte/a"
        )
        self._make_scraped(
            title="Petzi", source="petzi", url="https://petzi.ch/en/events/b"
        )
        resp = client.get("/queue?source=petzi")
        assert b"Petzi" in resp.data
        assert b">MG<" not in resp.data  # crude, but MG title shouldn't render

    def test_delete_from_queue_marks_rejected(self, client, admin, login):
        login(admin)
        rec = self._make_scraped()
        resp = client.post(f"/queue/{rec.id}/delete")
        assert resp.status_code == 302
        db.session.refresh(rec)
        assert rec.status == ScrapedEvent.STATUS_REJECTED
        # No Event created by a delete.
        assert Event.query.count() == 0

    def test_queue_requires_login(self, client):
        resp = client.get("/queue")
        assert resp.status_code == 302
        assert "/login" in resp.headers["Location"]


class TestSubmitWithLabel:
    def test_submit_with_own_label_sets_label_id(
        self, client, make_user, make_label, make_venue, login
    ):
        promoter = make_user(email="promo@example.com", is_promoter=True)
        label = make_label(promoter)
        login(promoter)
        venue = make_venue()
        client.post(
            "/submit",
            data={
                "name": "Labelled Show",
                "date": _future(),
                "doors": "20:00",
                "ticket_price": "15",
                "venue_id": str(venue.id),
                "label_id": str(label.id),
            },
        )
        ev = Event.query.filter_by(name="Labelled Show").one()
        assert ev.label_id == label.id

    def test_submit_with_foreign_label_is_rejected(
        self, client, make_user, make_label, make_venue, login
    ):
        label = make_label(make_user(email="promo@example.com", is_promoter=True))
        login(make_user())
        venue = make_venue()
        client.post(
            "/submit",
            data={
                "name": "Hijacked Show",
                "date": _future(),
                "doors": "20:00",
                "ticket_price": "15",
                "venue_id": str(venue.id),
                "label_id": str(label.id),
            },
        )
        assert Event.query.filter_by(name="Hijacked Show").count() == 0

    def test_admin_cannot_submit_under_foreign_label(
        self, client, make_user, make_label, make_venue, admin, login
    ):
        label = make_label(make_user(email="promo@example.com", is_promoter=True))
        login(admin)
        venue = make_venue()
        client.post(
            "/submit",
            data={
                "name": "Admin Hijack",
                "date": _future(),
                "doors": "20:00",
                "ticket_price": "15",
                "venue_id": str(venue.id),
                "label_id": str(label.id),
            },
        )
        assert Event.query.filter_by(name="Admin Hijack").count() == 0

    def test_submit_without_label_leaves_it_null(
        self, client, make_user, make_venue, login
    ):
        login(make_user())
        venue = make_venue()
        client.post(
            "/submit",
            data={
                "name": "Plain Show",
                "date": _future(),
                "doors": "20:00",
                "ticket_price": "15",
                "venue_id": str(venue.id),
                "label_id": "",
            },
        )
        ev = Event.query.filter_by(name="Plain Show").one()
        assert ev.label_id is None


class TestManageGenres:
    def test_requires_login(self, client):
        assert client.get("/genres").status_code == 302

    def test_lists_seeded_genres(self, client, make_user, login):
        login(make_user())
        resp = client.get("/genres")
        assert resp.status_code == 200
        assert b"Crustpunk" in resp.data

    def test_old_suggest_url_redirects(self, client, make_user, login):
        login(make_user())
        resp = client.get("/genres/submit")
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith("/genres")

    def test_add_genre(self, client, make_user, login):
        user = login(make_user())
        resp = client.post("/genres", data={"name": "  Zeuhl  "}, follow_redirects=True)
        assert b"added" in resp.data
        genre = Genre.query.filter_by(name="Zeuhl").one()
        assert genre.added_by_id == user.id
        # Immediately available in the event form's autocomplete source.
        assert "Zeuhl" in client.get("/get_genres").get_json()["genres"]

    def test_add_duplicate_is_rejected_case_insensitively(
        self, client, make_user, login
    ):
        login(make_user())
        resp = client.post("/genres", data={"name": "crustpunk"}, follow_redirects=True)
        assert b"already in the list" in resp.data
        assert Genre.query.filter_by(name="crustpunk").first() is None

    def test_delete_own_genre(self, client, make_user, login):
        user = login(make_user())
        genre = Genre(name="Zeuhl", added_by_id=user.id)
        db.session.add(genre)
        db.session.commit()
        resp = client.post(f"/genres/{genre.id}/delete", follow_redirects=True)
        assert b"removed" in resp.data
        assert db.session.get(Genre, genre.id) is None

    def test_cannot_delete_other_users_genre(self, client, make_user, login):
        other = make_user(email="other@example.com")
        genre = Genre(name="Zeuhl", added_by_id=other.id)
        db.session.add(genre)
        db.session.commit()
        login(make_user(email="me@example.com"))
        assert client.post(f"/genres/{genre.id}/delete").status_code == 403
        assert db.session.get(Genre, genre.id) is not None

    def test_cannot_delete_seed_genre(self, client, make_user, login):
        login(make_user())
        genre = Genre.query.filter_by(name="Punk").one()  # seeded, added_by NULL
        assert client.post(f"/genres/{genre.id}/delete").status_code == 403

    def test_admin_can_delete_any_genre(self, client, make_user, admin, login):
        other = make_user(email="other@example.com")
        genre = Genre(name="Zeuhl", added_by_id=other.id)
        db.session.add(genre)
        db.session.commit()
        login(admin)
        client.post(f"/genres/{genre.id}/delete")
        assert db.session.get(Genre, genre.id) is None

    def test_delete_missing_genre_404s(self, client, make_user, login):
        login(make_user())
        assert client.post("/genres/99999/delete").status_code == 404


class TestQueueStatus:
    def _make_scraped(self, **kw):
        return TestEventQueue._make_scraped(TestEventQueue(), **kw)

    def test_approve_sets_published(self, client, admin, login):
        login(admin)
        rec = self._make_scraped()
        client.post("/queue", data={"scraped_id": str(rec.id)})
        db.session.refresh(rec)
        assert rec.status == "published"
        assert rec.approved_event_id is not None

    def test_reject_sets_rejected_with_reason(self, client, admin, login):
        login(admin)
        rec = self._make_scraped()
        client.post(f"/queue/{rec.id}/delete", data={"reject_reason": "wrong city"})
        db.session.refresh(rec)
        assert rec.status == "rejected"
        assert rec.reject_reason == "wrong city"
        assert rec.approved_event_id is None
        from diytracker.models import ActionLog

        row = ActionLog.query.filter_by(action="queue.reject").one()
        assert "wrong city" in row.detail

    def test_rejected_rows_leave_the_queue(self, client, admin, login):
        login(admin)
        rec = self._make_scraped(title="Gone Show")
        client.post(f"/queue/{rec.id}/delete")
        assert b"Gone Show" not in client.get("/queue").data

    def test_bulk_reject(self, client, admin, login):
        login(admin)
        recs = [
            self._make_scraped(url=f"https://metalgigs.ch/konzerte/bulk-{i}")
            for i in range(3)
        ]
        keep = self._make_scraped(url="https://metalgigs.ch/konzerte/keep")
        client.post(
            "/queue/bulk-reject",
            data={
                "scraped_ids": [str(r.id) for r in recs[:2]],
                "reject_reason": "spam",
            },
        )
        for rec in recs[:2]:
            db.session.refresh(rec)
            assert rec.status == "rejected"
            assert rec.reject_reason == "spam"
        db.session.refresh(keep)
        assert keep.status == "pending"

    def test_queue_search(self, client, admin, login):
        login(admin)
        self._make_scraped(title="Grind Night", city="Bern", url="https://x.ch/1")
        self._make_scraped(title="Jazz Eve", city="Basel", url="https://x.ch/2")
        resp = client.get("/queue?q=grind")
        assert b"Grind Night" in resp.data
        assert b"Jazz Eve" not in resp.data

    def test_queue_pagination(self, client, admin, login):
        from diytracker.blueprints.submissions import QUEUE_PAGE_SIZE

        login(admin)
        for i in range(QUEUE_PAGE_SIZE + 1):
            self._make_scraped(title=f"Paged {i:03d}", url=f"https://x.ch/p{i}")
        page1 = client.get("/queue")
        assert b"Page 1 of 2" in page1.data
        assert b"Paged" in client.get("/queue?page=2").data


class TestQueueDuplicatesWeb:
    def _flagged(self, **kw):
        defaults = {"needs_review": True, "review_reason": "Calendar: X @ Bern"}
        defaults.update(kw)
        return TestEventQueue._make_scraped(TestEventQueue(), **defaults)

    def test_requires_admin(self, client, make_user, login):
        login(make_user())
        assert client.get("/queue/duplicates").status_code == 403

    def test_lists_flagged_rows(self, client, admin, login):
        login(admin)
        self._flagged(title="Dup Show")
        resp = client.get("/queue/duplicates")
        assert b"Dup Show" in resp.data
        assert b"Calendar: X @ Bern" in resp.data

    def test_discard_rejects_row(self, client, admin, login):
        login(admin)
        rec = self._flagged()
        client.post(f"/queue/duplicates/{rec.id}/discard")
        db.session.refresh(rec)
        assert rec.status == "rejected"

    def test_unflag_returns_row_to_queue(self, client, admin, login):
        login(admin)
        rec = self._flagged(title="False Alarm")
        client.post(f"/queue/duplicates/{rec.id}/unflag")
        db.session.refresh(rec)
        assert rec.needs_review is False
        assert rec.status == "pending"
        assert b"False Alarm" in client.get("/queue").data

    def test_flagged_rows_link_from_queue(self, client, admin, login):
        login(admin)
        self._flagged()
        resp = client.get("/queue")
        assert b"/queue/duplicates" in resp.data

    def test_calendar_collision_links_to_the_event_page(
        self, client, admin, login, make_venue, make_event
    ):
        """The whole point of the page: open the show it supposedly duplicates."""
        login(admin)
        venue = make_venue(name="Hall", city="Aarau", plz="5000", canton="AG")
        event = make_event(name="Scraped Show", venue=venue, days_from_now=20)
        self._flagged(title="Scraped Show")
        resp = client.get("/queue/duplicates")
        assert f"/events/{event.id}/".encode() in resp.data
        assert b"On the calendar" in resp.data

    def test_queue_collision_has_no_public_link(self, client, admin, login):
        """A colliding queue row isn't published, so it gets no /events/ link."""
        login(admin)
        TestEventQueue._make_scraped(
            TestEventQueue(), title="Scraped Show", url="https://x.ch/other"
        )
        self._flagged(title="Scraped Show")
        resp = client.get("/queue/duplicates")
        assert b"In the queue" in resp.data
        assert b"/events/" not in resp.data

    def test_stale_reason_shown_when_nothing_collides(self, client, admin, login):
        """review_reason is a snapshot; when the collision is gone, say so."""
        login(admin)
        self._flagged(title="Orphaned Flag")
        resp = client.get("/queue/duplicates")
        assert b"No longer collides" in resp.data
        assert b"Calendar: X @ Bern" in resp.data

    def test_bulk_discard_only_touches_checked_rows(self, client, admin, login):
        login(admin)
        keep = self._flagged(title="Keep", url="https://x.ch/keep")
        drop = self._flagged(title="Drop", url="https://x.ch/drop")
        client.post(
            "/queue/duplicates/bulk/discard", data={"scraped_ids": [str(drop.id)]}
        )
        db.session.refresh(keep)
        db.session.refresh(drop)
        assert drop.status == "rejected"
        assert keep.status == "pending"

    def test_bulk_unflag_returns_rows_to_the_queue(self, client, admin, login):
        login(admin)
        rec = self._flagged(title="Batch False Alarm")
        client.post(
            "/queue/duplicates/bulk/unflag", data={"scraped_ids": [str(rec.id)]}
        )
        db.session.refresh(rec)
        assert rec.needs_review is False
        assert b"Batch False Alarm" in client.get("/queue").data

    def test_bulk_skips_stale_ids(self, client, admin, login):
        """The checkboxes come from a page that may have been open a while."""
        login(admin)
        rec = self._flagged()
        resp = client.post(
            "/queue/duplicates/bulk/discard",
            data={"scraped_ids": [str(rec.id), "99999"]},
        )
        assert resp.status_code == 302
        db.session.refresh(rec)
        assert rec.status == "rejected"

    def test_bulk_rejects_unknown_action(self, client, admin, login):
        login(admin)
        assert client.post("/queue/duplicates/bulk/publish").status_code == 400

    def test_bulk_requires_admin(self, client, make_user, login):
        login(make_user())
        assert client.post("/queue/duplicates/bulk/discard").status_code == 403

    def test_past_rows_are_purged_on_view(self, client, admin, login):
        login(admin)
        past = self._flagged(
            title="Last Week Show",
            url="https://x.ch/past",
            start_date=date.today() - timedelta(days=7),
        )
        upcoming = self._flagged(title="Next Week Show", url="https://x.ch/next")
        resp = client.get("/queue/duplicates")
        assert b"Last Week Show" not in resp.data
        assert b"Next Week Show" in resp.data
        db.session.refresh(past)
        db.session.refresh(upcoming)
        assert past.status == "rejected"
        assert past.reject_reason == "past"
        assert upcoming.status == "pending"

    def test_purge_keeps_tonight_and_running_festivals(self, app):
        from diytracker.services import queue_review

        tonight = self._flagged(url="https://x.ch/tonight", start_date=date.today())
        festival = self._flagged(
            url="https://x.ch/fest",
            start_date=date.today() - timedelta(days=2),
            end_date=date.today() + timedelta(days=1),
        )
        assert queue_review.purge_past() == 0
        assert tonight.status == festival.status == "pending"

    def test_purge_rejects_unflagged_past_rows_but_keeps_them(self, app):
        """The main queue is purged too, and the row stays in the database."""
        from diytracker.services import queue_review

        rec = self._flagged(
            url="https://x.ch/old",
            needs_review=False,
            start_date=date.today() - timedelta(days=3),
        )
        assert queue_review.purge_past() == 1
        assert db.session.get(ScrapedEvent, rec.id) is rec
        assert rec.status == "rejected"
        assert rec.reject_reason == "past"

    def test_purge_leaves_upcoming_and_undated_rows_alone(self, app):
        from diytracker.services import queue_review

        upcoming = self._flagged(url="https://x.ch/soon", needs_review=False)
        undated = self._flagged(
            url="https://x.ch/undated", needs_review=False, start_date=None
        )
        assert queue_review.purge_past() == 0
        assert upcoming.status == undated.status == "pending"

    def test_purge_does_not_touch_resolved_rows(self, app):
        from diytracker.services import queue_review

        rec = self._flagged(
            url="https://x.ch/done",
            needs_review=False,
            start_date=date.today() - timedelta(days=3),
            status="rejected",
            reject_reason="Genre",
        )
        assert queue_review.purge_past() == 0
        assert rec.reject_reason == "Genre"

    def test_backdated_filter_does_not_list_rows_it_just_purged(
        self, client, admin, login
    ):
        login(admin)
        past = date.today() - timedelta(days=3)
        rec = self._flagged(
            title="Over Already",
            url="https://x.ch/over",
            needs_review=False,
            start_date=past,
        )
        resp = client.get(f"/queue?date_from={past.isoformat()}")
        assert b"Over Already" not in resp.data
        db.session.refresh(rec)
        assert rec.status == "rejected"

    def test_post_does_not_purge(self, client, admin, login):
        """A stale tab approving a row must get to the approve path, not lose it."""
        login(admin)
        rec = self._flagged(
            url="https://x.ch/stale-tab",
            needs_review=False,
            start_date=date.today() - timedelta(days=1),
        )
        client.post("/queue", data={"scraped_id": "99999"})
        db.session.refresh(rec)
        assert rec.status == "pending"

    def test_rejected_past_row_still_blocks_rescrape(self, app):
        """Why purged rows are kept: the row is what stops the URL coming back."""
        from diytracker.services import queue_review
        from diytracker.services.ingest import ingest_event

        self._flagged(
            url="https://x.ch/again",
            needs_review=False,
            start_date=date.today() - timedelta(days=3),
        )
        assert queue_review.purge_past() == 1
        res = ingest_event(
            {
                "source": "petzi",
                "title": "Again",
                "url": "https://x.ch/again",
                "start_date": (date.today() + timedelta(days=9)).isoformat(),
            }
        )
        assert res.status == "duplicate"

    def test_queue_badge_does_not_count_past_rows(self, client, admin, login):
        login(admin)
        self._flagged(
            url="https://x.ch/stale", start_date=date.today() - timedelta(days=1)
        )
        assert b"/queue/duplicates" not in client.get("/queue").data


class TestSubmitDuplicateNeedsConfirmation:
    """/submit used to catch only byte-identical resubmits (through an
    exact-values hash). It now runs the same fuzzy check as queue approval:
    same day plus the same title, or the same venue and city.
    """

    def _payload(self, venue, **overrides):
        data = {
            "name": "Double Submit Show",
            "date": _future(30),
            "doors": "20:00",
            "genre": ["Punk"],
            "acts": "Band X",
            "ticket_price": "15",
            "ticket_link": "",
            "venue_id": str(venue.id),
            "label_id": "",
        }
        data.update(overrides)
        return data

    def test_identical_resubmit_asks_first(self, client, make_user, login, make_venue):
        login(make_user())
        venue = make_venue()
        data = self._payload(venue)

        assert client.post("/submit", data=data).status_code == 302
        resp = client.post("/submit", data=data)

        assert resp.status_code == 200
        assert b"already listed" in resp.data
        assert Event.query.filter_by(name="Double Submit Show").count() == 1

    def test_renamed_copy_at_the_same_venue_is_caught(
        self, client, make_user, login, make_venue
    ):
        login(make_user())
        venue = make_venue()
        client.post("/submit", data=self._payload(venue, name="Kanonenfieber"))
        resp = client.post(
            "/submit",
            data=self._payload(venue, name="Kanonenfieber, Mental Cruelty"),
        )
        assert b"already listed" in resp.data
        assert Event.query.count() == 1

    def test_confirmed_duplicate_is_submitted(
        self, client, make_user, login, make_venue
    ):
        login(make_user())
        venue = make_venue()
        data = self._payload(venue)
        client.post("/submit", data=data)
        resp = client.post("/submit", data={**data, "confirm_duplicate": "1"})
        assert resp.status_code == 302
        assert Event.query.filter_by(name="Double Submit Show").count() == 2

    def test_a_different_show_that_night_goes_straight_through(
        self, client, make_user, login, make_venue
    ):
        login(make_user())
        client.post("/submit", data=self._payload(make_venue(name="Hall A")))
        other = make_venue(name="Club B", city="Basel", plz="4000", canton="BS")
        resp = client.post("/submit", data=self._payload(other, name="Other Band"))
        assert resp.status_code == 302
        assert Event.query.count() == 2


def _png_upload(filename="flyer.png"):
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (32, 32), "black").save(buf, format="PNG")
    buf.seek(0)
    return (buf, filename)


class TestSubmitLeavesNoOrphanedFlyers:
    """The flyer used to be written before the venue and duplicate checks, so
    every refused submission left its file behind in static/uploads/.
    """

    def _payload(self, venue_id):
        return {
            "name": "Flyer Show",
            "date": _future(30),
            "doors": "20:00",
            "genre": ["Punk"],
            "acts": "Band X",
            "ticket_price": "15",
            "ticket_link": "",
            "venue_id": str(venue_id),
            "label_id": "",
        }

    def test_unknown_venue_saves_no_flyer(self, app, client, make_user, login):
        from pathlib import Path

        login(make_user())
        data = {**self._payload(999999), "flyer": _png_upload()}
        resp = client.post("/submit", data=data, content_type="multipart/form-data")
        assert resp.status_code == 200  # form re-rendered with the error
        assert list(Path(app.config["UPLOAD_FOLDER"]).iterdir()) == []

    def test_duplicate_submit_saves_no_second_flyer(
        self, app, client, make_user, login, make_venue
    ):
        from pathlib import Path

        login(make_user())
        venue = make_venue()
        for _ in range(2):
            data = {**self._payload(venue.id), "flyer": _png_upload()}
            client.post("/submit", data=data, content_type="multipart/form-data")
        # Originals only: each upload also gets WebP copies beside it.
        files = [
            p
            for p in Path(app.config["UPLOAD_FOLDER"]).iterdir()
            if p.suffix != ".webp"
        ]
        event = Event.query.filter_by(name="Flyer Show").one()
        assert len(files) == 1
        assert event.flyer.endswith(files[0].name)


class TestQueueApprovalKeepsFestivalSpan:
    """The staged row's end_date was dropped on approval, so every scraped
    festival became a one-night event — which then defeated the end_date
    handling in upcoming_filter(), the calendar grouping and the ICS export.
    """

    def _stage(self, start, end):
        rec = ScrapedEvent(
            source="petzi",
            url=f"https://example.test/{start}",
            title="Three Day Festival",
            start_date=start,
            end_date=end,
            venue_name="Fest Ground",
            city="Bern",
            postal_code="3000",
            status=ScrapedEvent.STATUS_PENDING,
        )
        db.session.add(rec)
        db.session.commit()
        return rec

    def _approve(self, client, rec):
        return client.post(
            "/queue",
            data={"scraped_id": str(rec.id), "confirm_same_date": "1"},
            follow_redirects=True,
        )

    def test_multi_day_span_survives_approval(self, client, admin, login):
        login(admin)
        start = date.today() + timedelta(days=20)
        rec = self._stage(start, start + timedelta(days=2))

        self._approve(client, rec)

        ev = Event.query.filter_by(name="Three Day Festival").one()
        assert ev.end_date == start + timedelta(days=2)
        assert ev.is_festival is True

    def test_single_day_row_is_not_marked_a_festival(self, client, admin, login):
        login(admin)
        start = date.today() + timedelta(days=21)
        # A source echoing start_date back as end_date must not produce a
        # "festival" that ends the day it starts.
        rec = self._stage(start, start)

        self._approve(client, rec)

        ev = Event.query.filter_by(name="Three Day Festival").one()
        assert ev.end_date is None
        assert ev.is_festival is False

    def test_absurdly_late_end_date_is_dropped(self, client, admin, login):
        login(admin)
        start = date.today() + timedelta(days=23)
        rec = self._stage(start, date(9999, 12, 31))

        self._approve(client, rec)

        ev = Event.query.filter_by(name="Three Day Festival").one()
        assert ev.end_date is None

    def test_end_date_override_wins(self, client, admin, login):
        login(admin)
        start = date.today() + timedelta(days=22)
        rec = self._stage(start, None)

        client.post(
            "/queue",
            data={
                "scraped_id": str(rec.id),
                "confirm_same_date": "1",
                "override_end_date": (start + timedelta(days=4)).isoformat(),
            },
            follow_redirects=True,
        )

        ev = Event.query.filter_by(name="Three Day Festival").one()
        assert ev.end_date == start + timedelta(days=4)
        assert ev.is_festival is True


class TestRejectingAnAlreadyResolvedRow:
    def test_published_row_cannot_be_flipped_to_rejected(
        self, client, admin, login, make_event
    ):
        """A stale queue tab or a double-submit could mark a published row
        'rejected' while approved_event_id still pointed at the live Event.
        """
        login(admin)
        event = make_event(name="Already Live")
        rec = ScrapedEvent(
            source="petzi",
            url="https://example.test/published",
            title="Already Live",
            start_date=date.today() + timedelta(days=5),
            status=ScrapedEvent.STATUS_PUBLISHED,
            approved_event_id=event.id,
        )
        db.session.add(rec)
        db.session.commit()

        resp = client.post(f"/queue/{rec.id}/delete", data={}, follow_redirects=True)

        assert resp.status_code == 200
        assert b"already been resolved" in resp.data
        assert rec.status == ScrapedEvent.STATUS_PUBLISHED
        assert rec.approved_event_id == event.id
