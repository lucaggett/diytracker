"""Bands editing their own page (services/bands.py, blueprints/band.py)."""

import json

import pytest

from diytracker.models import ActionLog, BandMember, BandProfile, db
from diytracker.services import bands, seasonal
from diytracker.services.acts import set_origin
from diytracker.services.cache import bust_cache
from diytracker.services.transaction import unit_of_work

GOOD_THEME = {
    "bg": "#ffffff",
    "text": "#111111",
    "accent": "#ff2e88",
    "display_font": "heavy",
    "body_font": "sans",
    "texture": "halftone",
    "buttons": "pill",
    "align": "left",
    "seasonal": False,
}


@pytest.fixture
def vorax(app, make_event):
    """A local band with a page: one upcoming show (with a flyer), one past."""
    make_event(
        acts="Vorax, Madball", flyer="static/uploads/past.jpg", days_from_now=-30
    )
    upcoming = make_event(
        name="Release Show", acts="Vorax", flyer="static/uploads/next.jpg"
    )
    with unit_of_work():
        set_origin("vorax", "local", "research", name="Vorax", place="Zürich")
    bust_cache()
    return bands.act_for("vorax"), upcoming


@pytest.fixture
def member(make_user, vorax):
    user = make_user(email="drummer@example.com")
    db.session.add(BandMember(act_id=vorax[0].id, submitter_id=user.id))
    db.session.commit()
    return user


def _post_data(**overrides):
    # An unchecked checkbox posts nothing; "False" would read as checked.
    data = {k: v for k, v in GOOD_THEME.items() if k != "seasonal"}
    data.update(
        {
            "bio": "Noise from Zürich. https://vorax.example",
            "show_flyer_wall": "y",
            "show_calendar_feed": "y",
            "block_kind": ["heading", "link", "divider", "embed"],
            "block_label": ["Listen", "New LP", "", "Play the single"],
            "block_url": [
                "",
                "https://vorax.bandcamp.com/album/lp",
                "",
                "https://open.spotify.com/intl-de/track/4uLU6hMCjMI75M1A2tKUQC?si=x",
            ],
        }
    )
    data.update(overrides)
    return data


class TestTheme:
    def test_clean_theme_keeps_valid_values(self):
        assert bands.clean_theme(GOOD_THEME) == GOOD_THEME

    def test_clean_theme_drops_anything_else(self):
        theme = bands.clean_theme(
            {
                "bg": "red;}</style><script>",
                "accent": "#12345",
                "buttons": "javascript:alert(1)",
                "evil": "x",
            }
        )
        assert theme == bands.DEFAULT_THEME

    def test_clean_theme_reads_json_and_survives_garbage(self):
        assert bands.clean_theme(json.dumps(GOOD_THEME)) == GOOD_THEME
        assert bands.clean_theme("{not json") == bands.DEFAULT_THEME
        assert bands.clean_theme(None) == bands.DEFAULT_THEME

    def test_seasonal_is_off_unless_exactly_true(self):
        assert bands.DEFAULT_THEME["seasonal"] is False
        assert bands.clean_theme({"seasonal": True})["seasonal"] is True
        for value in ("yes", 1, "true", None):
            assert bands.clean_theme({"seasonal": value})["seasonal"] is False

    def test_unreadable_pair_falls_back(self):
        theme = bands.clean_theme({"bg": "#777777", "text": "#888888"})
        assert (theme["bg"], theme["text"]) == (
            bands.DEFAULT_THEME["bg"],
            bands.DEFAULT_THEME["text"],
        )

    def test_problems(self):
        assert bands.theme_problems(GOOD_THEME) == []
        assert bands.theme_problems({**GOOD_THEME, "bg": "white"})
        assert bands.theme_problems({**GOOD_THEME, "bg": "#eeeeee", "text": "#dddddd"})

    def test_button_text_picks_the_readable_ink(self):
        assert bands.on_color("#f5d400") == "#0a0a0a"
        assert bands.on_color("#120a2a") == "#ffffff"

    def test_style_holds_only_colors(self):
        style = bands.theme_style(bands.clean_theme(GOOD_THEME))
        assert style == (
            "--band-bg:#ffffff;--band-text:#111111;"
            "--band-accent:#ff2e88;--band-on-accent:#0a0a0a;"
        )


