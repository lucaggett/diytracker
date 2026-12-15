"""Event/venue data clean-up: price display, save-time normalisation and the
one-off `flask cleanup data` command.
"""

from datetime import datetime

import pytest

from diytracker.models import Event, Venue, db
from diytracker.services.events import strip_title_suffix
from diytracker.services.venue import get_or_create_venue
from diytracker.utils import (
    format_price,
    official_city_name,
    squash_ws,
    strip_tracking_params,
)


class TestFormatPrice:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            # Plain amounts, as seen on the live site, in the Swiss style.
            ("20", "CHF 20.–"),
            ("20.-", "CHF 20.–"),
            ("20.00", "CHF 20.–"),
            ("10.--", "CHF 10.–"),
            ("46,60.-", "CHF 46.60"),
            ("11.50", "CHF 11.50"),
            ("CHF 25", "CHF 25.–"),
            ("25 CHF", "CHF 25.–"),
            # A note after the amount is kept.
            ("20.- (CA$H)", "CHF 20.– (CA$H)"),
            ("~ 15.- CA$H ONLY", "~ CHF 15.– CA$H ONLY"),
            # Placeholders and broken scrapes: nothing shown.
            ("?", None),
            ("???", None),
            ("？？？", None),
            ("-", None),
            ("", None),
            (None, None),
            ("unknown", None),
            ("Unbekannt ", None),
            ("T.B.A.", None),
            ("No info", None),
            ("0.35", None),
            # The organiser's own wording passes through unchanged.
            ("0", "0"),
            ("Kollekte <3", "Kollekte <3"),
            ("Prix Libre (8)", "Prix Libre (8)"),
            ("VVK 15.- AK 20.-", "VVK 15.- AK 20.-"),
            ("Entry 25.-", "Entry 25.-"),
        ],
    )
    def test_format_price(self, raw, expected):
        assert format_price(raw) == expected

    def test_card_shows_formatted_price_and_hides_question_mark(
        self, client, make_event
    ):
        make_event(name="Priced", ticket_price="46,60.-", days_from_now=3)
        make_event(name="Unpriced", ticket_price="?", days_from_now=4)
        html = client.get("/").data.decode()
        assert "CHF 46.60" in html
        assert "46,60.-" not in html
        assert "· ?" not in html


class TestHelpers:
    def test_squash_ws(self):
        assert squash_ws("  Quai du Bas 30,  Bienne ") == "Quai du Bas 30, Bienne"
        assert squash_ws(None) is None

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Bienne", "Biel/Bienne"),
            ("Biel", "Biel/Bienne"),
            ("Biel / Bienne", "Biel/Bienne"),
            ("Bienne-Biel", "Biel/Bienne"),
            ("FRIBOURG ", "Fribourg/Freiburg"),
            ("Morat", "Murten/Morat"),
            ("Zürich", "Zürich"),
            ("La Chaux-de-Fonds", "La Chaux-de-Fonds"),
        ],
    )
    def test_official_city_name(self, raw, expected):
        assert official_city_name(raw) == expected

    def test_strip_tracking_params(self):
        url = "https://eventfrog.ch/x.html?fbclid=IwAR&utm_source=ig&lang=de&gclid=1"
        assert strip_tracking_params(url) == "https://eventfrog.ch/x.html?lang=de"
        assert strip_tracking_params("https://a.ch/x?utm_medium=paid") == (
            "https://a.ch/x"
        )
        # Kept parameters are not re-encoded.
        odd = "https://a.ch/l?r=48https://b.ch/?r=48&fbclid=X"
        assert strip_tracking_params(odd) == "https://a.ch/l?r=48https://b.ch/?r=48"
        untouched = "https://a.ch/x?id=1&page=2"
        assert strip_tracking_params(untouched) == untouched
        assert strip_tracking_params("mailto:x@y.ch?utm_source=z") == (
            "mailto:x@y.ch?utm_source=z"
        )

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            (
                "Mental Cruelty, Ingested – Kiff, Aarau – 18.12.2026",
                "Mental Cruelty, Ingested",
            ),
            ("The Hobknobs @kiff", "The Hobknobs"),
            ("Punk Night | Kiff Aarau", "Punk Night"),
            ("Show – 18.12.", "Show"),
            # Another venue or date is information: kept.
            ("Show – Kiff, Aarau – 19.12.2026", "Show – Kiff, Aarau – 19.12.2026"),
            ("Show - Dachstock", "Show - Dachstock"),
            # Hyphens inside names are not separators; never strip to nothing.
            ("Rez-Usine Night", "Rez-Usine Night"),
            ("Kiff", "Kiff"),
        ],
    )
    def test_strip_title_suffix(self, name, expected):
        date = datetime(2026, 12, 18, 19, 0)
        assert strip_title_suffix(name, "Kiff", "Aarau", date) == expected


