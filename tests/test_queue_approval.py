"""services/queue_approval.py without HTTP: the values an approval publishes
and every way approve() can end.
"""

from datetime import date, time, timedelta

import pytest

from diytracker.models import ActionLog, Event, ScrapedEvent, Venue, db
from diytracker.services import queue_approval as qa
from diytracker.services.transaction import unit_of_work


@pytest.fixture
def staged(app):
    def _make(**kw):
        values = {
            "source": "metalgigs",
            "url": "https://metalgigs.ch/konzerte/show-1",
            "title": "Scraped Show",
            "performers": "Headliner",
            "styles": "Metal",
            "start_date": date.today() + timedelta(days=20),
            "doors_open": time(20, 30),
            "venue_name": "Hall",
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


def _approve(rec, actor, overrides=None, **answers):
    values = qa.ApprovalValues.from_staged(rec, overrides)
    with unit_of_work():
        return qa.approve(rec, values, actor, **answers)


class TestValues:
    def test_staged_values_by_default(self, staged):
        rec = staged()
        v = qa.ApprovalValues.from_staged(rec)
        assert (v.name, v.venue_name, v.city, v.region) == (
            "Scraped Show",
            "Hall",
            "Aarau",
            "AG",
        )
        assert v.doors == time(20, 30)
        assert v.date.date() == rec.start_date
        assert v.source_url == rec.url

    def test_overrides_win_and_blank_ones_keep_the_staged_value(self, staged):
        v = qa.ApprovalValues.from_staged(
            staged(), {"name": "  Edited  ", "city": "", "date": "2031-05-04"}
        )
        assert v.name == "Edited"
        assert v.city == "Aarau"
        assert v.date.strftime("%Y-%m-%d") == "2031-05-04"

    def test_doors_fall_back_to_start_time_then_19(self, staged):
        rec = staged(doors_open=None, start_time=time(21, 0))
        assert qa.ApprovalValues.from_staged(rec).doors == time(21, 0)
        rec = staged(url="https://metalgigs.ch/2", doors_open=None)
        assert qa.ApprovalValues.from_staged(rec).doors == time(19, 0)

    def test_end_date_not_after_the_start_is_dropped(self, staged):
        start = date.today() + timedelta(days=20)
        rec = staged(start_date=start, end_date=start)
        assert qa.ApprovalValues.from_staged(rec).end_date is None
        rec = staged(
            url="https://metalgigs.ch/2",
            start_date=start,
            end_date=start + timedelta(days=2),
        )
        assert qa.ApprovalValues.from_staged(rec).end_date == start + timedelta(days=2)

    def test_unsafe_ticket_link_is_dropped(self, staged):
        v = qa.ApprovalValues.from_staged(
            staged(), {"ticket_url": "javascript:alert(1)"}
        )
        assert v.ticket_link == ""

    def test_picked_genres_win_over_the_text(self, staged):
        v = qa.ApprovalValues.from_staged(staged(), genres=["Punk", " ", "Oi"])
        assert v.genre_text == "Punk, Oi"
        assert qa.ApprovalValues.from_staged(staged(url="x:2")).genre_text == "Metal"

    def test_as_overrides_round_trips(self, staged):
        rec = staged(end_date=date.today() + timedelta(days=22))
        v = qa.ApprovalValues.from_staged(rec, {"name": "Edited"})
        assert qa.ApprovalValues.from_staged(rec, v.as_overrides()) == v


class TestApprove:
    def test_descriptive_words_become_tags_not_genres(self, staged, admin):
        """0010 moved "Spoken Word", "80s" & co. from the genres to the tags,
        but approval sent the scraped styles back through the genres, so
        each one returned as a new unlisted, parentless genre."""
        from diytracker.models import Genre
        from diytracker.services.tags import resolve_tags

        resolve_tags(["Spoken Word", "80s"])
        db.session.commit()
        _approve(staged(styles="Spoken Word, Punk, 80S"), admin)
        event = Event.query.one()
        assert event.genre_names == "Punk"
        assert [link.tag.name for link in event.tag_links] == ["Spoken Word", "80s"]
        assert Genre.query.filter(Genre.name.in_(["Spoken Word", "80s"])).count() == 0

    def test_a_catalog_genre_beats_a_tag_of_the_same_name(self, staged, admin):
        from diytracker.services.tags import resolve_tags

        resolve_tags(["Metal"])
        db.session.commit()
        _approve(staged(styles="Metal"), admin)
        assert Event.query.one().genre_names == "Metal"

    def test_publishes_and_audits(self, staged, admin):
        rec = staged(event_status="https://schema.org/EventCancelled")
        outcome = _approve(rec, admin)
        assert isinstance(outcome, qa.Approved)
        event = Event.query.one()
        assert event is outcome.event
        assert event.status == "cancelled"
        assert event.genre_names == "Metal"
        assert event.submitter_id == admin.id
        assert rec.status == ScrapedEvent.STATUS_PUBLISHED
        assert rec.approved_event_id == event.id
        assert ActionLog.query.filter_by(action="queue.approve").count() == 1

    def test_a_doubtful_venue_asks_and_stages_nothing(self, staged, admin, make_venue):
        make_venue(name="X-tra Musikcafé", city="Zürich", plz="8005")
        rec = staged(venue_name="x-tra", city="Zürich", postal_code="")
        outcome = _approve(rec, admin)
        assert isinstance(outcome, qa.NeedsConfirmation)
        assert [v.name for v in outcome.venue_candidates] == ["X-tra Musikcafé"]
        assert Event.query.count() == 0
        assert Venue.query.count() == 1
        assert rec.status == ScrapedEvent.STATUS_PENDING

    def test_the_venue_answer_is_used(self, staged, admin, make_venue):
        venue = make_venue(name="X-tra Musikcafé", city="Zürich", plz="8005")
        rec = staged(venue_name="x-tra", city="Zürich", postal_code="")
        outcome = _approve(rec, admin, venue_choice=str(venue.id))
        assert outcome.event.venue_id == venue.id

    def test_the_venue_answer_is_remembered(self, staged, admin, make_venue):
        venue = make_venue(name="X-tra Musikcafé", city="Zürich", plz="8005")
        first = staged(venue_name="x-tra", city="Zürich", postal_code="")
        _approve(first, admin, venue_choice=str(venue.id))
        second = staged(
            url="https://metalgigs.ch/konzerte/show-2",
            title="Other Show",
            performers="Someone",
            venue_name="X-TRA",
            city="Zürich",
            postal_code="",
            start_date=date.today() + timedelta(days=40),
        )
        assert _approve(second, admin).event.venue_id == venue.id

    def test_contradicting_venue_answers_ask_again(self, staged, admin, make_venue):
        one = make_venue(name="X-tra Musikcafé", city="Zürich", plz="8005")
        two = make_venue(name="X-tra Limmathaus", city="Zürich", plz="8005")
        for i, venue in enumerate((one, two, None)):
            rec = staged(
                url=f"https://metalgigs.ch/konzerte/show-{i}",
                title=f"Show Number {i}",
                venue_name="x-tra",
                city="Zürich",
                postal_code="",
                start_date=date.today() + timedelta(days=40 + i),
            )
            answer = {"venue_choice": str(venue.id)} if venue else {}
            outcome = _approve(rec, admin, **answer)
        assert isinstance(outcome, qa.NeedsConfirmation)

    def test_a_deleted_venue_answer_is_refused(self, staged, admin):
        with pytest.raises(qa.QueueActionRefusedError) as err:
            _approve(staged(), admin, venue_choice="999")
        assert err.value.reason == "venue_gone"

    def test_the_same_show_asks_until_confirmed(self, staged, admin, make_venue):
        hall = make_venue(name="Hall", city="Aarau", plz="5000", canton="AG")
        first = _approve(staged(), admin).event
        assert first.venue_id == hall.id
        rec = staged(url="https://metalgigs.ch/konzerte/show-2")
        outcome = _approve(rec, admin)
        assert isinstance(outcome, qa.NeedsConfirmation)
        assert [m["id"] for m in outcome.duplicates] == [first.id]
        assert outcome.same_date_events == []  # already shown as a duplicate
        assert Event.query.count() == 1
        outcome = _approve(rec, admin, duplicate_confirmed=True)
        assert isinstance(outcome, qa.Approved)

    def test_another_show_that_night_asks(self, staged, admin, make_venue, make_event):
        other = make_venue(name="Rote Fabrik", city="Zürich", plz="8038", canton="ZH")
        make_event(name="Unrelated Gig", venue=other, days_from_now=20)
        rec = staged()
        outcome = _approve(rec, admin)
        assert isinstance(outcome, qa.NeedsConfirmation)
        assert [e["title"] for e in outcome.same_date_events] == ["Unrelated Gig"]
        assert isinstance(_approve(rec, admin, same_date_confirmed=True), qa.Approved)

    def test_a_venue_outside_switzerland_asks_for_the_canton(self, staged, admin):
        rec = staged(venue_name="Arena", city="Wien", region="W", postal_code="1030")
        outcome = _approve(rec, admin)
        assert outcome == qa.NeedsConfirmation(forced_venue="new", canton_missing=True)
        assert Venue.query.count() == 0
        outcome = _approve(rec, admin, {"region": "ZH"}, venue_choice="new")
        assert outcome.event.venue.canton == "ZH"

    def test_a_resolved_row_is_refused(self, staged, admin):
        rec = staged()
        _approve(rec, admin)
        with pytest.raises(qa.QueueActionRefusedError) as err:
            _approve(rec, admin)
        assert err.value.reason == "not_pending"
        assert Event.query.count() == 1


class TestReject:
    def test_reject_one(self, staged, admin):
        rec = staged()
        with unit_of_work():
            qa.reject(rec, admin, "not a concert")
        assert rec.status == ScrapedEvent.STATUS_REJECTED
        assert rec.reject_reason == "not a concert"
        with pytest.raises(qa.QueueActionRefusedError):
            qa.reject(rec, admin)

    def test_reject_many_skips_resolved_rows(self, staged, admin):
        a = staged()
        b = staged(url="https://metalgigs.ch/2", title="Another Show")
        _approve(b, admin, duplicate_confirmed=True, same_date_confirmed=True)
        with unit_of_work():
            count = qa.reject_many([a.id, b.id, 999], admin)
        assert count == 1
        assert b.status == ScrapedEvent.STATUS_PUBLISHED
