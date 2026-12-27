"""Public-facing pages: calendar, contact, accessibility, i18n, errors."""

from datetime import date, datetime, time, timedelta

import pytest

from diytracker.models import VenueAccessibility, db, utcnow


class TestCalendar:
    def test_calendar_renders_upcoming_events(self, client, make_event):
        make_event(name="Upcoming Gig", days_from_now=5)
        resp = client.get("/")
        assert resp.status_code == 200
        assert b"Upcoming Gig" in resp.data

    def test_calendar_event_items_carry_filter_tags(self, client, make_event):
        # The filter modal reads data-tags off every .event-item; the shared
        # event-cards partial must keep emitting them.
        make_event(name="Tagged Gig", genre="Punk", days_from_now=5)
        html = client.get("/").data.decode()
        assert "data-tags=" in html
        assert 'class="event-item' in html

    def test_event_card_is_keyboard_and_screen_reader_usable(self, client, make_event):
        # Title is a heading linking to the event page; the expand control is
        # a real button wired to the details region it opens.
        ev = make_event(name="A11y Gig", days_from_now=5)
        html = client.get("/").data.decode()
        assert f'<a href="/events/{ev.id}/"' in html
        assert "<h3 " in html and "A11y Gig</a></h3>" in html
        assert 'class="event-toggle' in html
        assert f'aria-expanded="false" aria-controls="details-{ev.id}"' in html
        assert f'class="event-details-wrap" id="details-{ev.id}"' in html

    def test_event_card_headings_nest_under_existing_h2(self, client, make_event):
        # Search already has an h2 ("N events found"), so the cards' date
        # headers drop to h3 and event titles to h4.
        make_event(name="Searchable Gig", days_from_now=5)
        html = client.get("/search?q=Searchable").data.decode()
        assert "Searchable Gig</a></h4>" in html

    def test_filter_modal_is_an_accessible_dialog(self, client, make_event):
        make_event(days_from_now=5)
        html = client.get("/").data.decode()
        assert (
            'id="filter-modal" role="dialog" aria-modal="true" '
            'aria-labelledby="filter-title"'
        ) in html
        assert 'id="filter-title"' in html
        assert 'aria-controls="filter-modal" aria-expanded="false"' in html

    def test_calendar_renders_one_date_card_per_populated_date(
        self, client, make_event
    ):
        # The partial iterates grouped_events directly; days with no events
        # must not produce an empty card. Two events share one date, so three
        # events across two dates give exactly two cards.
        make_event(name="Gig One", days_from_now=5)
        make_event(name="Gig Two", days_from_now=5)
        make_event(name="Gig Three", days_from_now=12)
        html = client.get("/").data.decode()
        assert html.count('class="date-card') == 2
        assert html.count('class="event-item') == 3

    def test_festival_appears_on_every_day_it_runs(self, client, make_event):
        from datetime import datetime, timedelta

        # A three-day festival gets a card on each of its days, not just the
        # opening one.
        start = datetime.now() + timedelta(days=5)
        make_event(
            name="Multi Day Fest",
            days_from_now=5,
            end_date=(start + timedelta(days=2)).date(),
        )
        html = client.get("/").data.decode()
        assert html.count('class="date-card') == 3
        assert html.count('class="event-item') == 3

    def test_ongoing_festival_stays_listed_after_it_starts(self, client, make_event):
        from datetime import datetime, timedelta

        # Started yesterday, ends tomorrow: the past day is dropped but the
        # remaining days must still show — even across a month boundary.
        end = (datetime.now() + timedelta(days=1)).date()
        make_event(name="Running Fest", days_from_now=-1, end_date=end)
        html = client.get("/").data.decode()
        assert "Running Fest" in html
        assert html.count('class="date-card') == 2
        assert html.count('class="event-item') == 2

    def test_calendar_omits_days_already_past_this_month(self, client, make_event):
        # The query window opens on the 1st of the current month, so past days
        # reach the template and have to be filtered out there.
        make_event(name="Yesterday Gig", days_from_now=-1)
        html = client.get("/").data.decode()
        assert "Yesterday Gig" not in html
        assert 'class="date-card' not in html

    def test_calendar_sets_cache_headers_for_anonymous(self, client):
        resp = client.get("/")
        assert "public" in resp.headers.get("Cache-Control", "")
        assert resp.headers.get("ETag")
        # The URL alone decides the language, so caches needn't key on it.
        assert "Accept-Language" not in resp.headers.get("Vary", "")

    def test_calendar_not_cached_for_logged_in_user(self, client, make_user, login):
        login(make_user())
        resp = client.get("/")
        # Logged-in users bypass the public cache headers entirely.
        assert "public" not in resp.headers.get("Cache-Control", "")

    def test_flash_messages_are_not_cached(self, client, app):
        """A rendered flash must never reach the next visitor, here or in a
        shared HTTP cache."""
        with client.session_transaction() as sess:
            sess["_flashes"] = [("message", "UNIQUE-FLASH-XYZ")]
        resp = client.get("/")
        assert b"UNIQUE-FLASH-XYZ" in resp.data
        assert "public" not in resp.headers.get("Cache-Control", "")
        fresh = app.test_client()
        resp2 = fresh.get("/")
        assert resp2.status_code == 200
        assert b"UNIQUE-FLASH-XYZ" not in resp2.data