class TestEmbeds:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            (
                "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10",
                ("youtube", "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"),
            ),
            (
                "https://youtu.be/dQw4w9WgXcQ",
                ("youtube", "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"),
            ),
            (
                "https://open.spotify.com/intl-de/album/4uLU6hMCjMI75M1A2tKUQC",
                (
                    "spotify",
                    "https://open.spotify.com/embed/album/4uLU6hMCjMI75M1A2tKUQC",
                ),
            ),
            (
                (
                    '<iframe style="border: 0;" src="https://bandcamp.com/EmbeddedPlayer/'
                    'album=123/size=large/bgcol=ffffff/" seamless></iframe>'
                ),
                (
                    "bandcamp",
                    "https://bandcamp.com/EmbeddedPlayer/album=123/size=large/bgcol=ffffff/",
                ),
            ),
            (
                (
                    '<iframe src="https://w.soundcloud.com/player/?url=https%3A//'
                    'api.soundcloud.com/tracks/42&amp;color=%23ff5500"></iframe>'
                ),
                (
                    "soundcloud",
                    (
                        "https://w.soundcloud.com/player/?url="
                        "https%3A%2F%2Fapi.soundcloud.com%2Ftracks%2F42"
                    ),
                ),
            ),
        ],
    )
    def test_recognised(self, raw, expected):
        assert bands.embed_src(raw) == expected

    @pytest.mark.parametrize(
        "raw",
        [
            "javascript:alert(1)",
            "https://evil.example/embed",
            "https://www.youtube.com/watch?v=short",
            'https://bandcamp.com/EmbeddedPlayer/album=1"onload=x/',
            "https://vorax.bandcamp.com/album/lp",  # a page, not a player
            "https://w.soundcloud.com/player/?url=https://evil.example/x",
            "",
        ],
    )
    def test_rejected(self, raw):
        assert bands.embed_src(raw) is None

    def test_platform_of(self):
        assert bands.platform_of("https://vorax.bandcamp.com/") == "Bandcamp"
        assert bands.platform_of("https://www.instagram.com/vorax") == "Instagram"
        assert bands.platform_of("https://notbandcamp.com/") is None
        assert bands.platform_of("https://vorax.ch") is None


