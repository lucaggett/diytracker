"""Event tags: the service, the event forms, the /genres tag section, and
where tags show on the public pages.
"""

from datetime import datetime, timedelta

import pytest

from diytracker.models import ActionLog, Event, EventTag, Tag, db
from diytracker.services import tags as tc


def _future(days=14):
    return (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d")


def _tag_event(event, *names):
    tc.set_event_tags(event, tc.resolve_tags(list(names)))
    db.session.commit()


def _names(event):
    db.session.refresh(event)
    return [tag.name for tag in event.tags]


class TestResolve:
    def test_unknown_names_become_tags(self, app, admin):
        [tag] = tc.resolve_tags(["All Ages"], admin)
        assert tag.id is not None
        assert tag.added_by_id == admin.id
        assert ActionLog.query.filter_by(action="tag_create").count() == 1

    def test_matches_case_insensitively_without_repeats(self, app):
        tc.resolve_tags(["Benefit"])
        tags = tc.resolve_tags(["benefit", "BENEFIT", "Free entry"])
        assert [t.name for t in tags] == ["Benefit", "Free entry"]
        assert Tag.query.count() == 2

    def test_splits_on_commas_and_semicolons(self, app):
        names = [t.name for t in tc.resolve_tags("free,  all   ages ; benefit,,")]
        assert names == ["free", "all ages", "benefit"]

    def test_long_names_are_cut(self, app):
        [tag] = tc.resolve_tags(["x" * 80])
        assert len(tag.name) == tc.MAX_NAME

    def test_set_event_tags_keeps_the_given_order(self, app, make_event):
        ev = make_event()
        _tag_event(ev, "b", "a", "c")
        assert _names(ev) == ["b", "a", "c"]
        _tag_event(ev, "c", "b")
        assert _names(ev) == ["c", "b"]
        assert EventTag.query.count() == 2

    def test_deleting_an_event_deletes_its_links(self, app, make_event):
        ev = make_event()
        _tag_event(ev, "benefit")
        db.session.delete(ev)
        db.session.commit()
        assert EventTag.query.count() == 0
        assert Tag.query.count() == 1


class TestEventForms:
    def _submit_data(self, **extra):
        return {
            "name": "Tagged Show",
            "date": _future(),
            "doors": "20:00",
            "genre": ["Punk"],
            "acts": "The Band",
            "ticket_price": "15",
            "venue_id": "new",
            "venue_name": "The Cave",
            "venue_city": "Bern",
            "venue_plz": "3000",
            "venue_canton": "BE",
            **extra,
        }

    def test_submit_creates_typed_tags(self, client, make_user, login):
        user = login(make_user())
        tc.resolve_tags(["Benefit"])
        db.session.commit()
        resp = client.post(
            "/submit", data=self._submit_data(tags=["benefit", "All ages"])
        )
        assert resp.status_code == 302
        ev = Event.query.filter_by(name="Tagged Show").one()
        assert [t.name for t in ev.tags] == ["Benefit", "All ages"]
        assert tc.find_tag("All ages").added_by_id == user.id

    def test_submit_without_tags(self, client, make_user, login):
        login(make_user())
        client.post("/submit", data=self._submit_data())
        assert Event.query.filter_by(name="Tagged Show").one().tags == []

    def test_edit_replaces_tags(self, client, admin, login, make_event):
        login(admin)
        ev = make_event()
        _tag_event(ev, "benefit", "free entry")
        resp = client.post(
            f"/admin/edit_event/{ev.id}",
            data={
                "name": ev.name,
                "date": ev.date.strftime("%Y-%m-%d"),
                "doors": "20:00",
                "genre": ["Punk"],
                "tags": ["free entry", "queer"],
                "ticket_price": "10",
                "venue_id": str(ev.venue_id),
            },
        )
        assert resp.status_code == 302
        assert _names(ev) == ["free entry", "queer"]

    def test_edit_page_preselects_the_events_tags(
        self, client, admin, login, make_event
    ):
        login(admin)
        ev = make_event()
        _tag_event(ev, "benefit", "all ages")
        html = client.get(f"/admin/edit_event/{ev.id}").get_data(as_text=True)
        assert 'preselectedTags: ["benefit", "all ages"]' in html

    def test_get_tags_lists_every_tag(self, client, app):
        tc.resolve_tags(["zine release", "Benefit"])
        db.session.commit()
        assert client.get("/get_tags").get_json() == {
            "tags": ["Benefit", "zine release"]
        }


class TestPublicPages:
    def test_event_page_lists_tags(self, client, make_event):
        ev = make_event()
        _tag_event(ev, "benefit", "all ages")
        html = client.get(f"/events/{ev.id}/").get_data(as_text=True)
        assert "benefit, all ages" in html

    def test_calendar_card_shows_and_filters_by_tags(self, client, make_event):
        ev = make_event()
        _tag_event(ev, "Kids: free", "benefit")
        html = client.get("/").get_data(as_text=True)
        assert ",various:Kids: free,various:benefit" in html
        assert ">Kids: free</span>" in html

    def test_untagged_event_has_no_tag_filter_entries(self, client, make_event):
        make_event()
        assert "various:" not in client.get("/").get_data(as_text=True)


class TestManagement:
    def test_tag_section_on_genres_page(self, client, make_user, login):
        login(make_user())
        tc.resolve_tags(["benefit"])
        db.session.commit()
        html = client.get("/genres").get_data(as_text=True)
        assert 'id="tags"' in html
        assert "benefit" in html
        # Rename and merge are admin controls.
        assert "/admin/tags" not in html

    def test_admin_sees_rename_and_merge(self, client, admin, login):
        login(admin)
        tc.resolve_tags(["benefit", "free entry"])
        db.session.commit()
        html = client.get("/genres").get_data(as_text=True)
        assert "/admin/tags/merge" in html
        assert "/rename" in html

    def test_add_tag(self, client, make_user, login):
        user = login(make_user())
        resp = client.post("/tags", data={"name": "  all   ages "})
        assert resp.headers["Location"].endswith("/genres#tags")
        assert tc.find_tag("all ages").added_by_id == user.id

    def test_add_existing_tag_does_not_duplicate(self, client, make_user, login):
        login(make_user())
        client.post("/tags", data={"name": "Benefit"})
        resp = client.post("/tags", data={"name": "benefit"}, follow_redirects=True)
        assert "already in the list" in resp.get_data(as_text=True)
        assert Tag.query.count() == 1

    @pytest.mark.parametrize("name", ["a, b", "a; b", "   "])
    def test_add_refuses_separators_and_blanks(self, client, make_user, login, name):
        login(make_user())
        client.post("/tags", data={"name": name})
        assert Tag.query.count() == 0

    def test_anonymous_cannot_add(self, client):
        resp = client.post("/tags", data={"name": "benefit"})
        assert resp.status_code in (302, 401, 403)
        assert Tag.query.count() == 0

    def test_creator_deletes_own_unused_tag(self, client, make_user, login):
        user = login(make_user())
        [tag] = tc.resolve_tags(["benefit"], user)
        db.session.commit()
        client.post(f"/tags/{tag.id}/delete")
        assert Tag.query.count() == 0

    def test_creator_cannot_delete_used_tag(self, client, make_user, login, make_event):
        user = login(make_user())
        [tag] = tc.resolve_tags(["benefit"], user)
        ev = make_event()
        tc.set_event_tags(ev, [tag])
        db.session.commit()
        resp = client.post(f"/tags/{tag.id}/delete", follow_redirects=True)
        assert "Only an admin can delete it" in resp.get_data(as_text=True)
        assert _names(ev) == ["benefit"]

    def test_others_cannot_delete(self, client, make_user, login):
        owner = make_user(email="owner@example.com")
        [tag] = tc.resolve_tags(["benefit"], owner)
        db.session.commit()
        login(make_user(email="other@example.com"))
        assert client.post(f"/tags/{tag.id}/delete").status_code == 403
        assert Tag.query.count() == 1

    def test_admin_deletes_used_tag_off_its_events(
        self, client, admin, login, make_event
    ):
        login(admin)
        ev = make_event()
        _tag_event(ev, "benefit", "all ages")
        tag = tc.find_tag("benefit")
        client.post(f"/tags/{tag.id}/delete")
        assert _names(ev) == ["all ages"]
        assert tc.find_tag("benefit") is None

    def test_rename(self, client, admin, login, make_event):
        login(admin)
        ev = make_event()
        _tag_event(ev, "all-ages")
        tag = tc.find_tag("all-ages")
        client.post(f"/admin/tags/{tag.id}/rename", data={"name": "All ages"})
        assert _names(ev) == ["All ages"]

    def test_rename_onto_another_tag_is_refused(self, client, admin, login):
        login(admin)
        a, _b = tc.resolve_tags(["a", "b"])
        db.session.commit()
        resp = client.post(
            f"/admin/tags/{a.id}/rename", data={"name": "B"}, follow_redirects=True
        )
        assert "Merge the two instead" in resp.get_data(as_text=True)
        assert tc.find_tag("a") is not None

    def test_rename_and_merge_are_admin_only(self, client, make_user, login):
        login(make_user())
        [tag] = tc.resolve_tags(["a"])
        db.session.commit()
        resp = client.post(f"/admin/tags/{tag.id}/rename", data={"name": "b"})
        assert resp.status_code == 403
        resp = client.post("/admin/tags/merge", data={"source": "a", "target": "a"})
        assert resp.status_code == 403

    def test_merge_moves_events_and_drops_duplicates(
        self, client, admin, login, make_event
    ):
        login(admin)
        only_source = make_event(name="One")
        both = make_event(name="Two")
        _tag_event(only_source, "allages")
        _tag_event(both, "all ages", "allages")
        resp = client.post(
            "/admin/tags/merge",
            data={"source": "allages", "target": "All Ages"},
            follow_redirects=True,
        )
        assert "2 events moved" in resp.get_data(as_text=True)
        assert tc.find_tag("allages") is None
        assert _names(only_source) == ["all ages"]
        assert _names(both) == ["all ages"]

    def test_merged_name_resolves_to_the_target_afterwards(self, client, admin, login):
        """A merge deleted the old tag and kept no record of it, so the next
        submission typing it re-created it."""
        login(admin)
        tc.resolve_tags(["allages", "All Ages"])
        db.session.commit()
        client.post(
            "/admin/tags/merge", data={"source": "allages", "target": "All Ages"}
        )
        [tag] = tc.resolve_tags(["AllAges"])
        assert tag.name == "All Ages"
        assert Tag.query.count() == 1

    def test_chained_merges_keep_earlier_aliases(self, client, admin, login):
        login(admin)
        tc.resolve_tags(["a1", "a2", "a3"])
        db.session.commit()
        client.post("/admin/tags/merge", data={"source": "a1", "target": "a2"})
        client.post("/admin/tags/merge", data={"source": "a2", "target": "a3"})
        assert [t.name for t in tc.resolve_tags(["a1", "a2"])] == ["a3"]

    def test_merge_into_itself_is_refused(self, client, admin, login):
        login(admin)
        tc.resolve_tags(["a"])
        db.session.commit()
        client.post("/admin/tags/merge", data={"source": "a", "target": "A"})
        assert tc.find_tag("a") is not None
