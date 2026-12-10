"""The DB-backed genre taxonomy: lookups, admin edits, and the admin pages."""

import pytest

from diytracker.models import (
    Genre,
    GenreSlugRedirect,
    PageText,
    ParentGenre,
    db,
)
from diytracker.services import genre_catalog as gc


def _parent(name):
    return ParentGenre.query.filter_by(name=name).one()


def _genre(name):
    return Genre.query.filter_by(name=name).one()


def _parents(text):
    return gc.parents_of(gc.resolve_genres(text))


class TestSplitting:
    def test_strips_noise_descriptors(self, app):
        assert gc.split_genre_tokens("Punk, Concert, Live") == ["Punk"]

    def test_splits_on_every_separator(self, app):
        raw = "Metal · Hardcore / Punk | Oi; Crust"
        assert gc.split_genre_tokens(raw) == [
            "Metal",
            "Hardcore",
            "Punk",
            "Oi",
            "Crust",
        ]

    def test_collapses_whitespace_and_drops_empties(self, app):
        assert gc.split_genre_tokens("  Black   Metal ,, / ") == ["Black Metal"]

    def test_empty_input(self, app):
        assert gc.split_genre_tokens(None) == []
        assert gc.split_genre_tokens("") == []


class TestResolve:
    def test_maps_subgenres_to_parents(self, app):
        assert _parents("Black Metal") == ["Metal"]
        assert _parents("metalcore") == ["Hardcore"]

    def test_matches_spelling_variants(self, app):
        assert [g.name for g in gc.resolve_genres("hip-hop, drum and bass")] == [
            "Hip Hop",
            "Drum & Bass",
        ]
        assert _parents("POST PUNK") == ["Punk"]

    def test_applies_aliases(self, app):
        assert [g.name for g in gc.resolve_genres("dnb, crust")] == [
            "Drum & Bass",
            "Crustpunk",
        ]

    def test_noise_only_gives_nothing(self, app):
        assert gc.resolve_genres("Concert, Festival") == []

    def test_unknown_name_becomes_unlisted_genre(self, app, admin):
        [polka] = gc.resolve_genres(["Polka"], admin)
        assert polka.listed is False
        assert polka.parent_id is None
        assert polka.added_by_id == admin.id
        assert _parents("polka") == ["Other"]  # matched again, not re-created
        assert Genre.query.filter_by(name="Polka").count() == 1

    def test_list_input_and_order_without_repeats(self, app):
        names = [g.name for g in gc.resolve_genres(["Techno, Punk", "techno", "House"])]
        assert names == ["Techno", "Punk", "House"]

    def test_parents_dedupe_and_follow_display_order(self, app):
        assert _parents("Techno, Punk, House, Punk Rock, Polka") == [
            "Punk",
            "Electronic",
            "Other",
        ]

    def test_every_seed_genre_has_a_parent(self, app):
        assert Genre.query.filter(Genre.parent_id.is_(None)).count() == 0
        assert gc.parent_genre_names()[0] == "Metal"


class TestSeeding:
    def test_noop_once_parents_exist(self, app):
        _parent("Pop").name = "Popular"
        db.session.commit()
        gc.seed_taxonomy()
        assert ParentGenre.query.filter_by(name="Pop").count() == 0

    def test_existing_genres_get_parents_without_duplicates(self, app):
        db.session.query(Genre).delete()
        db.session.query(ParentGenre).delete()
        db.session.add(Genre(name="hip-hop"))  # spelled differently from the seed
        db.session.add(Genre(name="Polka"))
        db.session.commit()
        gc.seed_taxonomy()
        hiphop = _genre("hip-hop")
        assert hiphop.parent.name == "Hip-Hop"
        assert Genre.query.filter_by(name="Hip Hop").count() == 0
        assert _genre("Polka").parent is None