class TestPublicPage:
    def test_unclaimed_page_gets_the_house_zone(self, client, vorax):
        html = client.get("/en/bands/vorax/").data.decode()
        assert 'id="band-zone"' in html
        assert 'data-buttons="stamp"' in html
        # Next show card, flyer wall and the band's calendar feed.
        assert "Next show" in html
        assert f'href="/en/events/{vorax[1].id}/"' in html
        assert "static/uploads/next.jpg" in html and "static/uploads/past.jpg" in html
        assert "calendar.ics?band=vorax" in html
        assert "Is this your band?" in html
        assert "Edit this page" not in html

    def test_claimed_page(self, client, vorax, member, login):
        login(member)
        assert client.post("/band/vorax/", data=_post_data()).status_code == 302
        html = client.get("/en/bands/vorax/").data.decode()
        assert "--band-bg:#ffffff" in html
        assert 'data-display="heavy"' in html
        assert "Noise from Zürich." in html
        assert '<a href="https://vorax.example"' in html  # bio is linkified
        assert (
            'href="https://vorax.bandcamp.com/album/lp" rel="nofollow noopener"' in html
        )
        assert "Bandcamp" in html
        assert '<h2 class="band-heading">Listen</h2>' in html
        # Players are click-to-load: the URL is there, the iframe is not.
        assert (
            'data-src="https://open.spotify.com/embed/track/4uLU6hMCjMI75M1A2tKUQC"'
            in html
        )
        assert "<iframe" not in html
        assert "Is this your band?" not in html
        assert '<meta name="description" content="Noise from Zürich.' in html

    def test_sections_can_be_switched_off(self, client, vorax, member, login):
        login(member)
        data = _post_data()
        del data["show_flyer_wall"], data["show_calendar_feed"]
        client.post("/band/vorax/", data=data)
        html = client.get("/en/bands/vorax/").data.decode()
        assert "Flyer wall" not in html
        assert "calendar.ics?band=vorax" not in html
        # The next show is the band's own data and always shows.
        assert "Next show" in html

    def test_no_site_nav(self, client, vorax):
        html = client.get("/en/bands/vorax/").data.decode()
        assert "<nav" not in html
        assert 'href="/en/map/"' not in html
        # The page keeps a way back (at the bottom), and the footer stays.
        assert "Back to calendar" in html
        assert "<footer" in html

    def test_other_public_pages_keep_the_nav(self, client):
        assert "<nav" in client.get("/en/").data.decode()

    def test_seasonal_off_by_default(self, client, vorax, member, login, monkeypatch):
        monkeypatch.setattr(seasonal, "seasonal_theme", lambda: "christmas")
        # Unclaimed, and claimed without opting in: plain either way.
        assert "xmas-" not in client.get("/en/bands/vorax/").data.decode()
        login(member)
        client.post("/band/vorax/", data=_post_data())
        html = client.get("/en/bands/vorax/").data.decode()
        assert "theme-christmas" not in html
        assert "xmas-" not in html

    def test_seasonal_opt_in(self, client, vorax, member, login, monkeypatch):
        monkeypatch.setattr(seasonal, "seasonal_theme", lambda: "christmas")
        login(member)
        client.post("/band/vorax/", data=_post_data(seasonal="y"))
        assert bands.clean_theme(BandProfile.query.one().theme)["seasonal"] is True
        assert 'checked class="w-4 h-4 accent-bleed" id="seasonal"' in (
            client.get("/band/vorax/").data.decode()
        )
        html = client.get("/en/bands/vorax/").data.decode()
        assert "theme-christmas" in html
        assert 'class="xmas-snow"' in html
        assert 'class="xmas-lights"' in html

    def test_seasonal_opt_in_is_plain_out_of_season(
        self, client, vorax, member, login, monkeypatch
    ):
        monkeypatch.setattr(seasonal, "seasonal_theme", lambda: None)
        login(member)
        client.post("/band/vorax/", data=_post_data(seasonal="y"))
        assert "xmas-" not in client.get("/en/bands/vorax/").data.decode()

    # One account per test: the app fixture holds a single app context, so
    # current_user()'s cache on g would outlive a mid-test login switch.
    def test_no_edit_link_for_others(self, client, vorax, login, make_user):
        login(make_user(email="stranger@example.com"))
        assert "Edit this page" not in client.get("/en/bands/vorax/").data.decode()

    def test_edit_link_for_editors(self, client, vorax, member, login):
        login(member)
        assert "Edit this page" in client.get("/en/bands/vorax/").data.decode()

    def test_csp_allows_only_the_player_hosts(self, client, vorax):
        csp = client.get("/en/bands/vorax/").headers["Content-Security-Policy"]
        assert (
            "frame-src https://bandcamp.com https://open.spotify.com "
            "https://www.youtube-nocookie.com https://w.soundcloud.com;" in csp
        )


class TestCalendarFeed:
    def test_band_feed_has_only_its_shows(self, client, vorax, make_event):
        make_event(name="Someone Else", acts="Madball")
        body = client.get("/calendar.ics?band=vorax").data.decode()
        assert "Release Show" in body
        assert "Someone Else" not in body
        assert "Vorax" in body

    def test_unknown_band_404s(self, client):
        assert client.get("/calendar.ics?band=nobody").status_code == 404