class TestContactForm:
    def test_successful_submission_sends_email(self, client, monkeypatch):
        sent = {}

        def fake_send(name, email, message):
            sent["args"] = (name, email, message)

        monkeypatch.setattr(
            "diytracker.blueprints.public.send_contact_email", fake_send
        )
        resp = client.post(
            "/en/about",
            data={
                "name": "Alice",
                "email": "alice@example.com",
                "message": "I would like to help out with the project.",
            },
            follow_redirects=True,
        )
        assert sent["args"][0] == "Alice"
        assert b"get back to you" in resp.data

    def test_honeypot_blocks_send(self, client, monkeypatch):
        called = {"sent": False}
        monkeypatch.setattr(
            "diytracker.blueprints.public.send_contact_email",
            lambda *a: called.__setitem__("sent", True),
        )
        resp = client.post(
            "/en/about",
            data={
                "name": "Bot",
                "email": "bot@example.com",
                "message": "spam spam spam spam",
                "website": "http://spam.example",  # honeypot filled
            },
            follow_redirects=True,
        )
        assert called["sent"] is False
        # And the bot is told nothing. A Length(max=0) on the honeypot field
        # used to fail form validation instead, which both skipped the view's
        # honeypot branch (so nothing was logged) and re-rendered the form
        # with an error naming the one field a bot had to leave blank.
        assert b"get back to you" in resp.data

    def test_honeypot_hit_is_logged(self, client, monkeypatch):
        logged = []
        monkeypatch.setattr(
            "diytracker.blueprints.public.send_contact_email", lambda *a: None
        )

        class _Logger:
            def info(self, msg, *args):
                logged.append(msg % args if args else msg)

        logger = _Logger()
        monkeypatch.setattr(
            "diytracker.blueprints.public._get_contact_logger", lambda: logger
        )
        client.post(
            "/about",
            data={
                "name": "Bot",
                "email": "bot@example.com",
                "message": "spam spam spam spam",
                "website": "http://spam.example",
            },
            follow_redirects=True,
        )
        assert any(line.startswith("honeypot ") for line in logged)

    def test_send_failure_is_handled_gracefully(self, client, monkeypatch):
        def boom(*a):
            raise RuntimeError("SMTP down")

        monkeypatch.setattr("diytracker.blueprints.public.send_contact_email", boom)
        resp = client.post(
            "/en/about",
            data={
                "name": "Alice",
                "email": "alice@example.com",
                "message": "A genuine message about collaborating.",
            },
            follow_redirects=True,
        )
        assert b"could not be sent" in resp.data


class TestAccessibilityForm:
    def test_form_404_for_bad_token(self, client):
        assert client.get("/accessibility/nope").status_code == 404

    def test_submitting_creates_accessibility_record(self, client, make_venue):
        venue = make_venue()
        venue.generate_accessibility_token()
        db.session.commit()
        token = venue.accessibility_token

        resp = client.post(
            f"/accessibility/{token}",
            data={
                "step_free_entrance": "yes",
                "accessible_toilet": "partial",
            },
            follow_redirects=True,
        )
        assert resp.status_code == 200
        rec = VenueAccessibility.query.filter_by(venue_id=venue.id).one()
        assert rec.step_free_entrance == "yes"
        assert rec.accessible_toilet == "partial"
        assert rec.updated_at is not None

    def test_public_accessibility_page(self, client, make_venue):
        venue = make_venue()
        assert client.get(f"/venues/{venue.id}/accessibility").status_code == 200

    def test_public_accessibility_page_404(self, client):
        assert client.get("/venues/9999/accessibility").status_code == 404


