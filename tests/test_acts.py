"""Band pages for local acts (services/acts.py, /bands/<slug>/)."""

import json
import re

import pytest

from diytracker.models import Act, ActionLog, db
from diytracker.services.acts import (
    WHOLE_NAMES,
    act_directory,
    classify_from_tags,
    classify_unrowed_from_tags,
    match_lineup,
    set_alias,
    set_origin,
    split_lineup,
)
from diytracker.services.cache import bust_cache
from diytracker.services.transaction import unit_of_work


def _names(raw, event_name=None):
    return [name for name, _tags in split_lineup(raw, event_name)]


def _keep_names(raw, keep):
    return [name for name, _tags in split_lineup(raw, keep=keep)]


class TestSplitLineup:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Morbyda (DE) / Blackened Speed Metal", ["Morbyda"]),
            ("MADBALL [US] + Guests", ["MADBALL"]),
            ("PISSE [SYNTH PUNK, DE] - LE REZ-USINE x BONGO JOE", ["PISSE"]),
            (
                "FRI:\nJUGO ÜRDENS, ELOI(DJ Set)\nSA:\nTIAVO",
                ["JUGO ÜRDENS", "ELOI", "TIAVO"],
            ),
            ("- Devils Rage\n- Voice Of Ruin", ["Devils Rage", "Voice Of Ruin"]),
            ("PICTURE THIS @ Alhambra", ["PICTURE THIS"]),
            (
                "Hunted like thieves (CH) //Unified Move (CH)",
                ["Hunted like thieves", "Unified Move"],
            ),
            ("AC/DC, Rez-Usine", ["AC/DC", "Rez-Usine"]),
            ("Expellow CH, TBA, special guests", ["Expellow"]),
            ("Blaufinger x Plutopower2000", ["Blaufinger", "Plutopower2000"]),
            ("DJ Bravocado, Afterparty by Mr. Decay, ESA", ["ESA"]),
            ("FREITAG (Rock / Garage), Band A, band a", ["Band A"]),
            ("VIRAL PAIN X FRANST", ["VIRAL PAIN", "FRANST"]),
            ("The Monsters vs. The Attycs", ["The Monsters", "The Attycs"]),
            ("Afterparty\nby Sternsnoops x KIFF Allstars, ESA", ["ESA"]),
            (
                "Ektomorf (HUN) & Fear Lab (CH) & I Chose Hell (GER)",
                ["Ektomorf", "Fear Lab", "I Chose Hell"],
            ),
            ("betty & the surf-maniacs", ["betty & the surf-maniacs"]),
            ("In'litnm(e)nt (LP RELEASE)", ["In'litnm(e)nt"]),
            ("Farabi(Japan)", ["Farabi"]),
            (
                "Mittwoch, 01. Juli 2026\n- Taoist\nDonnerstag, 02. Juli 2026\n- Hyora",
                ["Taoist", "Hyora"],
            ),
            ("12.06.2026, Vorax, 3 août", ["Vorax"]),
        ],
    )
    def test_real_world_lineups(self, raw, expected):
        assert _names(raw) == expected

    def test_event_name_is_not_an_act(self):
        assert _names("Metal Monday, Vorax", event_name="Metal Monday") == ["Vorax"]

    def test_tags_stay_with_their_name(self):
        lineup = dict(split_lineup("Hunted (CH) // Madball [US]\nExpellow CH"))
        assert lineup == {"Hunted": ["CH"], "Madball": ["US"], "Expellow": ["CH"]}

    def test_all_caps_names_keep_a_last_word_that_is_a_code(self):
        """Scraped line-ups are often ALL CAPS, and every last word that
        happened to be a country code was cut off as a tag: "LET IT BE"
        became the band "LET IT", marked foreign."""
        lineup = dict(
            split_lineup("JUST SAY NO, BEAT IT, LET IT BE, ALL OF US, VORAX (IT)")
        )
        assert lineup == {
            "JUST SAY NO": [],
            "BEAT IT": [],
            "LET IT BE": [],
            "ALL OF US": [],
            "VORAX": ["IT"],
        }

    def test_a_stored_name_with_a_comma_stays_whole(self):
        """A name with a comma came out as two bands, from a scraped comma
        list and from the submit form, which saved the comma as a line
        break."""
        keep = {"now-vorax"}
        assert _keep_names("Days Of Ruin, Now, Vorax", keep) == [
            "Days Of Ruin",
            "Now, Vorax",
        ]
        assert _keep_names("Decay Remains + Now\nVorax + Drill", keep) == [
            "Decay Remains",
            "Now, Vorax",
            "Drill",
        ]
        assert _names("Days Of Ruin, Now, Vorax") == ["Days Of Ruin", "Now", "Vorax"]

    @pytest.mark.parametrize("name", WHOLE_NAMES)
    def test_a_hardcoded_name_is_whole_without_being_stored(self, name):
        assert _names(name) == [name]
        assert _names(f"Vorax, {name.upper()}, Drill") == ["Vorax", name, "Drill"]
        assert _names(f"Vorax + {name.replace(', ', chr(10))} + Drill") == [
            "Vorax",
            name,
            "Drill",
        ]
        assert split_lineup(f"{name} (CH) & Vorax (DE)") == [
            (name, ["CH"]),
            ("Vorax", ["DE"]),
        ]

    def test_an_ampersand_next_to_a_hardcoded_name_separates(self):
        assert _names("ERICA DAWN LYLE & DIFFERENT, SEPARATE BAND & DANI MURIEL") == [
            "ERICA DAWN LYLE",
            "Different, Separate Band",
            "DANI MURIEL",
        ]
        assert _names("betty & the surf-maniacs") == ["betty & the surf-maniacs"]

    def test_a_stored_name_keeps_a_last_word_that_is_a_code(self):
        assert _keep_names("JUGO ÜRDENS, OG LU, TIAVO", {"og-lu"}) == [
            "JUGO ÜRDENS",
            "OG LU",
            "TIAVO",
        ]
        assert _names("OG LU") == ["OG"]

    def test_all_caps_names_still_lose_a_plain_country_code(self):
        assert dict(split_lineup("EXPELLOW CH, MADBALL USA, HUNTED DE")) == {
            "EXPELLOW": ["CH"],
            "MADBALL": ["USA"],
            "HUNTED": ["DE"],
        }


