"""Model-level integration tests.

Focus on behaviour the models add on top of the ORM: event genres, password
hashing, and token generation.
"""

from datetime import datetime

import pytest
from sqlalchemy.exc import IntegrityError

from diytracker.models import Event, EventGenre, ScrapedEvent, Submitter, db


class TestEventGenres:
    """Events link to Genre rows through event_genre."""

    def test_links_keep_their_order(self, make_event):
        ev = make_event(genre="Hardcore, Black Metal, Punk")
        assert ev.genre_names == "Hardcore, Black Metal, Punk"
        assert ev.parent_genre_names == ["Metal", "Hardcore", "Punk"]

    def test_setting_genres_again_reuses_and_reorders(self, make_event):
        from diytracker.services.genre_catalog import resolve_genres, set_event_genres

        ev = make_event(genre="Punk, Metal")
        set_event_genres(ev, resolve_genres("Metal, Techno"))
        db.session.commit()
        assert ev.genre_names == "Metal, Techno"
        assert EventGenre.query.filter_by(event_id=ev.id).count() == 2

    def test_noise_only_gives_no_genres(self, make_event):
        ev = make_event(genre="Concert")
        assert ev.genres == []
        assert ev.genre_names == ""
        assert ev.parent_genre_names == []

    def test_deleting_the_event_deletes_its_links(self, make_event):
        ev = make_event(genre="Punk")
        db.session.delete(ev)
        db.session.commit()
        assert EventGenre.query.count() == 0

    def test_database_refuses_deleting_a_genre_in_use(self, make_event):
        make_event(genre="Punk")
        db.session.commit()
        with pytest.raises(IntegrityError), db.engine.begin() as conn:
            conn.exec_driver_sql("DELETE FROM genre WHERE name = 'Punk'")

    def test_parent_filter(self, make_event):
        from diytracker.services.genre_catalog import parent_filter

        make_event(name="A", genre="Metalcore")
        make_event(name="B", genre="Polka")
        make_event(name="C", genre="Techno")
        names = lambda parent: [  # noqa: E731
            e.name for e in Event.query.filter(parent_filter(parent))
        ]
        assert names("Hardcore") == ["A"]
        assert names("Other") == ["B"]
        assert names("Metal") == []


class TestSubmitter:
    def test_password_roundtrip(self, app):
        u = Submitter(email="a@b.com")
        u.set_password("hunter2")
        assert u.check_password("hunter2") is True
        assert u.check_password("wrong") is False

    def test_check_password_without_hash(self, app):
        u = Submitter(email="a@b.com")
        assert u.check_password("anything") is False

    def test_default_submission_code_is_unique(self, app):
        u1, u2 = Submitter(email="a@b.com"), Submitter(email="c@d.com")
        assert u1.submission_code and u2.submission_code
        assert u1.submission_code != u2.submission_code

    def test_invite_token_lifecycle(self, app):
        u = Submitter(email="a@b.com")
        token = u.generate_invite_token()
        assert token and u.invite_token == token
        assert u.invite_token_expiry > datetime.now()
        u.clear_invite_token()
        assert u.invite_token is None and u.invite_token_expiry is None


class TestScrapedEvent:
    def test_url_unique_constraint(self, app):
        db.session.add(ScrapedEvent(url="https://example.com/gig"))
        db.session.commit()
        db.session.add(ScrapedEvent(url="https://example.com/gig"))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


class TestVenue:
    def test_accessibility_token_generation(self, make_venue):
        venue = make_venue()
        assert venue.accessibility_token is None
        token = venue.generate_accessibility_token()
        assert token and venue.accessibility_token == token