class TestI18n:
    @pytest.mark.parametrize("page", ["impressum", "agb", "datenschutz"])
    def test_legal_pages_render_for_valid_lang(self, client, page):
        assert client.get(f"/de/{page}").status_code == 200

    def test_legal_page_404_for_bad_lang(self, client):
        assert client.get("/xx/impressum").status_code == 404


class TestErrorHandlers:
    def test_404_uses_custom_template(self, client):
        # Single-segment paths hit the canton-slug route's slash redirect
        # first, so follow redirects to reach the final 404.
        resp = client.get("/this-route-does-not-exist", follow_redirects=True)
        assert resp.status_code == 404


class TestEventPage:
    def test_event_page_renders(self, client, make_event):
        ev = make_event(name="Doom Night")
        resp = client.get(f"/events/{ev.id}/")
        assert resp.status_code == 200
        assert b"Doom Night" in resp.data
        assert b"Kasheme" in resp.data

    def test_event_is_past_only_once_its_last_day_is_over(self, client, make_event):
        # Stored at midnight, as the forms and the queue do.
        today = datetime.combine(date.today(), time.min)
        yesterday = today - timedelta(days=1)
        notice = b"This event has already taken place."
        tonight = make_event(name="Tonight Show")
        tonight.date = today
        closing = make_event(name="Closing Day", end_date=today.date())
        closing.date = yesterday
        over = make_event(name="Last Night")
        over.date = yesterday
        db.session.commit()

        assert notice not in client.get(f"/en/events/{tonight.id}/").data
        assert notice not in client.get(f"/en/events/{closing.id}/").data
        assert notice in client.get(f"/en/events/{over.id}/").data
        # The listings follow the same rule.
        listing = client.get("/calendar.ics").data
        assert b"Tonight Show" in listing
        assert b"Closing Day" in listing
        assert b"Last Night" not in listing

    def test_event_page_404_for_missing_event(self, client):
        assert client.get("/events/9999/").status_code == 404

    def test_event_page_includes_json_ld(self, client, make_event):
        ev = make_event()
        resp = client.get(f"/events/{ev.id}/")
        assert b"application/ld+json" in resp.data
        assert b'"MusicEvent"' in resp.data

    def test_event_page_og_image_uses_flyer(self, client, make_event):
        ev = make_event(name="Doom Night", flyer="static/uploads/test.jpg")
        resp = client.get(f"/events/{ev.id}/")
        html = resp.data.decode()
        date_str = ev.date.strftime("%d.%m.%Y")
        assert (
            f'property="og:title" content="Doom Night · Zürich · {date_str} · diytracker.ch"'
            in html
        )
        assert (
            'property="og:image" content="http://localhost/static/uploads/test.jpg"'
            in html
        )

    def test_event_page_og_image_falls_back_to_banner(self, client, make_event):
        ev = make_event()
        resp = client.get(f"/events/{ev.id}/")
        assert (
            'property="og:image" content="http://localhost/static/img/banner.webp"'
            in resp.data.decode()
        )

    def test_unsafe_ticket_link_is_not_rendered_as_anchor(self, client, make_event):
        ev = make_event(ticket_link="javascript:alert(1)")
        resp = client.get(f"/events/{ev.id}/")
        assert resp.status_code == 200
        assert b'href="javascript' not in resp.data

    def test_calendar_card_links_to_event_page(self, client, make_event):
        ev = make_event()
        resp = client.get("/en/")
        assert f'href="/en/events/{ev.id}/"'.encode() in resp.data

    def test_event_page_points_to_contact_when_no_accessibility_info(
        self, client, make_event
    ):
        ev = make_event()
        resp = client.get(f"/en/events/{ev.id}/")
        assert b"No accessibility info for this venue yet." in resp.data
        assert b'href="/en/about"' in resp.data

    def test_event_page_links_accessibility_report_when_info_exists(
        self, client, make_venue, make_event
    ):
        venue = make_venue()
        db.session.add(
            VenueAccessibility(
                venue_id=venue.id, step_free_entrance="yes", updated_at=utcnow()
            )
        )
        db.session.commit()
        ev = make_event(venue=venue)
        resp = client.get(f"/events/{ev.id}/")
        assert f"/venues/{venue.id}/accessibility".encode() in resp.data

    def test_event_page_never_exposes_accessibility_token(
        self, client, make_venue, make_event
    ):
        venue = make_venue()
        venue.generate_accessibility_token()
        db.session.commit()
        ev = make_event(venue=venue)
        resp = client.get(f"/events/{ev.id}/")
        assert venue.accessibility_token.encode() not in resp.data


