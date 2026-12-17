"""The /calendars/ page (services/calendars.py)."""

import re

import pytest

from diytracker.services.calendars import CALENDARS


def test_lists_every_calendar_with_a_followed_link(client):
    resp = client.get("/en/calendars/")
    html = resp.data.decode()
    assert resp.status_code == 200
    for calendar in CALENDARS:
        link = re.search(rf'<a href="{re.escape(calendar.url)}"[^>]*>', html)
        assert link, calendar.name
        assert "nofollow" not in link.group()


@pytest.mark.parametrize(
    ("path", "first", "second", "last"),
    [
        ("/calendars/", "Schweiz", "Dänemark", "Weltweit"),
        ("/fr/calendars/", "Suisse", "Allemagne", "Dans le monde entier"),
        ("/it/calendars/", "Svizzera", "Danimarca", "In tutto il mondo"),
    ],
)
def test_countries_in_the_page_language(client, path, first, second, last):
    headings = re.findall(r"<h2[^>]*>(.*?)</h2>", client.get(path).data.decode())
    assert headings[:2] == [first, second]
    assert headings[-1] == last


def test_urls_are_https_and_unique():
    urls = [calendar.url for calendar in CALENDARS]
    assert all(url.startswith("https://") for url in urls)
    assert len(set(urls)) == len(urls)


def test_linked_from_footer_sitemap_and_llms(client):
    assert 'href="/en/calendars/"' in client.get("/en/").data.decode()
    for path in ("/sitemap.xml", "/llms.txt"):
        assert "http://localhost/calendars/" in client.get(path).data.decode()