class TestSavePaths:
    def test_new_venue_is_normalised(self, app):
        venue, created = get_or_create_venue(
            name="Alte Post ", address="Quai  1 ", city="Bienne", canton="", plz="2502"
        )
        assert created
        assert (venue.name, venue.address, venue.city, venue.canton) == (
            "Alte Post",
            "Quai 1",
            "Biel/Bienne",
            "BE",
        )

    def test_unconverted_venue_is_reused(self, app, make_venue):
        # Before `flask cleanup data` runs, rows still hold the source's
        # spelling; a new event there must not fork the venue.
        old = make_venue(name="Le Singe", city="Bienne", plz="2502", canton="BE")
        venue, created = get_or_create_venue(
            name="Le Singe", address="", city="Bienne", canton="BE", plz="2502"
        )
        assert not created
        assert venue.id == old.id


class TestCleanupCommand:
    def _seed(self, make_venue, make_event):
        venue = make_venue(name="Kiff ", city="Aarau", plz="5000", canton="AG")
        ev = make_event(
            name="Mental Cruelty – Kiff, Aarau – 18.12.2026",
            venue=venue,
            ticket_link="https://t.ch/e?fbclid=abc&id=7",
        )
        ev.date = datetime(2026, 12, 18, 19, 0)
        db.session.commit()
        return venue.id, ev.id

    def test_dry_run_writes_nothing(self, app, make_venue, make_event):
        venue_id, event_id = self._seed(make_venue, make_event)
        result = app.test_cli_runner().invoke(args=["cleanup", "data", "--dry-run"])
        assert result.exit_code == 0, result.output
        assert "Dry run, nothing written" in result.output
        assert "'Kiff ' -> 'Kiff'" in result.output
        db.session.expire_all()
        assert db.session.get(Venue, venue_id).name == "Kiff "
        assert db.session.get(Event, event_id).ticket_link.endswith("fbclid=abc&id=7")

    def test_run_cleans_rows(self, app, make_venue, make_event):
        venue_id, event_id = self._seed(make_venue, make_event)
        result = app.test_cli_runner().invoke(args=["cleanup", "data"])
        assert result.exit_code == 0, result.output
        db.session.expire_all()
        assert db.session.get(Venue, venue_id).name == "Kiff"
        ev = db.session.get(Event, event_id)
        assert ev.name == "Mental Cruelty"
        assert ev.ticket_link == "https://t.ch/e?id=7"

    def test_collision_is_reported_not_merged(self, app, make_venue):
        keep = make_venue(name="Le Singe", city="Biel/Bienne", plz="2502", canton="BE")
        dupe = make_venue(name="Le Singe", city="Bienne", plz="2502", canton="BE")
        result = app.test_cli_runner().invoke(args=["cleanup", "data"])
        assert result.exit_code == 0, result.output
        assert f"SKIPPED venue {dupe.id}" in result.output
        assert f"which venue {keep.id} already is" in result.output
        db.session.expire_all()
        assert db.session.get(Venue, dupe.id).city == "Bienne"