class TestClassifyFromTags:
    @pytest.mark.parametrize(
        ("tags", "origin"),
        [
            (["CH"], "local"),
            (["ZH"], "local"),
            (["GRIND - ST GALLEN"], "local"),
            (["WEST SWITZERLAND HARDCORE"], "local"),
            (["KONSTANZ"], "local"),
            (["DE"], "foreign"),
            (["HARDCORE, DE"], "foreign"),
            (["BE"], "unknown"),
            (["FR"], "unknown"),
            (["CH", "DE"], "unknown"),
            ([], "unknown"),
        ],
    )
    def test_origin(self, tags, origin):
        assert classify_from_tags(tags)[0] == origin


@pytest.fixture
def local_band(app):
    def _mark(slug, name, origin="local", source="research", place="Zürich"):
        with unit_of_work():
            set_origin(slug, origin, source, name=name, place=place)
        bust_cache()

    return _mark


class TestPrecedence:
    def test_weaker_source_never_overwrites(self, app):
        with unit_of_work():
            assert set_origin("vorax", "local", "admin", name="Vorax")
            assert not set_origin("vorax", "foreign", "research", name="Vorax")
            assert not set_origin("vorax", "foreign", "tag", name="Vorax")
        assert Act.query.filter_by(slug="vorax").one().origin == "local"

    def test_stronger_source_overwrites(self, app):
        with unit_of_work():
            set_origin("vorax", "unknown", "tag", name="Vorax")
            assert set_origin("vorax", "local", "research", name="Vorax")
        assert Act.query.filter_by(slug="vorax").one().source == "research"

    def test_classify_writes_tag_rows_only_for_decided_acts(self, app, make_event):
        make_event(acts="Hunted (CH), Madball [US], Vorax")
        make_event(acts="Hunted (CH), Madball [US], Vorax")
        with unit_of_work():
            counts = classify_unrowed_from_tags()
        assert counts == {"local": 1, "foreign": 1}
        assert Act.query.filter_by(slug="vorax").first() is None