class TestEditor:
    def test_needs_login(self, client, vorax):
        resp = client.get("/band/vorax/")
        assert resp.status_code == 302 and "/login" in resp.headers["Location"]

    def test_non_member_is_refused(self, client, vorax, make_user, login):
        login(make_user(email="stranger@example.com"))
        assert client.get("/band/vorax/").status_code == 403
        assert client.post("/band/vorax/", data=_post_data()).status_code == 403
        assert BandProfile.query.count() == 0

    def test_member_sees_editor_and_preview(self, client, vorax, member, login):
        login(member)
        html = client.get("/band/vorax/").data.decode()
        assert 'id="band-editor"' in html
        assert 'id="band-zone"' in html
        assert "Next show" in html
        assert "band_editor.js" in html

    def test_dashboard_redirects_a_single_band(self, client, vorax, member, login):
        login(member)
        resp = client.get("/band/")
        assert resp.status_code == 302 and resp.headers["Location"].endswith(
            "/band/vorax/"
        )

    def test_save(self, client, vorax, member, login):
        login(member)
        resp = client.post("/band/vorax/", data=_post_data())
        assert resp.status_code == 302
        profile = BandProfile.query.one()
        assert bands.clean_theme(profile.theme) == GOOD_THEME
        assert [(b.position, b.kind, b.label) for b in profile.blocks] == [
            (0, "heading", "Listen"),
            (1, "link", "New LP"),
            (2, "divider", None),
            (3, "embed", "Play the single"),
        ]
        # The embed is stored as the rebuilt player URL, not as pasted.
        assert profile.blocks[3].url == (
            "https://open.spotify.com/embed/track/4uLU6hMCjMI75M1A2tKUQC"
        )
        assert ActionLog.query.filter_by(action="band.edit").count() == 1

    def test_reorder_and_remove(self, client, vorax, member, login):
        login(member)
        client.post("/band/vorax/", data=_post_data())
        client.post(
            "/band/vorax/",
            data=_post_data(
                block_kind=["link", "heading"],
                block_label=["New LP", "Listen"],
                block_url=["https://vorax.bandcamp.com/album/lp", ""],
            ),
        )
        profile = BandProfile.query.one()
        assert [b.kind for b in profile.blocks] == ["link", "heading"]

    @pytest.mark.parametrize(
        "overrides",
        [
            {"block_url": ["", "javascript:alert(1)", "", ""]},
            {"block_url": ["", "https://x.example", "", "https://evil.example/player"]},
            {"bg": "#eeeeee", "text": "#dddddd"},
            {"accent": "red;}</style>"},
        ],
    )
    def test_bad_input_saves_nothing(self, client, vorax, member, login, overrides):
        login(member)
        resp = client.post("/band/vorax/", data=_post_data(**overrides))
        assert resp.status_code == 422
        assert BandProfile.query.count() == 0
        html = resp.data.decode()
        # The band's input comes back for fixing, escaped.
        assert '</style>"' not in html

    def test_admin_can_edit_any_band(self, client, vorax, admin, login):
        login(admin)
        assert client.get("/band/vorax/").status_code == 200

    def test_nav_links_the_band(self, client, vorax, member, login):
        login(member)
        html = client.get("/submit").data.decode()
        assert 'href="/band/"' in html


class TestAdminMembers:
    def test_grant_and_revoke(self, client, vorax, admin, login, make_user):
        user = make_user(email="Singer@Example.com")
        login(admin)
        resp = client.post(
            "/admin/bands/members",
            data={"slug": "vorax", "email": "singer@example.com"},
        )
        assert resp.status_code == 302
        member = BandMember.query.one()
        assert member.submitter_id == user.id
        assert (
            "singer@example.com"
            in client.get("/admin/bands?origin=local").data.decode().lower()
        )

        client.post(f"/admin/bands/members/{member.id}/delete")
        assert BandMember.query.count() == 0
        actions = [row.action for row in ActionLog.query.order_by(ActionLog.id)]
        assert actions == ["band.grant", "band.revoke"]

    def test_unknown_account(self, client, vorax, admin, login):
        login(admin)
        client.post(
            "/admin/bands/members",
            data={"slug": "vorax", "email": "nobody@example.com"},
        )
        assert BandMember.query.count() == 0

    def test_requires_admin(self, client, vorax, member, login):
        login(member)
        resp = client.post(
            "/admin/bands/members",
            data={"slug": "vorax", "email": "drummer@example.com"},
        )
        assert resp.status_code == 403