class TestVenuePage:
    def test_venue_page_renders_with_upcoming_events(
        self, client, make_venue, make_event
    ):
        venue = make_venue(coords="47.37,8.54")
        ev = make_event(name="Doom Night", venue=venue)
        resp = client.get(f"/en/venues/{venue.id}/")
        assert resp.status_code == 200
        assert b"Kasheme" in resp.data
        assert b"Doom Night" in resp.data
        assert f'href="/en/events/{ev.id}/"'.encode() in resp.data
        assert b"venue-mini-map" in resp.data
        assert b'"MusicVenue"' in resp.data

    def test_venue_page_404_for_missing_venue(self, client):
        assert client.get("/venues/9999/").status_code == 404

    def test_venue_page_empty_state_and_no_map_without_coords(
        self, client, make_venue, make_event
    ):
        venue = make_venue()
        make_event(venue=venue, days_from_now=-10)  # past event stays hidden
        resp = client.get(f"/en/venues/{venue.id}/")
        assert resp.status_code == 200
        assert b"No upcoming events at this venue." in resp.data
        assert b"venue-mini-map" not in resp.data

    def test_venue_page_links_accessibility_report_when_info_exists(
        self, client, make_venue
    ):
        venue = make_venue()
        db.session.add(
            VenueAccessibility(
                venue_id=venue.id, step_free_entrance="yes", updated_at=utcnow()
            )
        )
        db.session.commit()
        resp = client.get(f"/venues/{venue.id}/")
        assert f"/venues/{venue.id}/accessibility".encode() in resp.data

    def test_venue_page_never_exposes_accessibility_token(self, client, make_venue):
        venue = make_venue()
        venue.generate_accessibility_token()
        db.session.commit()
        resp = client.get(f"/venues/{venue.id}/")
        assert venue.accessibility_token.encode() not in resp.data


class TestVenueMap:
    def test_map_includes_venues_without_upcoming_shows(
        self, client, make_venue, make_event
    ):
        active = make_venue(name="Active Hall", coords="47.37,8.54")
        make_event(venue=active)
        quiet = make_venue(name="Quiet Hall", plz="8002", coords="46.94,7.44")
        resp = client.get("/map")
        html = resp.data.decode()
        assert "Active Hall" in html
        assert "Quiet Hall" in html
        assert f'"id": {active.id}' in html
        assert f'"id": {quiet.id}' in html

    def test_map_skips_venues_outside_switzerland_or_without_coords(
        self, client, make_venue
    ):
        make_venue(name="Vienna Hall", coords="48.21,16.37")
        make_venue(name="No Coords Hall", plz="8002")
        resp = client.get("/map")
        assert b"Vienna Hall" not in resp.data
        assert b"No Coords Hall" not in resp.data


class TestSitemap:
    def test_sitemap_lists_static_and_event_pages(self, client, make_event):
        ev = make_event()
        resp = client.get("/sitemap.xml")
        assert resp.status_code == 200
        assert resp.mimetype == "application/xml"
        assert f"/events/{ev.id}/".encode() in resp.data
        assert b"/de/impressum" in resp.data
        assert b"/de/agb" in resp.data
        assert b"/de/datenschutz" in resp.data
        assert b"<urlset" in resp.data

    def test_sitemap_includes_only_venues_with_accessibility_info(
        self, client, make_venue
    ):
        from datetime import datetime

        with_info = make_venue(name="Accessible Hall")
        without_info = make_venue(name="Plain Hall", plz="8002")
        db.session.add(
            VenueAccessibility(venue_id=with_info.id, updated_at=datetime.now())
        )
        db.session.commit()
        resp = client.get("/sitemap.xml")
        assert f"/venues/{with_info.id}/accessibility".encode() in resp.data
        assert f"/venues/{without_info.id}/accessibility".encode() not in resp.data
        # Venue pages themselves are listed for every venue.
        assert f"/venues/{with_info.id}/<".encode() in resp.data
        assert f"/venues/{without_info.id}/<".encode() in resp.data