class TestBandPage:
    def test_local_band_with_upcoming_show(self, client, make_event, local_band):
        ev = make_event(acts="Vorax, Madball")
        local_band("vorax", "Vorax")
        resp = client.get("/en/bands/vorax/")
        html = resp.data.decode()
        assert resp.status_code == 200
        assert "<h1" in html and "Vorax" in html
        assert f'href="/en/events/{ev.id}/"' in html
        ld = json.loads(
            re.search(
                r'application/ld\+json"[^>]*>(.*?)</script>', html, re.DOTALL
            ).group(1)
        )
        assert ld["@type"] == "MusicGroup"
        assert ld["foundingLocation"]["name"] == "Zürich"

    def test_local_band_with_two_past_shows(self, client, make_event, local_band):
        make_event(acts="Vorax", days_from_now=-40)
        make_event(acts="VORAX (CH)", days_from_now=-10)
        local_band("vorax", "Vorax")
        resp = client.get("/bands/vorax/")
        assert resp.status_code == 200
        assert client.get("/fr/bands/vorax/").status_code == 200

    def test_local_band_with_one_past_show_has_no_page(
        self, client, make_event, local_band
    ):
        make_event(acts="Vorax", days_from_now=-40)
        local_band("vorax", "Vorax")
        assert client.get("/bands/vorax/").status_code == 404

    @pytest.mark.parametrize("origin", ["foreign", "unknown", "not_a_band"])
    def test_non_local_has_no_page(self, client, make_event, local_band, origin):
        for _ in range(3):
            make_event(acts="Madball")
        local_band("madball", "Madball", origin=origin)
        assert client.get("/bands/madball/").status_code == 404

    def test_unclassified_has_no_page(self, client, make_event):
        for _ in range(3):
            make_event(acts="Madball")
        assert client.get("/bands/madball/").status_code == 404

    def test_spelling_variants_share_one_page(self, app, make_event):
        make_event(acts="REQUIEM")
        make_event(acts="Requiem")
        make_event(acts="Requiem")
        assert act_directory()["requiem"]["name"] == "Requiem"

    def test_hyphen_variants_fold_into_the_decided_slug(
        self, client, make_event, local_band
    ):
        make_event(acts="CRY-O-STATE CANNIBALISM")
        make_event(acts="Cryostate Cannibalism", days_from_now=-30)
        make_event(acts="Cryostate Cannibalism", days_from_now=-60)
        local_band("cry-o-state-cannibalism", "Cry-O-State Cannibalism")
        entry = act_directory()["cry-o-state-cannibalism"]
        assert len(entry["event_ids"]) == 3
        assert entry["spellings"] == [
            "CRY-O-STATE CANNIBALISM",
            "Cryostate Cannibalism",
        ]
        assert "cryostate-cannibalism" not in act_directory()
        resp = client.get("/en/bands/cryostate-cannibalism/")
        assert resp.status_code == 301
        assert resp.location.endswith("/en/bands/cry-o-state-cannibalism/")

    def test_alias_folds_a_misspelling(self, client, make_event, local_band):
        ev = make_event(acts="The Goodbye Jonnys")
        make_event(acts="The Goodbye Johnnys")
        local_band("the-goodbye-johnnys", "The Goodbye Johnnys")
        with unit_of_work():
            set_alias("the-goodbye-jonnys", "the-goodbye-johnnys", "research")
        bust_cache()
        assert len(act_directory()["the-goodbye-johnnys"]["event_ids"]) == 2
        assert client.get("/bands/the-goodbye-jonnys/").status_code == 301
        html = client.get(f"/en/events/{ev.id}/").data.decode()
        assert 'href="/en/bands/the-goodbye-johnnys/"' in html

    def test_alias_catches_its_hyphen_variants(self, make_event, local_band):
        make_event(acts="aint your enn")
        make_event(acts="Ain't ur Enn")
        local_band("ain-t-ur-enn", "Ain't ur Enn")
        with unit_of_work():
            set_alias("ain-t-your-enn", "ain-t-ur-enn", "research")
        bust_cache()
        directory = act_directory()
        assert "aint-your-enn" not in directory
        assert len(directory["ain-t-ur-enn"]["event_ids"]) == 2

    def test_pair_splits_when_a_half_plays_alone(self, client, make_event, local_band):
        ev = make_event(
            acts="Viral Pain & XPRMTL BEATMONSTR, Akkuflexx & Hedonismus3000"
        )
        make_event(acts="VIRAL PAIN")
        local_band("viral-pain", "Viral Pain")
        directory = act_directory()
        assert len(directory["viral-pain"]["event_ids"]) == 2
        assert "xprmtl-beatmonstr" in directory
        assert "akkuflexx-hedonismus3000" in directory
        html = client.get(f"/en/events/{ev.id}/").data.decode()
        assert 'href="/en/bands/viral-pain/"' in html

    def test_event_page_links_only_local_bands(self, client, make_event, local_band):
        ev = make_event(name="Doom Night", acts="Vorax, Madball")
        local_band("vorax", "Vorax")
        html = client.get(f"/en/events/{ev.id}/").data.decode()
        assert 'href="/en/bands/vorax/"' in html
        assert "/bands/madball/" not in html
        ld = json.loads(
            re.search(
                r'application/ld\+json"[^>]*>(.*?)</script>', html, re.DOTALL
            ).group(1)
        )
        urls = {p["name"]: p.get("url") for p in ld["performer"]}
        assert urls["Vorax"].endswith("/bands/vorax/")
        assert urls["Madball"] is None

    def test_sitemap_lists_band_pages(self, client, make_event, local_band):
        make_event(acts="Vorax, Madball")
        local_band("vorax", "Vorax")
        data = client.get("/sitemap.xml").data.decode()
        assert "http://localhost/bands/vorax/" in data
        assert "/bands/madball/" not in data

    def test_bands_is_reserved(self, client):
        # "bands" never resolves as a canton slug: /bands/ is the directory.
        resp = client.get("/en/bands/")
        assert resp.status_code == 200
        assert "Local DIY &amp; punk bands from Switzerland" in resp.data.decode()