class TestEdits:
    def test_assigning_a_parent_reclassifies_events(self, app, admin, make_event):
        ev = make_event(genre="Polka")
        assert ev.parent_genre_names == ["Other"]
        updated_at = ev.updated_at
        polka = _genre("Polka")
        assert polka.listed is False

        gc.set_genre_parent(polka, _parent("Folk"), admin)
        db.session.refresh(ev)
        assert ev.parent_genre_names == ["Folk"]
        assert ev.updated_at == updated_at  # reclassifying is not an edit
        assert polka.listed is True  # filed by an admin: offered in the picker

    def test_new_event_uses_db_parent(self, app, admin, make_event):
        gc.set_genre_parent(_genre("Shoegaze"), _parent("Pop"), admin)
        assert make_event(genre="Shoegaze").parent_genre_names == ["Pop"]

    def test_rename_moves_texts_and_redirects(self, client, admin, make_event):
        db.session.add(PageText(kind="genre", key="hip-hop", locale="de", text="Hi"))
        db.session.commit()
        ev = make_event(genre="Rap")

        gc.rename_parent(_parent("Hip-Hop"), "Rap & Hip Hop", admin)
        assert ev.parent_genre_names == ["Rap & Hip Hop"]
        parent = _parent("Rap & Hip Hop")
        assert parent.slug == "rap-hip-hop"
        assert PageText.query.filter_by(kind="genre").one().key == "rap-hip-hop"
        assert GenreSlugRedirect.query.one().slug == "hip-hop"

        resp = client.get("/genre/hip-hop/")
        assert resp.status_code == 301
        assert resp.headers["Location"].endswith("/genre/rap-hip-hop/")
        assert client.get("/genre/rap-hip-hop/").status_code == 200

    @pytest.mark.parametrize("slug", ["other-concept", "other-stylized"])
    def test_retired_slugs_redirect_to_calendar(self, client, slug):
        # Other/Concept's genres became tags (0010_concept_genres_to_tags).
        resp = client.get(f"/en/genre/{slug}/")
        assert resp.status_code == 301
        assert resp.headers["Location"].endswith("/en/")

    def test_rename_back_drops_looping_redirect(self, app, admin):
        parent = _parent("Pop")
        gc.rename_parent(parent, "Popular", admin)
        gc.rename_parent(parent, "Pop", admin)
        assert [r.slug for r in GenreSlugRedirect.query] == ["popular"]

    @pytest.mark.parametrize("name", ["", "Other", "metal", "Unassigned", "!!"])
    def test_rejects_bad_names(self, app, admin, name):
        with pytest.raises(gc.TaxonomyError):
            gc.create_parent(name, admin)

    def test_delete_unassigns_genres(self, app, admin, make_event):
        ev = make_event(genre="Reggae")
        db.session.add(PageText(kind="genre", key="reggae-ska", locale="de", text="x"))
        db.session.commit()

        gc.delete_parent(_parent("Reggae/Ska"), admin)
        db.session.refresh(ev)
        assert ev.parent_genre_names == ["Other"]
        assert _genre("Reggae").parent_id is None
        assert PageText.query.count() == 0

    def test_move_swaps_neighbours(self, app):
        gc.move_parent(_parent("Hardcore"), "up")
        assert gc.parent_genre_names()[:2] == ["Hardcore", "Metal"]
        gc.move_parent(_parent("Hardcore"), "up")  # already first: no-op
        assert gc.parent_genre_names()[:2] == ["Hardcore", "Metal"]

    def test_create_appends_at_end(self, app, admin):
        gc.create_parent("Noise Rock", admin)
        assert gc.parent_genre_names()[-1] == "Noise Rock"
        assert "noise-rock" in gc.genre_slugs()


