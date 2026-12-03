"""Seasonal theme: the date window and what the public pages render."""

from datetime import date

import pytest

from diytracker.services import seasonal
from diytracker.services.seasonal import seasonal_theme


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 11, 30), None),
        (date(2026, 12, 1), "christmas"),
        (date(2026, 12, 24), "christmas"),
        (date(2026, 12, 31), "christmas"),
        (date(2027, 1, 1), "christmas"),
        (date(2027, 1, 6), "christmas"),
        (date(2027, 1, 7), None),
        (date(2027, 7, 15), None),
    ],
)
def test_christmas_window(day, expected):
    assert seasonal_theme(day) == expected


@pytest.fixture
def force_theme(monkeypatch):
    def _force(theme):
        # app.py imports lazily from the module; public.py binds the name.
        monkeypatch.setattr(seasonal, "seasonal_theme", lambda: theme)
        monkeypatch.setattr(
            "diytracker.blueprints.public.seasonal_theme", lambda: theme
        )

    return _force


def test_public_page_decorated_in_season(client, force_theme):
    force_theme("christmas")
    html = client.get("/").data.decode()
    assert "theme-christmas" in html
    assert 'class="xmas-snow"' in html
    assert 'class="xmas-lights"' in html


def test_public_page_plain_out_of_season(client, force_theme):
    force_theme(None)
    html = client.get("/").data.decode()
    assert "theme-" not in html
    assert "xmas-" not in html


def test_cached_page_does_not_outlive_the_window(client, force_theme):
    # The calendar is cached for an hour; the theme is part of the key, so
    # the first uncached request after the window closes renders plain.
    force_theme("christmas")
    assert "xmas-snow" in client.get("/").data.decode()
    force_theme(None)
    assert "xmas-snow" not in client.get("/").data.decode()


def test_backstage_never_decorated(client, admin, login, force_theme):
    force_theme("christmas")
    login(admin)
    html = client.get("/admin").data.decode()
    assert "xmas-" not in html
