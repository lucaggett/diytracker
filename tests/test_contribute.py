"""The /contribute/ page: task lists built from the data, answers stored and
mailed, and the admin list that marks them done."""

import pytest

from diytracker.models import Act, HelpAnswer, VenueProfile, db
from diytracker.services import help_tasks


class _Logger:
    def __init__(self):
        self.lines = []

    def info(self, msg, *args):
        self.lines.append(msg % args if args else msg)

    def exception(self, msg, *args):
        self.lines.append("EXC " + (msg % args if args else msg))


@pytest.fixture(autouse=True)
def help_logger(monkeypatch):
    logger = _Logger()
    monkeypatch.setattr("diytracker.blueprints.public._get_help_logger", lambda: logger)
    return logger


def _answer(**overrides):
    data = {"task": "venue_details", "item": "Sedel", "answer": "All ages, cash only."}
    return data | overrides


class TestTaskLists:
    def test_venue_without_profile_lists_every_door_field(self, make_event):
        make_event()
        [entry] = help_tasks.venues_missing_details()
        assert entry["name"] == "Kasheme"
        assert entry["missing"] == list(help_tasks.DOOR_FIELDS)

    def test_venue_with_all_details_is_left_out(self, make_venue, make_event):
        venue = make_venue()
        make_event(venue=venue)
        db.session.add(
            VenueProfile(
                venue_id=venue.id, age_limit="16", payment="cash_only", capacity=200
            )
        )
        db.session.commit()
        assert help_tasks.venues_missing_details() == []

    def test_closed_venue_is_left_out(self, make_venue, make_event):
        venue = make_venue()
        make_event(venue=venue)
        db.session.add(VenueProfile(venue_id=venue.id, status="closed"))
        db.session.commit()
        assert help_tasks.venues_missing_details() == []

    def test_venue_without_shows_is_left_out(self, make_venue):
        make_venue()
        assert help_tasks.venues_missing_details() == []

    def test_busiest_venue_first(self, make_venue, make_event):
        quiet = make_venue(name="Quiet")
        busy = make_venue(name="Busy")
        make_event(venue=quiet)
        make_event(venue=busy)
        make_event(venue=busy, name="Second")
        assert [e["name"] for e in help_tasks.venues_missing_details()] == [
            "Busy",
            "Quiet",
        ]

    def test_unknown_act_with_an_upcoming_show_is_listed(self, make_event):
        make_event(acts="Mystery Band")
        names = [a["name"] for a in help_tasks.unknown_acts()]
        assert "Mystery Band" in names

    def test_decided_act_is_left_out(self, make_event):
        make_event(acts="Mystery Band")
        db.session.add(
            Act(
                slug="mystery-band", name="Mystery Band", origin="local", source="admin"
            )
        )
        db.session.commit()
        names = [a["name"] for a in help_tasks.unknown_acts()]
        assert "Mystery Band" not in names

    def test_quiet_cantons_leave_out_cantons_with_shows(self, make_event):
        make_event()  # in ZH
        quiet = help_tasks.quiet_cantons()
        assert "ZH" not in quiet
        assert "TI" in quiet


class TestPage:
    def test_renders_in_every_language(self, client, make_event):
        make_event()
        for path in (
            "/contribute/",
            "/fr/contribute/",
            "/it/contribute/",
            "/en/contribute/",
        ):
            resp = client.get(path)
            assert resp.status_code == 200, path
            assert b'id="venue_details"' in resp.data

    def test_lists_a_venue_that_needs_details(self, client, make_event):
        make_event()
        resp = client.get("/en/contribute/")
        assert b"Kasheme" in resp.data

    def test_linked_from_the_footer(self, client):
        resp = client.get("/en/about")
        assert b'href="/en/contribute/"' in resp.data

    def test_in_the_sitemap(self, client):
        resp = client.get("/sitemap.xml")
        assert b"/contribute/" in resp.data


