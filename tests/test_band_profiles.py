"""Bands editing their own page (services/bands.py, blueprints/band.py)."""

import json

import pytest

from diytracker.models import ActionLog, BandMember, BandProfile, db
from diytracker.services import bands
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
    data = dict(GOOD_THEME)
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