def _png_bytes():
    from io import BytesIO

    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (40, 40), "red").save(buf, "PNG")
    return buf.getvalue()


SEED_ENTRY = {
    "slug": "vorax",
    "source": "https://linktr.ee/vorax",
    "avatar": "https://ugc.production.linktr.ee/abc_avatar.png",
    "bio": "Noise from Zürich.",
    "blocks": [
        ["embed", "New single", "https://youtu.be/dQw4w9WgXcQ"],
        ["heading", "Listen", ""],
        ["link", "Bandcamp", "https://vorax.bandcamp.com"],
    ],
}


class TestSeed:
    def test_seed_fills_bio_blocks_and_logo(self, app, vorax):
        with unit_of_work():
            ok, problems = bands.seed_profile(
                vorax[0],
                SEED_ENTRY,
                app.config["UPLOAD_FOLDER"],
                fetch_image=lambda url: _png_bytes(),
            )
        assert ok and problems == []
        profile = BandProfile.query.one()
        assert profile.bio == "Noise from Zürich."
        assert profile.logo and profile.logo.endswith(".png")
        assert [(b.kind, b.label) for b in profile.blocks] == [
            ("embed", "New single"),
            ("heading", "Listen"),
            ("link", "Bandcamp"),
        ]
        assert bands.clean_theme(profile.theme) == bands.DEFAULT_THEME

    def test_seed_never_overwrites_a_profile(self, app, vorax, member, login, client):
        login(member)
        client.post("/band/vorax/", data=_post_data())
        ok, problems = bands.seed_profile(
            vorax[0], SEED_ENTRY, app.config["UPLOAD_FOLDER"], lambda url: None
        )
        assert not ok and problems == ["already has a profile"]
        assert BandProfile.query.one().bio.startswith("Noise from Zürich. https://")

    def test_overwrite_replaces_a_prefilled_profile(self, app, vorax):
        folder = app.config["UPLOAD_FOLDER"]
        with unit_of_work():
            bands.seed_profile(vorax[0], SEED_ENTRY, folder, lambda url: _png_bytes())
        first_logo = BandProfile.query.one().logo
        entry = {**SEED_ENTRY, "bio": "New bio.", "blocks": SEED_ENTRY["blocks"][-1:]}
        ok, problems = bands.seed_profile(vorax[0], entry, folder, lambda url: None)
        assert not ok and problems == ["already has a profile"]
        with unit_of_work():
            ok, problems = bands.seed_profile(
                vorax[0], entry, folder, lambda url: None, overwrite=True
            )
        assert ok and problems == ["avatar not loaded", "kept the previous logo"]
        profile = BandProfile.query.one()
        assert profile.bio == "New bio."
        assert [b.label for b in profile.blocks] == ["Bandcamp"]
        assert profile.logo == first_logo

    def test_overwrite_never_touches_a_claimed_page(
        self, app, vorax, member, login, client
    ):
        login(member)
        client.post("/band/vorax/", data=_post_data())
        ok, problems = bands.seed_profile(
            vorax[0],
            SEED_ENTRY,
            app.config["UPLOAD_FOLDER"],
            lambda url: None,
            overwrite=True,
        )
        assert not ok and problems == ["claimed by the band, never overwritten"]
        assert BandProfile.query.one().bio.startswith("Noise from Zürich. https://")

    def test_seed_refuses_a_bad_block(self, app, vorax):
        entry = {**SEED_ENTRY, "blocks": [["link", "x", "javascript:alert(1)"]]}
        ok, problems = bands.seed_profile(
            vorax[0], entry, app.config["UPLOAD_FOLDER"], lambda url: None
        )
        assert not ok
        assert "links must start with http:// or https://" in problems[0]
        assert BandProfile.query.count() == 0

    def test_seed_without_avatar_still_seeds(self, app, vorax):
        with unit_of_work():
            ok, problems = bands.seed_profile(
                vorax[0], SEED_ENTRY, app.config["UPLOAD_FOLDER"], lambda url: None
            )
        assert ok and problems == ["avatar not loaded"]
        assert BandProfile.query.one().logo is None

    @pytest.mark.parametrize(
        "url",
        [
            "https://evil.example/avatar.png",
            "http://ugc.production.linktr.ee/a.png",
            "http://f4.bcbits.com/img/1_10.jpg",
            "https://mx3.ch.evil.example/rails/a.jpg",
            "https://f4.bcbits.com.evil.example/img/1_10.jpg",
            "file:///etc/passwd",
            None,
        ],
    )
    def test_avatar_only_from_allowed_hosts_over_https(self, url):
        assert bands._fetch_seed_image(url) is None

    def test_seeded_page_keeps_pitching_until_a_member_exists(
        self, app, client, vorax, make_user
    ):
        with unit_of_work():
            bands.seed_profile(
                vorax[0], SEED_ENTRY, app.config["UPLOAD_FOLDER"], lambda url: None
            )
        html = client.get("/en/bands/vorax/").data.decode()
        assert "We put this page together from your public links." in html
        assert "you can design this page yourself" not in html
        user = make_user(email="drummer@example.com")
        db.session.add(BandMember(act_id=vorax[0].id, submitter_id=user.id))
        db.session.commit()
        html = client.get("/en/bands/vorax/").data.decode()
        assert "We put this page together" not in html
        assert "Is this your band?" not in html

    def test_fill_logo_changes_only_a_missing_logo(self, app, vorax):
        folder = app.config["UPLOAD_FOLDER"]
        act = vorax[0]
        assert bands.fill_logo(act, SEED_ENTRY, folder) == (False, ["no profile"])
        with unit_of_work():
            bands.seed_profile(act, SEED_ENTRY, folder, lambda url: None)
        BandProfile.query.one().bio = "Edited by an admin."
        db.session.commit()
        failed = bands.fill_logo(act, SEED_ENTRY, folder, lambda url: None)
        assert failed == (False, ["avatar not loaded"])
        with unit_of_work():
            ok, problems = bands.fill_logo(
                act, SEED_ENTRY, folder, lambda url: _png_bytes()
            )
        assert ok and problems == []
        profile = BandProfile.query.one()
        assert profile.logo
        assert profile.bio == "Edited by an admin."
        assert len(profile.blocks) == len(SEED_ENTRY["blocks"])
        again = bands.fill_logo(act, SEED_ENTRY, folder, lambda url: _png_bytes())
        assert again == (False, ["already has a logo"])

    def test_fill_logo_never_touches_a_claimed_page(
        self, app, vorax, member, login, client
    ):
        login(member)
        client.post("/band/vorax/", data=_post_data())
        ok, problems = bands.fill_logo(
            vorax[0], SEED_ENTRY, app.config["UPLOAD_FOLDER"], lambda u: _png_bytes()
        )
        assert not ok and problems == ["claimed by the band, never overwritten"]

    def test_cli_fill_logos(self, app, vorax, tmp_path, monkeypatch):
        from diytracker.cli import bands_seed_command

        path = tmp_path / "seed.json"
        path.write_text(json.dumps({"bands": [SEED_ENTRY]}))
        runner = app.test_cli_runner()
        monkeypatch.setattr(bands, "_fetch_seed_image", lambda url: None)
        runner.invoke(bands_seed_command, [str(path)])
        monkeypatch.setattr(bands, "_fetch_seed_image", lambda url: _png_bytes())
        out = runner.invoke(bands_seed_command, [str(path), "--fill-logos"]).output
        assert "vorax: logo added" in out
        assert "Added 1 logos." in out
        assert BandProfile.query.one().logo
        both = [str(path), "--fill-logos", "--overwrite"]
        assert runner.invoke(bands_seed_command, both).exit_code != 0

    def test_cli(self, app, vorax, tmp_path, monkeypatch):
        from diytracker.cli import bands_seed_command

        monkeypatch.setattr(bands, "_fetch_seed_image", lambda url: _png_bytes())
        path = tmp_path / "seed.json"
        unknown = {**SEED_ENTRY, "slug": "nobody"}
        path.write_text(json.dumps({"bands": [SEED_ENTRY, unknown]}))
        runner = app.test_cli_runner()
        out = runner.invoke(bands_seed_command, [str(path)]).output
        assert "vorax: seeded" in out
        assert "nobody: skipped, no band page" in out
        assert ActionLog.query.filter_by(action="band.seed").count() == 1
        # A second run leaves the page alone.
        out = runner.invoke(bands_seed_command, [str(path)]).output
        assert "vorax: skipped (already has a profile)" in out
        out = runner.invoke(bands_seed_command, [str(path), "--overwrite"]).output
        assert "vorax: overwritten" in out
        assert ActionLog.query.filter_by(action="band.seed").count() == 2