class TestAdminBands:
    def test_backstage_nav_links_bands(self, client, admin, login):
        login(admin)
        html = client.get("/admin/statistics").data.decode()
        assert 'href="/admin/bands"' in html
        # Page texts, analytics and statistics sit behind "More", which is
        # marked active when one of them is the current page.
        more = html[html.index("<details") : html.index("</details>")]
        for path in ("/admin/page-texts", "/admin/analytics", "/admin/statistics"):
            assert f'href="{path}"' in more
        assert "text-bleed underline" in more[: more.index("</summary>")]

    def test_requires_admin(self, client, make_user, login):
        login(make_user(is_admin=False))
        assert client.get("/admin/bands").status_code == 403

    def test_lists_unknowns_first(self, client, admin, login, make_event, local_band):
        make_event(acts="Vorax, Madball")
        local_band("vorax", "Vorax")
        login(admin)
        html = client.get("/admin/bands").data.decode()
        assert html.index("Madball") < html.index("Vorax")

    def test_same_as_makes_an_alias(self, client, admin, login, make_event):
        make_event(acts="The Goodbye Jonnys")
        login(admin)
        resp = client.post(
            "/admin/bands",
            data={
                "slug": "the-goodbye-jonnys",
                "name": "The Goodbye Jonnys",
                "origin": "unknown",
                "same_as": "The Goodbye Johnnys",
            },
        )
        assert resp.status_code == 302
        act = Act.query.filter_by(slug="the-goodbye-jonnys").one()
        assert (act.alias_of, act.source) == ("the-goodbye-johnnys", "admin")

    def test_marking_local_publishes_page(self, client, admin, login, make_event):
        make_event(acts="Madball")
        login(admin)
        resp = client.post(
            "/admin/bands",
            data={
                "slug": "madball",
                "name": "Madball",
                "origin": "local",
                "place": "Bern",
            },
        )
        assert resp.status_code == 302
        act = Act.query.filter_by(slug="madball").one()
        assert (act.origin, act.source, act.place) == ("local", "admin", "Bern")
        assert ActionLog.query.filter_by(action="act.origin").count() == 1
        assert client.get("/bands/madball/").status_code == 200


