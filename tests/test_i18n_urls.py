"""Locale-prefixed URLs and hreflang alternates.

The default locale (de) keeps the bare URLs (canonical + x-default); fr/it/en
get a /<lang>/ prefix registered under the same endpoints. The test client
browses with Accept-Language: en (see conftest), so unprefixed pages render
English while prefixed ones must follow the URL.
"""


class TestLocalePrefixRouting:
    def test_bare_url_serves_default_without_redirect(self, client):
        resp = client.get("/")
        assert resp.status_code == 200

    def test_prefixed_url_renders_that_locale(self, client, make_event):
        make_event()
        html = client.get("/fr/").data.decode()
        assert '<html lang="fr"' in html

    def test_url_locale_beats_session(self, client):
        with client.session_transaction() as sess:
            sess["lang"] = "de"
        html = client.get("/fr/about").data.decode()
        assert '<html lang="fr"' in html
        assert "Calendrier" in html

    def test_default_locale_prefix_does_not_exist(self, client):
        # /de/... must 404: the bare URL is the canonical German page.
        # (single-segment /de follows the canton slash-redirect first)
        assert client.get("/de/about").status_code == 404
        assert client.get("/de/", follow_redirects=True).status_code == 404

    def test_meta_routes_are_never_prefixed(self, client):
        assert client.get("/fr/robots.txt", follow_redirects=True).status_code == 404
        assert client.get("/fr/sitemap.xml", follow_redirects=True).status_code == 404
        # The scrape honeypot exists only at its bare path.
        assert client.get("/fr/events/archive/").status_code == 404

    def test_links_stay_in_locale(self, client, make_event):
        ev = make_event()
        html = client.get("/fr/").data.decode()
        assert 'href="/fr/about"' in html
        assert f'href="/fr/events/{ev.id}/"' in html

    def test_legal_page_chrome_follows_url_lang(self, client):
        # Regression: /fr/impressum used to render German chrome when the
        # session locale disagreed with the URL.
        with client.session_transaction() as sess:
            sess["lang"] = "de"
        html = client.get("/fr/impressum").data.decode()
        assert '<html lang="fr"' in html


class TestCanonicalAndHreflang:
    def test_canonicals_are_self_referential_per_locale(self, client):
        assert (
            '<link rel="canonical" href="http://localhost/about">'
            in client.get("/about").data.decode()
        )
        assert (
            '<link rel="canonical" href="http://localhost/fr/about">'
            in client.get("/fr/about").data.decode()
        )

    def test_hreflang_alternates_on_localized_pages(self, client):
        expected = [
            ('hreflang="de" href="http://localhost/about"'),
            ('hreflang="fr" href="http://localhost/fr/about"'),
            ('hreflang="it" href="http://localhost/it/about"'),
            ('hreflang="en" href="http://localhost/en/about"'),
            ('hreflang="x-default" href="http://localhost/about"'),
        ]
        for page in ("/about", "/fr/about"):
            html = client.get(page).data.decode()
            for fragment in expected:
                assert fragment in html, (page, fragment)

    def test_no_hreflang_on_non_localized_pages(self, client, make_venue):
        venue = make_venue()
        html = client.get(f"/venues/{venue.id}/accessibility").data.decode()
        assert '<link rel="alternate" hreflang' not in html

    def test_calendar_locales_stay_apart(self, client):
        # / and /fr/ share an endpoint; each renders its own self-URL.
        de = client.get("/").data.decode()
        fr = client.get("/fr/").data.decode()
        assert '<link rel="canonical" href="http://localhost/">' in de
        assert '<link rel="canonical" href="http://localhost/fr/">' in fr

    def test_lang_switcher_targets_localized_path(self, client):
        html = client.get("/fr/about").data.decode()
        # Plain links to the same page in each locale: Italian is /it/about,
        # the default locale the bare URL.
        assert 'href="/it/about"\n         hreflang="it"' in html
        assert 'href="/about"\n         hreflang="de"' in html
        assert "/set-language/" not in html

    def test_lang_switcher_on_a_page_without_variants_goes_home(self, client):
        html = client.get("/no/such/page").data.decode()
        assert 'href="/fr/"\n         hreflang="fr"' in html

    def test_bare_url_is_german_whatever_the_visitor_prefers(self, client):
        with client.session_transaction() as sess:
            sess["lang"] = "fr"
        resp = client.get("/about", headers={"Accept-Language": "fr"})
        assert '<html lang="de">' in resp.get_data(as_text=True)

    def test_anonymous_visitor_gets_no_language_cookie(self, client):
        client.get("/fr/about")
        with client.session_transaction() as sess:
            assert "lang" not in sess

    def test_backstage_follows_the_last_public_page(self, client, admin, login):
        login(admin)
        client.get("/fr/about")
        html = client.get("/admin", headers={"Accept-Language": "en"}).get_data(
            as_text=True
        )
        assert '<html lang="fr">' in html
        client.get("/it/")
        assert '<html lang="it">' in client.get("/admin").get_data(as_text=True)

    def test_backstage_without_history_uses_the_browser(self, client, admin, login):
        login(admin)
        html = client.get("/admin", headers={"Accept-Language": "it"}).get_data(
            as_text=True
        )
        assert '<html lang="it">' in html


