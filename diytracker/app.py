"""Application factory.

`create_app()` builds a fully wired Flask app and has no import-time side
effects: no dotenv loading, no DB access, no threads. Entrypoints own those
decisions — see the root-level app.py (gunicorn / dev server) and
tests/conftest.py (test app).
"""

from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, g, render_template, url_for
from flask_babel import Babel, format_date
from flask_compress import Compress
from flask_wtf import CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix

from diytracker.config import Config
from diytracker.models import db
from diytracker.paths import (
    INSTANCE_DIR,
    ROOT,
    STATIC_DIR,
    TEMPLATES_DIR,
    ensure_runtime_dirs,
)
from diytracker.services.abuse import init_abuse_guard
from diytracker.services.auth import current_user
from diytracker.services.cache import cache
from diytracker.services.i18n import (
    DEFAULT_LOCALE,
    SUPPORTED_LOCALES,
    canton_in,
    select_locale,
)
from diytracker.services.limits import limiter
from diytracker.services.scrape_detection import detector
from diytracker.services.security import init_security_headers
from diytracker.services.seo import (
    CantonSlugConverter,
    canonical_url,
    hreflang_entries,
    localized_paths,
    website_json_ld,
)
from diytracker.utils import is_safe_link, linkify, normalise_canton


def create_app(config: Config | None = None) -> Flask:
    if config is None:
        load_dotenv(ROOT / ".env")
        config = Config.from_env()

    ensure_runtime_dirs()

    # Explicit repo-anchored paths: the package module's location must not
    # decide where Flask looks for templates/static/instance (the SQLite DB
    # lives under instance_path, so a silent shift would boot against a fresh
    # empty DB).
    app = Flask(
        __name__,
        template_folder=str(TEMPLATES_DIR),
        static_folder=str(STATIC_DIR),
        instance_path=str(INSTANCE_DIR),
    )
    app.config.from_object(config)

    Compress(app)
    csrf = CSRFProtect(app)
    # nginx terminates TLS and proxies to gunicorn on localhost.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

    db.init_app(app)
    cache.init_app(app)
    limiter.init_app(app)
    # Before the detector: a rejected request short-circuits the remaining
    # before_request hooks, so blocked clients never enter its scoring state.
    init_abuse_guard(app)
    detector.init_app(app)
    Babel(app, locale_selector=select_locale)
    init_security_headers(app)

    # create_all() is idempotent and only creates missing tables. The project
    # has no Alembic and no migrations directory: anything create_all() cannot
    # do (a new column or index on an existing table) is a one-shot script
    # written for that release, run on the server, then deleted (see CLAUDE.md).
    with app.app_context():
        db.create_all()
        # Lazy import: genre_catalog needs the models, which need an initialized db.
        from diytracker.services.genre_catalog import parent_genres, seed_taxonomy

        seed_taxonomy()

    app.jinja_env.globals["format_date"] = format_date
    app.jinja_env.globals["SUPPORTED_LOCALES"] = SUPPORTED_LOCALES
    app.jinja_env.globals["parent_genres"] = parent_genres
    app.jinja_env.globals["normalise_canton"] = normalise_canton
    app.jinja_env.globals["canton_in"] = canton_in
    app.jinja_env.globals["is_safe_link"] = is_safe_link
    app.jinja_env.filters["linkify"] = linkify
    app.jinja_env.globals["canonical_url"] = canonical_url
    app.jinja_env.globals["hreflang_entries"] = hreflang_entries
    app.jinja_env.globals["localized_paths"] = localized_paths
    app.jinja_env.globals["website_json_ld"] = website_json_ld

    @app.context_processor
    def _inject_footer_cantons():
        # Lazy import: cantons.py needs the models, which need an initialized db.
        from diytracker.services.cantons import top_cantons

        return {"footer_cantons": top_cantons}

    @app.context_processor
    def _inject_footer_genres():
        from diytracker.services.genres import top_genres

        return {"footer_genres": top_genres}

    def static_url(filename):
        """url_for('static', ...) plus ?v=<that file's mtime>, so a changed
        file reaches browsers despite the year-long cache headers. Per file:
        a shared version taken from output.css left changed JS files cached.
        """
        try:
            version = int((Path(app.static_folder) / filename).stat().st_mtime)
        except OSError:
            version = 0
        return url_for("static", filename=filename, v=version)

    app.jinja_env.globals["static_url"] = static_url

    @app.before_request
    def _bind_locale_to_g():
        try:
            g.locale = select_locale()
        except RuntimeError:
            g.locale = DEFAULT_LOCALE

    @app.context_processor
    def _inject_locale():
        return {"current_locale": getattr(g, "locale", DEFAULT_LOCALE)}

    @app.context_processor
    def _inject_seasonal_theme():
        from diytracker.services.seasonal import seasonal_theme

        return {"seasonal_theme": seasonal_theme()}

    @app.context_processor
    def _inject_current_user():
        # Templates only see the session; the header needs the promoter/admin
        # flags to decide which nav links to render. Passed as the callable so
        # it stays lazy — most pages never touch it.
        return {"current_user": current_user}

    @app.errorhandler(404)
    def _handle_404(_err):
        return render_template("errors/404.html"), 404

    # 403, 429 and 500 use errors/_minimal.html, which touches no database:
    # the 500 page in particular must render when the database is the problem.
    @app.errorhandler(403)
    def _handle_403(_err):
        return render_template("errors/403.html"), 403

    @app.errorhandler(429)
    def _handle_429(err):
        response = app.make_response((render_template("errors/429.html"), 429))
        # Keep Flask-Limiter's Retry-After and X-RateLimit-* headers.
        if getattr(err, "response", None) is not None:
            for key, value in err.response.headers.items():
                if key.lower() != "content-type":
                    response.headers.setdefault(key, value)
        return response

    @app.errorhandler(500)
    def _handle_500(_err):
        try:
            return render_template("errors/500.html"), 500
        except Exception:
            app.logger.exception("The 500 page itself failed to render")
            return "500 Internal Server Error", 500, {"Content-Type": "text/plain"}

    # Must be registered before the blueprints that use it in routes.
    app.url_map.converters["canton_slug"] = CantonSlugConverter

    from diytracker.blueprints.admin import bp as admin_bp
    from diytracker.blueprints.api import bp as api_bp
    from diytracker.blueprints.auth import bp as auth_bp
    from diytracker.blueprints.promoter import bp as promoter_bp
    from diytracker.blueprints.public import bp as public_bp
    from diytracker.blueprints.submissions import bp as submissions_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(public_bp)
    app.register_blueprint(submissions_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(promoter_bp)

    # Background jobs: one-shot `flask` commands run by systemd timers.
    from diytracker.cli import register_commands

    register_commands(app)

    # /api/ingest authenticates with a bearer token, not a session cookie, so
    # browser CSRF doesn't apply (and external pushers can't obtain a CSRF token).
    csrf.exempt(app.view_functions["api.ingest"])

    return app
