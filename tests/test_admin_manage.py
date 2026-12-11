"""Admin pages moved over from the diytracker-admin TUI: labels, duplicate
venues and events, and non-admin accounts."""

import pytest
from conftest import BrokenSMTP

from diytracker.models import (
    ActionLog,
    Event,
    EventDailyViews,
    Label,
    ScrapedEvent,
    Submitter,
    UrlRedirect,
    Venue,
    db,
)

ADMIN_PAGES = [
    ("get", "/admin/labels"),
    ("post", "/admin/labels"),
    ("get", "/admin/dedup/venues"),
    ("post", "/admin/dedup/venues/merge"),
    ("get", "/admin/dedup/events"),
    ("post", "/admin/dedup/events/merge"),
    ("get", "/admin/accounts"),
    ("post", "/admin/accounts"),
]


@pytest.mark.parametrize(("method", "path"), ADMIN_PAGES)
def test_non_admins_are_refused(client, login, make_user, method, path):
    login(make_user(is_promoter=True))
    response = getattr(client, method)(path)
    assert response.status_code == 403


@pytest.mark.parametrize(
    "path", [path for method, path in ADMIN_PAGES if method == "get"]
)
def test_admin_pages_load(client, login, admin, path):
    login(admin)
    assert client.get(path).status_code == 200


# --- Labels ------------------------------------------------------------------


@pytest.fixture
def promoter(make_user):
    return make_user(email="promo@example.com", is_promoter=True)


class TestLabels:
    def test_create_for_a_promoter(self, client, login, admin, promoter):
        login(admin)
        client.post(
            "/admin/labels",
            data={"name": "Noise Coop", "promoter_email": "PROMO@example.com"},
        )
        label = Label.query.filter_by(name="Noise Coop").one()
        assert label.promoter_id == promoter.id
        log = ActionLog.query.filter_by(action="label.create").one()
        assert log.actor == admin.email

    def test_owner_must_be_a_promoter(self, client, login, admin, make_user):
        login(admin)
        make_user(email="plain@example.com")
        response = client.post(
            "/admin/labels",
            data={"name": "Noise Coop", "promoter_email": "plain@example.com"},
            follow_redirects=True,
        )
        assert b"is not a promoter" in response.data
        assert Label.query.count() == 0

    def test_duplicate_name_refused(self, client, login, admin, promoter, make_label):
        login(admin)
        make_label(promoter, name="Noise Coop")
        client.post(
            "/admin/labels",
            data={"name": "noise coop", "promoter_email": promoter.email},
        )
        assert Label.query.count() == 1

    def test_rename_and_reassign(
        self, client, login, admin, promoter, make_user, make_label
    ):
        login(admin)
        label = make_label(promoter, name="Old Name")
        other = make_user(email="other@example.com", is_promoter=True)
        client.post(
            f"/admin/labels/{label.id}",
            data={
                "name": "New Name",
                "description": "",
                "promoter_email": other.email,
            },
        )
        db.session.refresh(label)
        assert label.name == "New Name"
        assert label.slug == "new-name"
        assert label.promoter_id == other.id
        log = ActionLog.query.filter_by(action="label.edit").one()
        assert "reassigned" in log.detail
        assert log.actor == admin.email

    def test_search_covers_name_slug_and_owner(
        self, client, login, admin, promoter, make_label
    ):
        login(admin)
        make_label(promoter, name="Kaputt Records")
        make_label(promoter, name="Sunny Tapes")
        from diytracker.services.labels import list_labels

        assert [label.name for label, _n in list_labels("kaputt")] == ["Kaputt Records"]
        assert [label.name for label, _n in list_labels("sunny-tapes")] == [
            "Sunny Tapes"
        ]
        assert len(list_labels("promo@example")) == 2
        page = client.get("/admin/labels?q=sunny").get_data(as_text=True)
        assert "Sunny Tapes" in page and "Kaputt Records" not in page

    def test_delete_detaches_events(
        self, client, login, admin, promoter, make_label, make_event
    ):
        login(admin)
        label = make_label(promoter)
        event = make_event(label_id=label.id)
        client.post(f"/admin/labels/{label.id}/delete")
        assert Label.query.count() == 0
        assert db.session.get(Event, event.id).label_id is None
        log = ActionLog.query.filter_by(action="label.delete").one()
        assert "detached_events=1" in log.detail


# --- Duplicate venues and events ---------------------------------------------


