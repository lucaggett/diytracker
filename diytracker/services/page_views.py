"""Which request paths are public pages, for services/human_traffic.py.

Paths are resolved against the app's own URL map, so only real public pages
count (assets, feeds, backstage routes and scanner noise that happens to
return 200 all fall out), and every language variant of a page collapses onto
its default-locale URL.
"""

from urllib.parse import unquote

from werkzeug.exceptions import HTTPException

from diytracker.services.i18n import DEFAULT_LOCALE

# Pages a visitor reads. Everything else on the public blueprints is either
# machine-facing (.ics, sitemap, robots, llms.txt), the retired
# set-language route, or the private accessibility-token form whose URL is a credential and must not be listed anywhere.
_PAGE_ENDPOINTS = frozenset(
    {
        "public.calendar_view",
        "public.about",
        "public.help_page",
        "public.legal",
        "public.venue_accessibility",
        "public.event_page",
        "public.venue_map",
        "public.venue_page",
        "public.venues_index",
        "public.canton_page",
        "public.genre_page",
        "public.search",
        "public.archive_index",
        "public.archive_month",
        "public.kyuubi",
        "submissions.submit_event_link",
    }
)


def canonical_page_path(path, adapter):
    """The default-locale path of a public page, or None if *path* isn't one.

    *adapter* is a bound werkzeug MapAdapter (url_map.bind(...)).
    """
    path = unquote(path.split("?", 1)[0])
    try:
        endpoint, args = adapter.match(path, method="GET")
    except HTTPException:  # 404, 405, and slash-appending RequestRedirects
        return None
    if endpoint not in _PAGE_ENDPOINTS:
        return None
    prefix = args.get("lang_prefix")
    if prefix:
        return path[len(prefix) + 1 :] or "/"
    if endpoint == "public.legal":
        return f"/{DEFAULT_LOCALE}/{args['doc']}"
    return path