class TestCommands:
    def test_import_keeps_admin_rows(self, app, tmp_path):
        with unit_of_work():
            set_origin("vorax", "local", "admin", name="Vorax")
        path = tmp_path / "origins.csv"
        path.write_text(
            "slug,name,origin,place,evidence\n"
            "vorax,Vorax,foreign,Hamburg (DE),x\n"
            "requiem,Requiem,local,Siebnen (SZ),https://heavymetal.ch/artists/310\n",
            encoding="utf-8",
        )
        result = app.test_cli_runner().invoke(args=["acts", "import", str(path)])
        assert result.exit_code == 0, result.output
        assert Act.query.filter_by(slug="vorax").one().origin == "local"
        requiem = db.session.execute(
            db.select(Act).filter_by(slug="requiem")
        ).scalar_one()
        assert (requiem.origin, requiem.source) == ("local", "research")

    def test_import_alias_rows(self, app, tmp_path):
        path = tmp_path / "origins.csv"
        path.write_text(
            "slug,name,origin,place,evidence,alias_of\n"
            "the-goodbye-jonnys,The Goodbye Jonnys,,,typo,the-goodbye-johnnys\n",
            encoding="utf-8",
        )
        result = app.test_cli_runner().invoke(args=["acts", "import", str(path)])
        assert result.exit_code == 0, result.output
        act = Act.query.filter_by(slug="the-goodbye-jonnys").one()
        assert act.alias_of == "the-goodbye-johnnys"

    def test_import_rejects_bad_origin(self, app, tmp_path):
        path = tmp_path / "origins.csv"
        path.write_text(
            "slug,name,origin,place,evidence\nx,X,swiss,,\n", encoding="utf-8"
        )
        result = app.test_cli_runner().invoke(args=["acts", "import", str(path)])
        assert result.exit_code != 0


class TestQueueBands:
    """Approving a queue row assigns its line-up to bands."""

    @staticmethod
    def _scraped(performers, **kw):
        from datetime import date, time, timedelta

        from diytracker.models import ScrapedEvent

        rec = ScrapedEvent(
            source="petzi",
            url=kw.pop("url", "https://www.petzi.ch/en/events/1-x/"),
            title=kw.pop("title", "Queue Show"),
            performers=performers,
            styles="Punk",
            start_date=date.today() + timedelta(days=30),
            doors_open=time(20, 0),
            venue_name="Hall",
            city="Aarau",
            postal_code="5000",
            region="AG",
            **kw,
        )
        db.session.add(rec)
        db.session.commit()
        return rec

    def test_match_lineup_knows_spellings_and_suggests(self, make_event):
        make_event(acts="The Goodbye Johnnys, Vorax")
        make_event(acts="Cryostate Cannibalism")
        bust_cache()
        items = {
            i["slug"]: i
            for i in match_lineup(
                "VORAX, Cry-O-State Cannibalism, The Goodbye Jonnys (CH), Brandneu"
            )
        }
        assert items["vorax"]["kind"] == "known"
        known = items["cry-o-state-cannibalism"]
        assert known["kind"] == "known"
        assert known["match"]["slug"] == "cryostate-cannibalism"
        typo = items["the-goodbye-jonnys"]
        assert typo["kind"] == "new"
        assert typo["tag_origin"] == "local"
        assert [slug for slug, _e in typo["suggestions"]] == ["the-goodbye-johnnys"]
        assert items["brandneu"]["suggestions"] == []

    def test_queue_shows_the_picker(self, client, admin, login, make_event):
        login(admin)
        make_event(acts="The Goodbye Johnnys")
        bust_cache()
        self._scraped("Vorax, The Goodbye Jonnys")
        html = client.get("/queue").data.decode()
        assert 'name="band__the-goodbye-jonnys"' in html
        assert '<option value="the-goodbye-johnnys">' in html
        assert 'name="band__vorax"' in html  # unknown here: no event yet
        assert '<option value="The Goodbye Johnnys">' in html  # datalist

    def test_new_show_joins_its_known_band(self, client, admin, login, make_event):
        login(admin)
        make_event(acts="Vorax")
        bust_cache()
        rec = self._scraped("VORAX, Madball")
        client.post("/queue", data={"scraped_id": str(rec.id)})
        bust_cache()
        assert len(act_directory()["vorax"]["event_ids"]) == 2
        assert "madball" in act_directory()

    def test_same_as_choice_makes_an_alias(self, client, admin, login, make_event):
        login(admin)
        make_event(acts="The Goodbye Johnnys")
        bust_cache()
        rec = self._scraped("The Goodbye Jonnys")
        client.post(
            "/queue",
            data={
                "scraped_id": str(rec.id),
                "band__the-goodbye-jonnys": "the-goodbye-johnnys",
            },
        )
        act = Act.query.filter_by(slug="the-goodbye-jonnys").one()
        assert (act.alias_of, act.source) == ("the-goodbye-johnnys", "admin")
        bust_cache()
        assert len(act_directory()["the-goodbye-johnnys"]["event_ids"]) == 2
        log = ActionLog.query.filter_by(action="queue.approve").one()
        assert "the-goodbye-jonnys->the-goodbye-johnnys" in log.detail

    def test_typed_same_as_wins_over_the_select(self, client, admin, login, make_event):
        login(admin)
        make_event(acts="Ditchwarden")
        bust_cache()
        rec = self._scraped("Ditch Wardn")
        client.post(
            "/queue",
            data={
                "scraped_id": str(rec.id),
                "band__ditch-wardn": "new",
                "band_other__ditch-wardn": "Ditchwarden",
            },
        )
        act = Act.query.filter_by(slug="ditch-wardn").one()
        assert act.alias_of == "ditchwarden"

    def test_same_as_an_unknown_band_is_ignored(self, client, admin, login):
        login(admin)
        bust_cache()
        rec = self._scraped("Somebody")
        client.post(
            "/queue",
            data={"scraped_id": str(rec.id), "band_other__somebody": "Nobody Known"},
        )
        assert Act.query.count() == 0

    def test_new_band_with_origin(self, client, admin, login):
        login(admin)
        bust_cache()
        rec = self._scraped("Brandneu, Fremd (US), Heimat (CH)")
        client.post(
            "/queue",
            data={"scraped_id": str(rec.id), "band__brandneu": "new:local"},
        )
        origins = {a.slug: (a.origin, a.source) for a in Act.query}
        assert origins == {
            "brandneu": ("local", "admin"),
            "fremd": ("foreign", "tag"),
            "heimat": ("local", "tag"),
        }

    def test_tag_decides_an_undecided_known_band(
        self, client, admin, login, make_event
    ):
        login(admin)
        make_event(acts="Vorax")
        bust_cache()
        rec = self._scraped("Vorax (CH)")
        client.post("/queue", data={"scraped_id": str(rec.id)})
        act = Act.query.filter_by(slug="vorax").one()
        assert (act.origin, act.source) == ("local", "tag")

    def test_choice_survives_the_confirmation_page(
        self, client, admin, login, make_event
    ):
        login(admin)
        make_event(acts="The Goodbye Johnnys")
        bust_cache()
        rec = self._scraped("The Goodbye Jonnys")
        # Same night, so the approval stops and asks first.
        from datetime import datetime

        from diytracker.models import Event

        other = Event.query.first()
        other.date = datetime.combine(rec.start_date, datetime.min.time())
        db.session.commit()
        resp = client.post(
            "/queue",
            data={
                "scraped_id": str(rec.id),
                "band__the-goodbye-jonnys": "the-goodbye-johnnys",
            },
        )
        html = resp.data.decode()
        assert resp.status_code == 200
        assert 'name="band__the-goodbye-jonnys" value="the-goodbye-johnnys"' in html