class TestVenueMerge:
    def test_scan_lists_same_name_venues(self, client, login, admin, make_venue):
        login(admin)
        make_venue(name="Kasheme")
        make_venue(name="KASHEME")
        response = client.get("/admin/dedup/venues")
        assert response.status_code == 200
        assert b"Review merge" in response.data

    def test_confirm_shows_preview(self, client, login, admin, make_venue, make_event):
        login(admin)
        keep = make_venue(name="Kasheme")
        lose = make_venue(name="Kasheme ", address="Neue Hard 12")
        make_event(venue=lose)
        response = client.get(
            f"/admin/dedup/venues/confirm?survivor={keep.id}&losers={lose.id}"
        )
        assert response.status_code == 200
        assert b"1 events move" in response.data
        assert b"Neue Hard 12" in response.data

    def test_merge_moves_events_and_redirects(
        self, client, login, admin, make_venue, make_event
    ):
        login(admin)
        keep = make_venue(name="Kasheme")
        lose = make_venue(name="Kasheme", address="Neue Hard 12")
        event = make_event(venue=lose)
        client.post(
            "/admin/dedup/venues/merge",
            data={"survivor": keep.id, "losers": str(lose.id)},
        )
        assert db.session.get(Venue, lose.id) is None
        assert db.session.get(Event, event.id).venue_id == keep.id
        assert db.session.get(Venue, keep.id).address == "Neue Hard 12"
        assert UrlRedirect.query.filter_by(kind="venue", old_id=lose.id).one()
        log = ActionLog.query.filter_by(action="venue.merge").one()
        assert "Neue Hard 12" in log.detail
        assert log.actor == admin.email

    def test_stale_merge_is_refused(self, client, login, admin, make_venue):
        login(admin)
        keep = make_venue(name="Kasheme")
        response = client.post(
            "/admin/dedup/venues/merge",
            data={"survivor": keep.id, "losers": "99999"},
            follow_redirects=True,
        )
        assert b"already merged" in response.data
        assert db.session.get(Venue, keep.id) is not None

    @pytest.mark.parametrize("losers", ["", "abc", "SELF"])
    def test_malformed_ids_are_refused(self, client, login, admin, make_venue, losers):
        login(admin)
        keep = make_venue(name="Kasheme")
        losers = str(keep.id) if losers == "SELF" else losers
        client.post(
            "/admin/dedup/venues/merge",
            data={"survivor": keep.id, "losers": losers},
        )
        assert db.session.get(Venue, keep.id) is not None
        assert ActionLog.query.filter_by(action="venue.merge").count() == 0


class TestEventMerge:
    def _pair(self, make_event):
        venue_event = make_event(
            name="Punk Night Mega Show", ticket_link="https://example.com/t"
        )
        dup = make_event(name="Punk Night Mega Show Zurich", venue=venue_event.venue)
        dup.date = venue_event.date
        db.session.commit()
        return venue_event, dup

    def test_scan_finds_pair(self, client, login, admin, make_event):
        login(admin)
        self._pair(make_event)
        response = client.get("/admin/dedup/events")
        assert b"suggested" in response.data

    def test_merge_repoints_queue_and_deletes_loser(
        self, client, login, admin, make_event
    ):
        login(admin)
        keep, lose = self._pair(make_event)
        scraped = ScrapedEvent(
            source="metalgigs",
            url="https://metalgigs.ch/konzerte/punk-night",
            title="Punk Night",
            start_date=lose.date.date(),
            venue_name="Hall",
            city="Zürich",
            approved_event_id=lose.id,
        )
        db.session.add(scraped)
        db.session.add(
            EventDailyViews(event_id=lose.id, date=lose.date.date(), hits=3, visitors=2)
        )
        db.session.commit()
        client.post(
            "/admin/dedup/events/merge",
            data={"survivor": keep.id, "losers": str(lose.id)},
        )
        assert db.session.get(Event, lose.id) is None
        assert db.session.get(ScrapedEvent, scraped.id).approved_event_id == keep.id
        assert EventDailyViews.query.filter_by(event_id=lose.id).count() == 0
        assert UrlRedirect.query.filter_by(kind="event", old_id=lose.id).one()
        log = ActionLog.query.filter_by(action="event.merge").one()
        assert f"#{lose.id}" in log.detail
        assert log.actor == admin.email

    def test_stale_merge_is_refused(self, client, login, admin, make_event):
        login(admin)
        keep, lose = self._pair(make_event)
        lose_id = lose.id
        db.session.delete(lose)
        db.session.commit()
        response = client.post(
            "/admin/dedup/events/merge",
            data={"survivor": keep.id, "losers": str(lose_id)},
            follow_redirects=True,
        )
        assert b"already merged" in response.data
        assert db.session.get(Event, keep.id) is not None


# --- Accounts ----------------------------------------------------------------


def _sent_bodies(fake_smtp):
    return [smtp.sent_message.get_content() for smtp in fake_smtp.instances]