class TestGenrePage:
    """/genres: the tree for everyone, the tree controls for admins."""

    def test_admin_actions_require_admin(self, client, make_user, login):
        login(make_user())
        genre = _genre("Emo")
        assert (
            client.post("/admin/genres/parents", data={"name": "X"}).status_code == 403
        )
        assert (
            client.post(
                f"/admin/genres/genre/{genre.id}/parent", data={"parent_id": ""}
            ).status_code
            == 403
        )
        assert client.post("/admin/genres/unassigned").status_code == 403

    def test_user_sees_tree_without_controls(self, client, make_user, login):
        login(make_user())
        html = client.get("/genres").data.decode()
        assert "Goth/Industrial" in html and "Powerviolence" in html
        assert "/admin/genres" not in html
        assert 'name="parent_id"' not in html

    def test_admin_sees_controls(self, client, admin, login):
        login(admin)
        html = client.get("/genres").data.decode()
        assert "/admin/genres/parents" in html
        assert 'name="parent_id"' in html

    def test_old_admin_urls_redirect(self, client, admin, login):
        login(admin)
        assert client.get("/admin/genres").headers["Location"].endswith("/genres")
        loc = client.get("/admin/genres/metal").headers["Location"]
        assert loc.endswith("/genres?open=metal#g-metal")
        loc = client.get("/admin/genres/unassigned").headers["Location"]
        assert loc.endswith("/genres?open=other#g-other")

    def test_open_section_is_expanded(self, client, admin, login):
        login(admin)
        html = client.get("/genres?open=hardcore").data.decode()

        def details_tag(slug):
            after = html.split(f'id="g-{slug}"')[1]
            return after[after.index("<details") :].split(">")[0]

        assert "open" in details_tag("hardcore")
        assert "open" not in details_tag("metal")

    def test_move_genre_via_form(self, client, admin, login, make_event):
        login(admin)
        ev = make_event(genre="Emo")
        genre = _genre("Emo")
        resp = client.post(
            f"/admin/genres/genre/{genre.id}/parent",
            data={
                "parent_id": _parent("Rock").id,
                "back": "/genres?open=hardcore#g-hardcore",
            },
        )
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith("/genres?open=hardcore#g-hardcore")
        db.session.refresh(ev)
        assert ev.parent_genre_names == ["Rock"]

    def test_back_param_cannot_leave_site(self, client, admin, login):
        login(admin)
        genre = _genre("Emo")
        resp = client.post(
            f"/admin/genres/genre/{genre.id}/parent",
            data={"parent_id": "", "back": "//evil.example/genres"},
        )
        assert resp.headers["Location"].endswith("/genres")
        assert "evil" not in resp.headers["Location"]

    def test_invalid_parent_rejected(self, client, admin, login):
        login(admin)
        genre = _genre("Emo")
        resp = client.post(
            f"/admin/genres/genre/{genre.id}/parent", data={"parent_id": "999"}
        )
        assert resp.status_code == 400

    def test_duplicate_parent_name_flashes(self, client, admin, login):
        login(admin)
        resp = client.post(
            "/admin/genres/parents", data={"name": "metal"}, follow_redirects=True
        )
        assert "already exists" in resp.data.decode()
        assert ParentGenre.query.filter(ParentGenre.name.ilike("metal")).count() == 1

    def test_rename_returns_to_new_section(self, client, admin, login):
        login(admin)
        parent = _parent("Pop")
        resp = client.post(
            f"/admin/genres/parents/{parent.id}/rename", data={"name": "Popular"}
        )
        assert resp.headers["Location"].endswith("/genres?open=popular#g-popular")

    def test_admin_add_with_parent(self, client, admin, login):
        login(admin)
        pop = _parent("Pop").id
        client.post("/genres", data={"name": "shoegaze", "parent_id": pop})
        assert _genre("Shoegaze").parent.name == "Pop"  # existing row moved
        client.post("/genres", data={"name": "Bubblegum", "parent_id": pop})
        assert _genre("Bubblegum").parent.name == "Pop"

    def test_user_add_ignores_parent(self, client, make_user, login):
        login(make_user())
        client.post("/genres", data={"name": "Zeuhl", "parent_id": _parent("Pop").id})
        assert _genre("Zeuhl").parent_id is None

    def test_user_add_lists_an_unlisted_genre(self, client, make_user, login):
        login(make_user())
        gc.resolve_genres("Zeuhl")
        db.session.commit()
        client.post("/genres", data={"name": "zeuhl"})
        assert _genre("Zeuhl").listed is True
        assert Genre.query.filter(Genre.name.ilike("zeuhl")).count() == 1

    def test_deleting_a_genre_in_use_is_refused(self, client, admin, login, make_event):
        login(admin)
        make_event(genre="Shoegaze")
        resp = client.post(
            f"/genres/{_genre('Shoegaze').id}/delete", follow_redirects=True
        )
        assert "is used by 1 events" in resp.data.decode()
        assert Genre.query.filter_by(name="Shoegaze").count() == 1

    def test_deleting_an_unused_genre(self, client, admin, login):
        login(admin)
        client.post(f"/genres/{_genre('Shoegaze').id}/delete")
        assert Genre.query.filter_by(name="Shoegaze").count() == 0

    def test_unlisted_genres_are_shown_under_other(
        self, client, admin, login, make_event
    ):
        login(admin)
        make_event(name="Oompah", genre="Polka")
        html = client.get("/genres").data.decode()
        # The "Other" list, before the merge form (whose datalist names all).
        other = html.split('id="g-other"')[1].split("Merge genres")[0]
        assert "Polka" in other
        assert "not in the picker yet, 1 events in all" in other
        assert "Powerviolence" not in other  # assigned genres aren't listed
        assert "Genres without a parent: 1" in html

    def test_bulk_assign(self, client, admin, login, make_event):
        login(admin)
        ev = make_event(name="Yodel Night", genre="Jodel, Polka")
        folk = _parent("Folk").id
        resp = client.post(
            "/admin/genres/unassigned",
            data={
                f"genre-{_genre('Polka').id}": folk,
                f"genre-{_genre('Jodel').id}": folk,
            },
        )
        assert resp.status_code == 302
        assert _genre("Polka").parent_id == folk
        assert _genre("Jodel").listed is True
        db.session.refresh(ev)
        assert ev.parent_genre_names == ["Folk"]
        html = client.get("/genres").data.decode()
        assert "Every catalog genre has a parent." in html
        assert "Genres without a parent:" not in html

    def test_bulk_assign_is_all_or_nothing(self, client, admin, login, make_event):
        login(admin)
        make_event(genre="Jodel, Polka")
        folk = _parent("Folk").id
        resp = client.post(
            "/admin/genres/unassigned",
            data={
                f"genre-{_genre('Jodel').id}": folk,
                f"genre-{_genre('Polka').id}": "999999",
            },
        )
        assert resp.status_code == 400
        db.session.expire_all()
        assert _genre("Jodel").parent_id is None

    def test_merge_moves_events_and_deletes(self, client, admin, login, make_event):
        login(admin)
        typo = make_event(name="A", genre="Harcore Punk")
        both = make_event(name="B", genre="Harcore Punk, Hardcore")
        resp = client.post(
            "/admin/genres/merge",
            data={"source": "harcore punk", "target": "Hardcore"},
            follow_redirects=True,
        )
        assert "2 events moved" in resp.data.decode()
        assert Genre.query.filter_by(name="Harcore Punk").count() == 0
        assert [g.name for g in typo.genres] == ["Hardcore"]
        assert [g.name for g in both.genres] == ["Hardcore"]  # not twice

    def test_merged_spelling_is_not_recreated(self, client, admin, login, make_event):
        """The merge kept no record of the old spelling, so the next scrape
        or submission writing it re-created the merged-away genre."""
        login(admin)
        make_event(name="A", genre="Harcore Punk")
        client.post(
            "/admin/genres/merge", data={"source": "Harcore Punk", "target": "Hardcore"}
        )
        assert [g.name for g in gc.resolve_genres("harcore-punk, Punk")] == [
            "Hardcore",
            "Punk",
        ]
        assert gc.canonical_genre_text("Harcore Punk") == "Hardcore"
        assert Genre.query.filter_by(name="Harcore Punk").count() == 0

    def test_catalog_row_beats_an_alias(self, client, admin, login, make_event):
        login(admin)
        make_event(name="A", genre="Harcore Punk")
        client.post(
            "/admin/genres/merge", data={"source": "Harcore Punk", "target": "Hardcore"}
        )
        gc.add_genre("Harcore Punk", None, admin)  # deliberately re-added
        db.session.commit()
        assert [g.name for g in gc.resolve_genres("Harcore Punk")] == ["Harcore Punk"]

    def test_merge_needs_two_known_genres(self, client, admin, login):
        login(admin)
        resp = client.post(
            "/admin/genres/merge",
            data={"source": "Nope", "target": "Hardcore"},
            follow_redirects=True,
        )
        assert "Pick two genres from the list." in resp.data.decode()

    def test_merge_requires_admin(self, client, make_user, login):
        login(make_user())
        resp = client.post("/admin/genres/merge", data={"source": "a", "target": "b"})
        assert resp.status_code == 403

    def test_weekly_image_accepts_db_parent(self, client, admin, login):
        login(admin)
        gc.create_parent("Noise Rock", admin)
        resp = client.get("/admin/weekly-image?genre=Noise+Rock")
        assert resp.status_code == 200
