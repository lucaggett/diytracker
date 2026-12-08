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


class TestLookups:
    def test_maps_subgenres_to_parents(self, app):
        assert gc.parent_genres("Black Metal") == ["Metal"]
        assert gc.parent_for_token("metalcore") == "Hardcore"

    def test_matches_spelling_variants(self, app):
        assert gc.parent_for_token("hip-hop") == "Hip-Hop"
        assert gc.parent_for_token("drum and bass") == "Electronic"
        assert gc.parent_for_token("POST PUNK") == "Punk"

    def test_strips_noise_descriptors(self, app):
        assert gc.parent_genres("Concert, Festival") == []

    def test_unknown_token_collapses_to_other(self, app):
        assert gc.parent_genres("Polka") == ["Other"]

    def test_unassigned_catalog_genre_is_other(self, app):
        db.session.add(Genre(name="Polka"))
        db.session.commit()
        gc.invalidate_taxonomy()
        assert gc.parent_genres("Polka") == ["Other"]

    def test_dedupes_and_orders_by_parent_position(self, app):
        result = gc.parent_genres("Techno, Punk, House, Punk Rock, Polka")
        assert result == ["Punk", "Electronic", "Other"]

    def test_empty_input(self, app):
        assert gc.parent_genres("") == []
        assert gc.parent_genres(None) == []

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
    def test_assign_recomputes_events(self, app, admin, make_event):
        polka = Genre(name="Polka")
        db.session.add(polka)
        db.session.commit()
        ev = make_event(genre="Polka")
        assert ev.parent_genres == ",Other,"
        updated_at = ev.updated_at

        gc.set_genre_parent(polka, _parent("Folk"), admin)
        db.session.refresh(ev)
        assert ev.parent_genres == ",Folk,"
        assert ev.updated_at == updated_at  # reclassifying is not an edit

    def test_new_event_uses_db_parent(self, app, admin, make_event):
        gc.set_genre_parent(_genre("Shoegaze"), _parent("Pop"), admin)
        assert make_event(genre="Shoegaze").parent_genres == ",Pop,"

    def test_rename_moves_texts_and_redirects(self, client, admin, make_event):
        db.session.add(PageText(kind="genre", key="hip-hop", locale="de", text="Hi"))
        db.session.commit()
        ev = make_event(genre="Rap")

        gc.rename_parent(_parent("Hip-Hop"), "Rap & Hip Hop", admin)
        db.session.refresh(ev)
        assert ev.parent_genres == ",Rap & Hip Hop,"
        parent = _parent("Rap & Hip Hop")
        assert parent.slug == "rap-hip-hop"
        assert PageText.query.filter_by(kind="genre").one().key == "rap-hip-hop"
        assert GenreSlugRedirect.query.one().slug == "hip-hop"

        resp = client.get("/genre/hip-hop/")
        assert resp.status_code == 301
        assert resp.headers["Location"].endswith("/genre/rap-hip-hop/")
        assert client.get("/genre/rap-hip-hop/").status_code == 200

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
        assert ev.parent_genres == ",Other,"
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
        assert ev.parent_genres == ",Rock,"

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

    def test_deleting_assigned_genre_recomputes_events(
        self, client, admin, login, make_event
    ):
        login(admin)
        ev = make_event(genre="Shoegaze")
        assert ev.parent_genres == ",Rock,"
        client.post(f"/genres/{_genre('Shoegaze').id}/delete")
        db.session.refresh(ev)
        assert ev.parent_genres == ",Other,"

    def test_bulk_assign_rows_and_tokens(self, client, admin, login, make_event):
        login(admin)
        db.session.add(Genre(name="Polka"))
        db.session.commit()
        gc.invalidate_taxonomy()
        make_event(name="Oompah", genre="Polka")
        ev = make_event(name="Yodel Night", genre="Jodel")

        html = client.get("/genres").data.decode()
        other = html.split('id="g-other"')[1]
        assert "Polka" in other and "Jodel" in other and "Yodel Night" in other
        assert "Powerviolence" not in other  # assigned genres aren't listed
        assert "Genres without a parent: 1" in html

        polka = _genre("Polka")
        folk = _parent("Folk").id
        resp = client.post(
            "/admin/genres/unassigned",
            data={
                f"genre-{polka.id}": folk,
                "token-1": folk,
                "token-name-1": "Jodel",
            },
        )
        assert resp.status_code == 302
        assert _genre("Polka").parent_id == folk
        assert _genre("Jodel").parent_id == folk
        db.session.refresh(ev)
        assert ev.parent_genres == ",Folk,"
        html = client.get("/genres").data.decode()
        assert "Every catalog genre has a parent." in html
        assert "Genres without a parent:" not in html

    def test_bulk_assign_is_all_or_nothing(self, client, admin, login):
        # A bad parent id in the token half of the form used to 400 after the
        # catalog-row half had already been committed.
        login(admin)
        db.session.add(Genre(name="Polka"))
        db.session.commit()
        gc.invalidate_taxonomy()
        polka = _genre("Polka")
        folk = _parent("Folk").id
        resp = client.post(
            "/admin/genres/unassigned",
            data={
                f"genre-{polka.id}": folk,
                "token-1": "999999",
                "token-name-1": "Jodel",
            },
        )
        assert resp.status_code == 400
        db.session.expire_all()
        assert _genre("Polka").parent_id is None
        assert Genre.query.filter_by(name="Jodel").first() is None

    def test_bulk_assign_bad_name_rolls_back(self, client, admin, login):
        login(admin)
        db.session.add(Genre(name="Polka"))
        db.session.commit()
        gc.invalidate_taxonomy()
        polka = _genre("Polka")
        folk = _parent("Folk").id
        resp = client.post(
            "/admin/genres/unassigned",
            data={
                f"genre-{polka.id}": folk,
                "token-1": folk,
                "token-name-1": "x" * 101,
            },
        )
        assert resp.status_code == 302
        db.session.expire_all()
        assert _genre("Polka").parent_id is None

    def test_weekly_image_accepts_db_parent(self, client, admin, login):
        login(admin)
        gc.create_parent("Noise Rock", admin)
        resp = client.get("/admin/weekly-image?genre=Noise+Rock")
        assert resp.status_code == 200