class TestArchive:
    def test_index_lists_months_with_past_events(self, client, make_event):
        past = make_event(name="Bygone Fest", days_from_now=-40)
        resp = client.get("/archive/")
        assert resp.status_code == 200
        month_url = f"/archive/{past.date.year}/{past.date.month}/"
        assert month_url.encode() in resp.data

    def test_index_renders_empty_state(self, client):
        resp = client.get("/en/archive/")
        assert resp.status_code == 200
        assert b"Nothing in the archive yet." in resp.data

    def test_month_page_lists_only_past_events(self, client, make_event):
        past = make_event(name="Bygone Show", days_from_now=-3)
        # An upcoming event in the very same month must not appear.
        upcoming = make_event(name="Future Show", days_from_now=20)
        resp = client.get(f"/archive/{past.date.year}/{past.date.month}/")
        assert resp.status_code == 200
        assert b"Bygone Show" in resp.data
        if (upcoming.date.year, upcoming.date.month) == (
            past.date.year,
            past.date.month,
        ):
            assert b"Future Show" not in resp.data

    def test_month_without_past_events_404s(self, client, make_event):
        make_event(days_from_now=-40)
        assert client.get("/archive/1999/1/").status_code == 404
        assert client.get("/archive/2026/13/").status_code == 404

    def test_upcoming_events_do_not_create_archive_months(self, client, make_event):
        upcoming = make_event(days_from_now=30)
        url = f"/archive/{upcoming.date.year}/{upcoming.date.month}/"
        assert client.get(url).status_code == 404

    def test_footer_links_the_archive(self, client):
        resp = client.get("/en/about")
        assert b'href="/en/archive/"' in resp.data

    def test_sitemap_includes_archive_pages(self, client, make_event):
        past = make_event(days_from_now=-40)
        resp = client.get("/sitemap.xml")
        assert b"/archive/<" in resp.data or b"/archive/</loc>" in resp.data
        month_url = f"/archive/{past.date.year}/{past.date.month}/"
        assert month_url.encode() in resp.data

    def test_honeypot_route_is_untouched(self, client, app):
        """Regression: the real archive must not displace the scrape-detection
        honeypot at /events/archive/ (which fake-404s with status 200)."""
        from flask import url_for

        resp = client.get("/events/archive/")
        assert resp.status_code == 200
        assert b"404" in resp.data
        with app.test_request_context():
            # lang_prefix=None pins the default-locale URL (g.locale may
            # still be 'en' from the client request in this shared context).
            assert url_for("public.archive_index", lang_prefix=None) == "/archive/"
            # The honeypot is never localized, so no prefix regardless of locale.
            assert url_for("public.events_archive") == "/events/archive/"

    def test_archive_slug_is_reserved_for_cantons(self):
        from diytracker.services.seo import RESERVED_SLUGS

        assert "archive" in RESERVED_SLUGS


class TestHelpPage:
    def test_help_page_renders_german_for_the_default_locale(self, client):
        # The bare URL is German even though the test client prefers English.
        resp = client.get("/help")
        assert resp.status_code == 200
        assert "Labels anlegen und verwalten" in resp.data.decode()

    def test_help_page_renders_each_locale(self, client):
        expected = {
            "/en/help": "Creating and managing labels",
            "/fr/help": "Créer et gérer un label",
            "/it/help": "Creare e gestire un'etichetta",
        }
        for path, heading in expected.items():
            html = client.get(path).data.decode()
            assert heading in html, path

    def test_every_linked_anchor_exists(self, client):
        # The backstage pages deep-link into the help page; a renamed section
        # id would leave them pointing at nothing.
        import re

        from diytracker.paths import TEMPLATES_DIR

        anchors = set()
        for template in TEMPLATES_DIR.rglob("*.html"):
            source = template.read_text(encoding="utf-8")
            if "_partials/help_link.html" not in source:
                continue
            anchors.update(re.findall(r"help_anchor\s*=\s*'([^']+)'", source))

        assert anchors
        for locale_path in ("/help", "/en/help", "/fr/help", "/it/help"):
            html = client.get(locale_path).data.decode()
            for anchor in anchors:
                assert f'id="{anchor}"' in html, (locale_path, anchor)

    def test_sitemap_includes_help_page(self, client):
        assert b"/help" in client.get("/sitemap.xml").data