class TestAnswer:
    def test_answer_is_stored_and_mailed(self, client, fake_smtp):
        resp = client.post("/en/contribute/", data=_answer(email="me@example.com"))
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith("#venue_details")

        row = db.session.query(HelpAnswer).one()
        assert (row.task, row.item, row.locale) == ("venue_details", "Sedel", "en")
        assert row.done_at is None

        msg = fake_smtp.instances[0].sent_message
        assert msg["To"] == "info@diytracker.ch"
        assert msg["Subject"].startswith("Mithelfen: venue_details")
        assert msg["Reply-To"] == "me@example.com"
        assert "All ages, cash only." in msg.get_content()
        assert "/admin/help" in msg.get_content()

    def test_only_the_answer_is_required(self, client, fake_smtp):
        resp = client.post(
            "/en/contribute/", data={"task": "phone_test", "answer": "ok"}
        )
        assert resp.status_code == 302
        row = db.session.query(HelpAnswer).one()
        assert row.name is None and row.email is None and row.item is None

    def test_answer_is_kept_when_mail_fails(self, client, fake_smtp, help_logger):
        from tests.conftest import BrokenSMTP

        fake_smtp.use(BrokenSMTP)
        resp = client.post("/en/contribute/", data=_answer(), follow_redirects=True)
        assert b"Thank you" in resp.data
        assert db.session.query(HelpAnswer).count() == 1
        assert any(line.startswith("EXC send_failed") for line in help_logger.lines)

    def test_unknown_task_is_refused(self, client, fake_smtp):
        resp = client.post("/en/contribute/", data=_answer(task="nonsense"))
        assert resp.status_code == 200
        assert db.session.query(HelpAnswer).count() == 0
        assert fake_smtp.instances == []

    def test_empty_answer_shows_the_error_in_its_form(self, client, fake_smtp):
        resp = client.post("/en/contribute/", data=_answer(answer=""))
        assert resp.status_code == 200
        assert db.session.query(HelpAnswer).count() == 0
        # The failed task's form opens again, with what was typed kept.
        assert b'value="Sedel"' in resp.data

    def test_javascript_link_is_refused(self, client, fake_smtp):
        client.post("/en/contribute/", data=_answer(link="javascript:alert(1)"))
        assert db.session.query(HelpAnswer).count() == 0

    def test_honeypot_stores_and_sends_nothing(self, client, fake_smtp, help_logger):
        resp = client.post(
            "/en/contribute/",
            data=_answer(website="http://spam.example"),
            follow_redirects=True,
        )
        assert b"Thank you" in resp.data
        assert db.session.query(HelpAnswer).count() == 0
        assert fake_smtp.instances == []
        assert any(line.startswith("honeypot ") for line in help_logger.lines)

    def test_line_breaks_in_the_item_stay_out_of_the_subject(self, client, fake_smtp):
        client.post("/en/contribute/", data=_answer(item="Sedel\r\nBcc: x@example.com"))
        row = db.session.query(HelpAnswer).one()
        assert row.item == "Sedel Bcc: x@example.com"
        assert "\n" not in fake_smtp.instances[0].sent_message["Subject"]


class TestAdmin:
    def _stored(self):
        row = help_tasks.record_answer("crews", "Some crew in Thun", locale="de")
        db.session.commit()
        return row

    def test_needs_admin(self, client, make_user, login):
        login(make_user())
        assert client.get("/admin/help").status_code in (302, 403)

    def test_lists_open_answers(self, client, admin, login):
        self._stored()
        login(admin)
        resp = client.get("/admin/help")
        assert resp.status_code == 200
        assert b"Some crew in Thun" in resp.data

    def test_mark_done_and_reopen(self, client, admin, login):
        row = self._stored()
        login(admin)
        client.post(f"/admin/help/{row.id}/done", data={"done": "1"})
        db.session.refresh(row)
        assert row.done_at is not None
        assert help_tasks.open_count() == 0

        client.post(f"/admin/help/{row.id}/done", data={"done": "0"})
        db.session.refresh(row)
        assert row.done_at is None

    def test_done_is_audited(self, client, admin, login):
        from diytracker.models import ActionLog

        row = self._stored()
        login(admin)
        client.post(f"/admin/help/{row.id}/done", data={"done": "1"})
        log = db.session.query(ActionLog).one()
        assert (log.action, log.target_id) == ("help_answer_done", row.id)


class TestRecordAnswer:
    def test_unknown_task_raises(self, app):
        with pytest.raises(ValueError, match="unknown task"):
            help_tasks.record_answer("nope", "text", locale="de")
