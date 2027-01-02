"""Security response headers.

Set on the app rather than in nginx so they ship with a normal git deploy
and cover every app response identically. nginx still serves /static/
directly, so those responses don't get them — that's fine, they are our own
CSS/JS/images with no script execution context of their own.

The CSP is nonce-based on purpose. `script-src 'unsafe-inline'` would allow
`javascript:` hrefs, which is exactly the class of bug the policy is here to
contain; a nonce blocks them. Every inline <script> in templates/ therefore
carries nonce="{{ csp_nonce() }}". Inline *styles* keep 'unsafe-inline':
templates use style="" attributes in a dozen places and injected CSS is not
a comparable risk.

The policy is enforced. Keeping it that way means:

- No inline event handlers (onclick=, onsubmit=, ...) in templates: shared
  behaviour is declared with data-* attributes and bound in static/js/site.js
  (data-confirm, data-copy, ...); page-specific behaviour is bound in the
  page's own nonce'd <script>. tests/test_csp.py renders the pages and fails
  on any handler or un-nonce'd inline script.
- No whole-page caching of HTML: a cached body would carry an old nonce while
  the header carries a fresh one. Pages are rendered per request (cheap: tens
  of milliseconds); only data and non-HTML responses (sitemap, .ics, JSON)
  are cached.

Browsers report violations to /csp-report, which logs them, so anything
missed shows up in the app log (`journalctl -u diytracker | grep csp-report`).
"""

import secrets

from flask import current_app, g, request

from diytracker.services.bands import EMBED_HOSTS
from diytracker.services.limits import limiter

# Third-party origins the pages legitimately load from. Scripts and styles
# are all served from static/ (vendor/ for third-party code), never a CDN.
_TILES = "https://tile.openstreetmap.org"  # leaflet map tiles
# Band page players (services/bands.EMBED_HOSTS), framed only after a click.
_PLAYERS = " ".join(EMBED_HOSTS)

# Responses that are not our own templates and must not get the CSP: the
# goaccess analytics report is third-party HTML with its own inline scripts
# and styles, and it would simply render blank under the policy.
_CSP_EXEMPT_ENDPOINTS = {"admin.analytics_view"}

# False sends the policy as Report-Only (violations reported, nothing blocked):
# the switch to use if a deploy turns out to break a page.
CSP_ENFORCE = True

_REPORT_FIELDS = (
    "document-uri",
    "effective-directive",
    "violated-directive",
    "blocked-uri",
    "source-file",
    "line-number",
    "script-sample",
)


def _csp(nonce):
    return "; ".join(
        [
            "default-src 'self'",
            f"script-src 'self' 'nonce-{nonce}'",
            "style-src 'self' 'unsafe-inline'",
            f"img-src 'self' data: {_TILES}",
            "font-src 'self' data:",
            "connect-src 'self'",
            f"frame-src 'self' {_PLAYERS}",
            "object-src 'none'",
            "base-uri 'self'",
            "form-action 'self'",
            "frame-ancestors 'none'",
            "report-uri /csp-report",
        ]
    )


@limiter.limit("60 per hour")
def csp_report():
    """Log a browser's CSP violation report. Browsers POST these on their own
    (application/csp-report); the body is untrusted, so only known fields are
    logged, each truncated.
    """
    body = request.get_json(force=True, silent=True)
    report = body.get("csp-report") if isinstance(body, dict) else None
    if isinstance(report, dict):
        current_app.logger.warning(
            "csp-report %s",
            " ".join(
                f"{key}={str(report[key])[:200]!r}"
                for key in _REPORT_FIELDS
                if key in report
            ),
        )
    return "", 204


def init_security_headers(app):
    # CSRF-exempt in app.py: browsers send these reports without a token.
    app.add_url_rule("/csp-report", "csp_report", csp_report, methods=["POST"])

    @app.before_request
    def _make_nonce():
        g.csp_nonce = secrets.token_urlsafe(16)

    @app.context_processor
    def _expose_nonce():
        return {"csp_nonce": lambda: getattr(g, "csp_nonce", "")}

    @app.after_request
    def _set_security_headers(response):
        from flask import request

        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(), camera=(), microphone=(), payment=()"
        )
        # Only meaningful over TLS, and asserting it on a plain-http dev
        # server would pin localhost to https in the browser for a year.
        if request.is_secure:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        if request.endpoint not in _CSP_EXEMPT_ENDPOINTS:
            header = (
                "Content-Security-Policy"
                if CSP_ENFORCE
                else "Content-Security-Policy-Report-Only"
            )
            response.headers.setdefault(header, _csp(getattr(g, "csp_nonce", "")))
        return response