class TestLabelPage:
    def test_label_page_lists_upcoming_event(
        self, client, make_user, make_label, make_event
    ):
        label = make_label(make_user(is_promoter=True))
        make_event(name="Label Show", label_id=label.id)
        make_event(name="Unrelated Show")
        resp = client.get(f"/label/{label.slug}/")
        assert resp.status_code == 200
        assert b"Label Show" in resp.data
        assert b"Unrelated Show" not in resp.data
        assert label.name.encode() in resp.data

    def test_label_page_uses_calendar_cards(
        self, client, make_user, make_label, make_event
    ):
        label = make_label(make_user(is_promoter=True))
        make_event(name="Label Show", label_id=label.id)
        html = client.get(f"/label/{label.slug}/").data.decode()
        assert 'class="date-card' in html
        assert 'class="event-item' in html

    def test_label_page_renders_description(self, client, make_user, make_label):
        label = make_label(make_user(is_promoter=True))
        label.description = "Basement shows since 2019."
        db.session.commit()
        html = client.get(f"/label/{label.slug}/").data.decode()
        assert "Basement shows since 2019." in html

    def test_label_page_without_events_stays_live(self, client, make_user, make_label):
        label = make_label(make_user(is_promoter=True))
        resp = client.get(f"/en/label/{label.slug}/")
        assert resp.status_code == 200
        assert b"No upcoming shows yet" in resp.data

    def test_unknown_label_404s(self, client):
        assert client.get("/label/nope/").status_code == 404

    def test_label_meta_description_matches_json_ld(
        self, client, make_user, make_label, make_event
    ):
        # Both used to be written out by hand in two places and had drifted.
        # They now come from one page_description built in the view.
        import json
        import re

        label = make_label(make_user(is_promoter=True))
        make_event(name="Label Show", label_id=label.id)
        html = client.get(f"/en/label/{label.slug}/").data.decode()

        meta = re.search(r'<meta name="description" content="([^"]*)"', html).group(1)
        ld = json.loads(
            re.search(
                r'<script type="application/ld\+json"[^>]*>(.*?)</script>',
                html,
                re.DOTALL,
            ).group(1)
        )
        assert meta == ld["description"]
        assert "accessibility info" in meta

    def test_sitemap_includes_label_pages(self, client, make_user, make_label):
        label = make_label(make_user(is_promoter=True))
        resp = client.get("/sitemap.xml")
        assert f"/label/{label.slug}/".encode() in resp.data

    def test_label_slug_is_reserved_for_cantons(self):
        from diytracker.services.seo import RESERVED_SLUGS

        assert "label" in RESERVED_SLUGS
        assert "promoter" in RESERVED_SLUGS


class TestDisplayFontPreload:
    PRELOAD = 'as="font" type="font/woff2" href="/static/fonts/MISPROJECT.woff2'

    def test_calendar_and_event_page_preload_display_font(self, client, make_event):
        ev = make_event()
        assert self.PRELOAD in client.get("/").data.decode()
        assert self.PRELOAD in client.get(f"/events/{ev.id}/").data.decode()

    def test_other_pages_do_not(self, client):
        resp = client.get("/about")
        assert resp.status_code == 200
        assert self.PRELOAD not in resp.data.decode()


class TestNavigation:
    def test_header_has_language_switcher_not_login_or_about(self, client):
        html = client.get("/").data.decode()
        header = html[html.index("<nav") : html.index("</nav>")]
        assert 'hreflang="fr"' in header
        assert "/login" not in header
        assert "/about" not in header

    def test_footer_has_login_and_about(self, client):
        html = client.get("/").data.decode()
        footer = html[html.index("<footer") :]
        assert "/login" in footer
        assert "/about" in footer
        # The footer keeps its own language switcher too.
        assert 'hreflang="fr"' in footer


class TestEndDateLimits:
    """A mistyped end year rendered a 334 MB homepage, or a 500."""

    @pytest.mark.parametrize(
        ("days", "ok"), [(-1, False), (0, True), (60, True), (61, False)]
    )
    def test_form_checks_the_end_date(self, app, days, ok):
        from werkzeug.datastructures import MultiDict

        from diytracker.forms import EventForm

        start = date(2027, 5, 1)
        with app.test_request_context():
            form = EventForm(
                formdata=MultiDict(
                    {
                        "date": start.isoformat(),
                        "end_date": (start + timedelta(days=days)).isoformat(),
                    }
                )
            )
            form.label_id.choices = [("", "")]
            form.validate()
            assert ("end_date" not in form.errors) is ok

    def test_calendar_survives_a_stored_far_future_end_date(self, client, make_event):
        event = make_event(name="Endless Fest")
        event.end_date = date(9999, 12, 31)
        db.session.commit()
        resp = client.get("/")
        assert resp.status_code == 200
        assert resp.get_data(as_text=True).count('class="date-card') <= 61