class TestSubmitBands:
    """The submit page's live band picker."""

    @staticmethod
    def _data(acts, **extra):
        from datetime import date, timedelta

        return {
            "name": "Submitted Show",
            "date": (date.today() + timedelta(days=40)).strftime("%Y-%m-%d"),
            "doors": "20:00",
            "genre": ["Punk"],
            "acts": acts,
            "ticket_price": "15",
            "venue_id": "new",
            "venue_name": "The Cave",
            "venue_city": "Bern",
            "venue_plz": "3000",
            "venue_canton": "BE",
            **extra,
        }

    def test_page_has_the_picker(self, client, make_user, login, make_event):
        login(make_user())
        make_event(acts="The Goodbye Johnnys")
        bust_cache()
        html = client.get("/submit").data.decode()
        assert 'id="band-picker"' in html
        assert '<option value="The Goodbye Johnnys">' in html
        assert "BAND_PICKER_CONFIG" in html

    def test_edit_page_has_no_picker(self, client, admin, login, make_event):
        login(admin)
        ev = make_event()
        html = client.get(f"/admin/edit_event/{ev.id}").data.decode()
        assert 'id="band-picker"' not in html

    def test_api_matches_a_lineup(self, client, make_user, login, make_event):
        login(make_user())
        make_event(acts="The Goodbye Johnnys, Vorax")
        bust_cache()
        resp = client.get(
            "/api/lineup_match",
            query_string={"acts": "VORAX, The Goodbye Jonnys (CH)"},
        )
        items = resp.get_json()["acts"]
        assert [(i["slug"], i["kind"]) for i in items] == [
            ("vorax", "known"),
            ("the-goodbye-jonnys", "new"),
        ]
        assert items[0]["match"]["shows"] == 1
        assert items[1]["tag_origin"] == "local"
        assert [s["slug"] for s in items[1]["suggestions"]] == ["the-goodbye-johnnys"]

    def test_api_needs_a_login(self, client):
        resp = client.get("/api/lineup_match", query_string={"acts": "Vorax"})
        assert resp.status_code in (302, 401, 403)

    def test_band_names_api_lists_the_directory(
        self, client, make_user, login, make_event
    ):
        login(make_user())
        make_event(acts="Vorax, The Goodbye Johnnys")
        bust_cache()
        resp = client.get("/api/band_names")
        assert resp.get_json()["bands"] == ["The Goodbye Johnnys", "Vorax"]

    def test_band_names_api_needs_a_login(self, client):
        resp = client.get("/api/band_names")
        assert resp.status_code in (302, 401, 403)

    def test_event_forms_keep_acts_as_plain_text(
        self, client, admin, login, make_event
    ):
        """Contributors copy line-ups between the title and the acts field
        and tweak them: the one-item-per-act picker got in the way."""
        login(admin)
        ev = make_event()
        for url in ("/submit", f"/admin/edit_event/{ev.id}"):
            html = client.get(url).data.decode()
            assert 'id="acts"' in html
            assert "bandsUrl" not in html

    def test_admin_choice_is_an_admin_decision(self, client, admin, login, make_event):
        login(admin)
        make_event(acts="The Goodbye Johnnys")
        bust_cache()
        resp = client.post(
            "/submit",
            data=self._data(
                "The Goodbye Jonnys, Brandneu",
                **{
                    "band__the-goodbye-jonnys": "the-goodbye-johnnys",
                    "band__brandneu": "new:local",
                },
            ),
        )
        assert resp.status_code == 302
        rows = {a.slug: (a.origin, a.alias_of, a.source) for a in Act.query}
        assert rows == {
            "the-goodbye-jonnys": ("unknown", "the-goodbye-johnnys", "admin"),
            "brandneu": ("local", None, "admin"),
        }

    def test_submitter_choice_is_only_a_proposal(
        self, client, make_user, login, local_band
    ):
        login(make_user())
        local_band("vorax", "Vorax", origin="foreign")  # research decided
        client.post(
            "/submit",
            data=self._data("Brandneu", band__brandneu="new:local"),
        )
        rows = {a.slug: (a.origin, a.source) for a in Act.query}
        assert rows["brandneu"] == ("local", "submitter")
        assert rows["vorax"] == ("foreign", "research")

    def test_submitter_local_choice_gives_no_page_until_an_admin_confirms(
        self, client, make_user, admin, login
    ):
        """Any logged-in submitter could publish /bands/<slug>/ for a made-up
        act by picking "New band · local": the submitted (upcoming) event was
        the show that met the page threshold. Band pages are for reviewed
        local acts only."""
        login(make_user())
        client.post("/submit", data=self._data("Brandneu", band__brandneu="new:local"))
        bust_cache()
        assert client.get("/bands/brandneu/").status_code == 404
        assert "brandneu" not in client.get("/bands/").data.decode()

        login(admin)
        html = client.get("/admin/bands?origin=review").data.decode()
        assert "Brandneu" in html
        client.post(
            "/admin/bands",
            data={"slug": "brandneu", "name": "Brandneu", "origin": "local"},
        )
        bust_cache()
        assert client.get("/bands/brandneu/").status_code == 200

    def test_submitter_choice_never_overrides_a_tag(self, client, make_user, login):
        from diytracker.services.acts import set_origin

        set_origin("brandneu", "foreign", "tag", name="Brandneu")
        db.session.commit()
        login(make_user())
        client.post("/submit", data=self._data("Brandneu", band__brandneu="new:local"))
        act = Act.query.filter_by(slug="brandneu").one()
        assert (act.origin, act.source) == ("foreign", "tag")

    def test_choices_survive_the_duplicate_question(self, client, make_user, login):
        login(make_user())
        data = self._data("Brandneu", band__brandneu="new:foreign")
        client.post("/submit", data=data)
        resp = client.post("/submit", data=data)  # same show again: asks
        html = resp.data.decode()
        assert resp.status_code == 200
        assert '"band__brandneu": "new:foreign"' in html
