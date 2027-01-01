"""Tests for services/page_views.py."""

import pytest

from diytracker.services import page_views


@pytest.fixture
def adapter(app):
    return app.url_map.bind("localhost")


class TestCanonicalPagePath:
    def test_merges_language_prefixes(self, adapter):
        for path in ("/events/12/", "/fr/events/12/", "/en/events/12/"):
            assert page_views.canonical_page_path(path, adapter) == "/events/12/"
        assert page_views.canonical_page_path("/it/", adapter) == "/"
        assert page_views.canonical_page_path("/", adapter) == "/"

    def test_legal_pages_merge_onto_german(self, adapter):
        for lang in ("de", "fr", "it", "en"):
            path = f"/{lang}/impressum"
            assert page_views.canonical_page_path(path, adapter) == "/de/impressum"

    def test_drops_query_string(self, adapter):
        assert page_views.canonical_page_path("/fr/search?q=punk", adapter) == "/search"

    def test_ignores_non_pages(self, adapter):
        for path in (
            "/static/css/output.css",
            "/calendar.ics",
            "/events/12.ics",
            "/sitemap.xml",
            "/robots.txt",
            "/set-language/fr",
            "/accessibility/secret-token",  # private credential URL
            "/queue",
            "/label/gone/",  # retired, redirects
            "/login",
            "/wp-login.php",
            "/events/12",  # slash redirect
        ):
            assert page_views.canonical_page_path(path, adapter) is None, path