RESEARCH_AVATARS = {
    "band_linktrees.json": ("https://ugc.production.linktr.ee/",),
    "band_bandcamps.json": ("https://f4.bcbits.com/img/",),
    "band_pictures.json": ("https://f4.bcbits.com/img/", "https://mx3.ch/rails/"),
}


@pytest.mark.parametrize("filename", RESEARCH_AVATARS)
def test_band_research_file_is_valid(filename):
    """The committed research files load cleanly through the editor's own
    block validation."""
    from pathlib import Path

    from werkzeug.datastructures import MultiDict

    data = json.loads(
        (Path(__file__).parent.parent / "data" / filename).read_text(encoding="utf-8")
    )
    slugs = [entry["slug"] for entry in data["bands"]]
    assert len(slugs) == len(set(slugs))
    for entry in data["bands"]:
        form = MultiDict()
        for kind, label, url in entry["blocks"]:
            form.add("block_kind", kind)
            form.add("block_label", label)
            form.add("block_url", url)
        blocks, problems = bands.parse_blocks(form)
        assert problems == [], entry["slug"]
        assert len(blocks) == len(entry["blocks"]), entry["slug"]
        assert entry["avatar"].startswith(RESEARCH_AVATARS[filename])


def test_band_research_files_do_not_overlap():
    """A band in two files would be skipped on the second load, or
    overwritten with --overwrite."""
    from pathlib import Path

    data = Path(__file__).parent.parent / "data"
    slugs = [
        entry["slug"]
        for name in RESEARCH_AVATARS
        for entry in json.loads((data / name).read_text(encoding="utf-8"))["bands"]
    ]
    assert len(slugs) == len(set(slugs))


