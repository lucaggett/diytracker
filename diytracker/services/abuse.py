"""Cheap rejection of clients that have no business browsing the site.

No scoring, no state, no database: a look at the request headers (or the
client IP) and an immediate 429.

Refused are HTTP libraries, SEO crawlers that bring no visitors, and clients
posing as Chrome without the headers every Chrome sends.

The response is plain text on purpose — rendering an error template would cost
a template render and pull in the context processors (which query the DB for
footer cantons and genres), and it would need translating into four languages
for a reader that is not a person.
"""

import re

from flask import Response, current_app, request

# Matched case-insensitively as substrings of the User-Agent.
#
# "apache-httpd" (the Apache HttpClient family) turned up in July 2026 walking
# the site hard through the old /set-language/ redirects, which multiplied
# instead of converging. Those are gone (410); this list stops the client.
DEFAULT_BLOCKED_USER_AGENTS = (
    "apache-httpd",
    "apache-httpclient",
    # SEO crawlers; robots() in blueprints/public.py bans them by name too.
    "ahrefsbot",
    "serankingbacklinksbot",
    "barkrowler",
    "serpstatbot",
    "mj12bot",
)

_CHROME_RE = re.compile(r"Chrome/(\d+)")
# Declared bots and link previews often carry a Chrome version as well.
_DECLARED_BOT_RE = re.compile(r"bot|compatible|externalhit", re.IGNORECASE)
# Chrome sends client hints since version 89.
_MIN_CHROME_WITH_HINTS = 90

RETRY_AFTER_SECONDS = 3600


def _blocked_response():
    return Response(
        "Automated traffic from this client is not accepted.\n",
        status=429,
        mimetype="text/plain",
        headers={"Retry-After": str(RETRY_AFTER_SECONDS)},
    )


def _is_fake_chrome(headers):
    """Claims to be Chrome but sends neither header every Chrome sends."""
    ua = headers.get("User-Agent", "")
    chrome = _CHROME_RE.search(ua)
    return (
        chrome is not None
        and int(chrome[1]) >= _MIN_CHROME_WITH_HINTS
        and not _DECLARED_BOT_RE.search(ua)
        and not headers.get("Accept-Language")
        and not headers.get("sec-ch-ua")
    )


def init_abuse_guard(app):
    blocked_uas = tuple(
        ua.lower()
        for ua in (
            *DEFAULT_BLOCKED_USER_AGENTS,
            *app.config.get("BLOCKED_USER_AGENTS", ()),
        )
        if ua
    )
    blocked_ips = frozenset(ip for ip in app.config.get("BLOCKED_IPS", ()) if ip)

    @app.before_request
    def _reject_blocked_clients():
        # /api/ingest authenticates with a bearer token and is *meant* to be
        # called by scripts, which legitimately send HTTP-library user agents.
        if request.blueprint == "api":
            return None
        # A banned crawler has to be able to read that it is banned.
        if request.path == "/robots.txt":
            return None

        ip = request.remote_addr or ""
        if ip and ip in blocked_ips:
            current_app.logger.info("blocked client: ip=%s path=%s", ip, request.path)
            return _blocked_response()

        ua = (request.headers.get("User-Agent") or "").lower()
        if ua and any(blocked in ua for blocked in blocked_uas):
            current_app.logger.info(
                "blocked client: ua=%r ip=%s path=%s", ua[:200], ip, request.path
            )
            return _blocked_response()

        if _is_fake_chrome(request.headers):
            current_app.logger.info(
                "blocked client: fake chrome ip=%s path=%s", ip, request.path
            )
            return _blocked_response()

        return None