class TestSitemapAlternates:
    def test_sitemap_lists_all_locale_variants(self, client, make_event):
        ev = make_event()
        xml = client.get("/sitemap.xml").data.decode()
        assert 'xmlns:xhtml="http://www.w3.org/1999/xhtml"' in xml
        for loc in (
            "http://localhost/about",
            "http://localhost/fr/about",
            f"http://localhost/events/{ev.id}/",
            f"http://localhost/it/events/{ev.id}/",
        ):
            assert f"<loc>{loc}</loc>" in xml
        assert (
            '<xhtml:link rel="alternate" hreflang="x-default" '
            'href="http://localhost/about"/>' in xml
        )

    def test_sitemap_never_inherits_requester_locale(self, client):
        # The client browses in en; the de variants must still be unprefixed.
        xml = client.get("/sitemap.xml").data.decode()
        assert "<loc>http://localhost/about</loc>" in xml
        assert "<loc>http://localhost/de/about</loc>" not in xml


class TestCatalogIntegrity:
    """Guards on the compiled catalogs themselves, not on routing."""

    def test_english_has_no_catalog_and_shows_the_source_text(self, client):
        # English *is* the msgid: there is no translations/en, and gettext
        # falls back to the msgid. (The old en catalog copied every msgid, and
        # a bad fuzzy match once made the footer's "Privacy" link say "Price".)
        import os

        assert not os.path.exists("translations/en")
        html = client.get("/en/").get_data(as_text=True)
        assert "Privacy" in html

    def test_compiled_catalogs_render_translations(self, client):
        # The .mo files are built from the .po files (here by conftest, in
        # production by deploy.sh); a page in French must come out French.
        html = client.get("/fr/").get_data(as_text=True)
        assert "Confidentialité" in html  # the footer's "Privacy" link

    def test_every_locale_is_fully_translated(self):
        from babel.messages.pofile import read_po

        for lang in ("de", "fr", "it"):
            with open(f"translations/{lang}/LC_MESSAGES/messages.po", "rb") as f:
                catalog = read_po(f)
            untranslated = [m.id for m in catalog if m.id and not m.string]
            fuzzy = [m.id for m in catalog if m.id and m.fuzzy]
            assert untranslated == [], f"{lang} has untranslated strings"
            assert fuzzy == [], f"{lang} has fuzzy strings"

    def test_placeholders_survive_translation(self):
        # A dropped or renamed %(name)s raises at render time, so catch it here.
        import re

        from babel.messages.pofile import read_po

        placeholder = re.compile(r"%\([a-z_]+\)[sd]")
        for lang in ("de", "fr", "it"):
            with open(f"translations/{lang}/LC_MESSAGES/messages.po", "rb") as f:
                catalog = read_po(f)
            for m in catalog:
                if not m.id or not m.string:
                    continue
                assert sorted(placeholder.findall(m.id)) == sorted(
                    placeholder.findall(m.string)
                ), f"{lang}: placeholder mismatch in {m.id!r}"