class TestBandOnlyAccounts:
    """Every logged-in account used to be a full submitter, so an account
    made only so a band could edit its page could also publish events
    straight to the calendar, add genres and tags, and spend flyer-reading
    API calls. can_submit separates the two."""

    @pytest.fixture
    def band_only(self, make_user, vorax):
        user = make_user(email="bassist@example.com", can_submit=False)
        db.session.add(BandMember(act_id=vorax[0].id, submitter_id=user.id))
        db.session.commit()
        return user

    @pytest.mark.parametrize(
        ("method", "url"),
        [
            ("get", "/submit"),
            ("post", "/submit"),
            ("get", "/genres"),
            ("post", "/tags"),
            ("get", "/api/band_names"),
            ("get", "/api/lineup_match"),
            ("post", "/api/extract_flyer"),
        ],
    )
    def test_cannot_submit_or_curate(self, client, login, band_only, method, url):
        login(band_only)
        assert getattr(client, method)(url).status_code == 403

    def test_can_still_edit_its_band(self, client, login, band_only):
        login(band_only)
        assert client.get("/band/vorax/").status_code == 200

    def test_nav_offers_the_band_not_submit(self, client, login, band_only):
        login(band_only)
        html = client.get("/band/vorax/").data.decode()
        assert 'href="/submit"' not in html
        assert 'href="/band/"' in html

    def test_promoter_may_submit_without_the_flag(self, client, login, make_user):
        login(make_user(is_promoter=True, can_submit=False))
        assert client.get("/submit").status_code == 200

    def test_new_account_defaults_to_no_submit(self, app):
        from diytracker.models import Submitter

        user = Submitter(email="fresh@example.com")
        db.session.add(user)
        db.session.commit()
        assert user.can_submit is False
        assert not user.may_submit