class TestAccounts:
    @pytest.mark.parametrize(
        ("kind", "can_submit", "is_promoter"),
        [("band", False, False), ("regular", True, False), ("promoter", True, True)],
    )
    def test_create_sets_flags_and_emails_invite(
        self, client, login, admin, fake_smtp, kind, can_submit, is_promoter
    ):
        login(admin)
        response = client.post(
            "/admin/accounts",
            data={"email": "new@example.com", "kind": kind, "lang": "en"},
            follow_redirects=True,
        )
        user = Submitter.query.filter_by(email="new@example.com").one()
        assert (user.can_submit, user.is_promoter, user.is_admin) == (
            can_submit,
            is_promoter,
            False,
        )
        assert user.password_hash is None
        # The link goes to the account's own address and never to the page.
        assert user.invite_token not in response.get_data(as_text=True)
        assert fake_smtp.instances[0].sent_message["To"] == "new@example.com"
        assert user.invite_token in _sent_bodies(fake_smtp)[0]
        log = ActionLog.query.filter_by(action="account.create").one()
        assert log.actor == admin.email
        assert f"type={kind}" in log.detail

    def test_is_admin_in_the_form_is_ignored(self, client, login, admin, fake_smtp):
        login(admin)
        client.post(
            "/admin/accounts",
            data={
                "email": "sneaky@example.com",
                "kind": "regular",
                "lang": "en",
                "is_admin": "y",
            },
        )
        assert not Submitter.query.filter_by(email="sneaky@example.com").one().is_admin

    def test_admin_type_is_not_a_choice(self, client, login, admin, fake_smtp):
        login(admin)
        client.post(
            "/admin/accounts",
            data={"email": "sneaky@example.com", "kind": "admin", "lang": "en"},
        )
        assert Submitter.query.filter_by(email="sneaky@example.com").first() is None

    def test_duplicate_email_refused(self, client, login, admin, make_user, fake_smtp):
        login(admin)
        make_user(email="taken@example.com")
        response = client.post(
            "/admin/accounts",
            data={"email": "TAKEN@example.com", "kind": "regular", "lang": "en"},
            follow_redirects=True,
        )
        assert b"already an account" in response.data
        assert Submitter.query.count() == 2
        assert fake_smtp.instances == []

    def test_change_type(self, client, login, admin, make_user):
        login(admin)
        user = make_user(email="band@example.com", can_submit=False)
        client.post(f"/admin/accounts/{user.id}/type", data={"kind": "promoter"})
        db.session.refresh(user)
        assert user.is_promoter and user.can_submit
        log = ActionLog.query.filter_by(action="account.type").one()
        assert "band -> promoter" in log.detail

    def test_admin_accounts_cannot_be_changed(
        self, client, login, admin, make_user, fake_smtp
    ):
        login(admin)
        other = make_user(email="admin2@example.com", is_admin=True, password=None)
        response = client.post(
            f"/admin/accounts/{other.id}/type",
            data={"kind": "band"},
            follow_redirects=True,
        )
        assert b"managed in diytracker-admin" in response.data
        client.post(f"/admin/accounts/{other.id}/invite", data={"lang": "en"})
        db.session.refresh(other)
        assert other.is_admin
        assert other.invite_token is None
        assert fake_smtp.instances == []
        assert ActionLog.query.count() == 0

    def test_resend_invite_while_pending(
        self, client, login, admin, make_user, fake_smtp
    ):
        login(admin)
        user = make_user(email="pending@example.com", password=None)
        user.generate_invite_token()
        old = user.invite_token
        db.session.commit()
        response = client.post(
            f"/admin/accounts/{user.id}/invite",
            data={"lang": "fr"},
            follow_redirects=True,
        )
        db.session.refresh(user)
        assert user.invite_token and user.invite_token != old
        assert user.invite_token not in response.get_data(as_text=True)
        assert "Définis ton mot de passe" in _sent_bodies(fake_smtp)[0]

    def test_resend_refused_once_password_set(
        self, client, login, admin, make_user, fake_smtp
    ):
        login(admin)
        user = make_user(email="active@example.com")
        response = client.post(
            f"/admin/accounts/{user.id}/invite",
            data={"lang": "en"},
            follow_redirects=True,
        )
        assert b"already set a password" in response.data
        db.session.refresh(user)
        assert user.invite_token is None
        assert fake_smtp.instances == []

    def test_mail_failure_keeps_account(self, client, login, admin, fake_smtp):
        fake_smtp.use(BrokenSMTP)
        login(admin)
        response = client.post(
            "/admin/accounts",
            data={"email": "new@example.com", "kind": "band", "lang": "gsw"},
            follow_redirects=True,
        )
        assert b"could not be sent" in response.data
        assert Submitter.query.filter_by(email="new@example.com").one()

    def test_create_is_rate_limited(self, client, login, admin, fake_smtp):
        from diytracker.services.limits import limiter

        login(admin)
        limiter.enabled = True
        try:
            limiter.reset()
            codes = [
                client.post(
                    "/admin/accounts",
                    data={"email": f"u{i}@example.com", "kind": "band", "lang": "en"},
                ).status_code
                for i in range(21)
            ]
        finally:
            limiter.enabled = False
            limiter.reset()
        assert codes[-1] == 429
        assert Submitter.query.count() == 21
