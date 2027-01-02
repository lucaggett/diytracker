"""/admin/scrapers: every event source with its switch, and the builder for new
ones. The builder's own texts are English only.
"""

import json
import secrets
from pathlib import Path

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_babel import gettext as _
from sqlalchemy import func

from diytracker.forms import ScraperForm
from diytracker.models import ScrapedEvent, Scraper, SkippedUrl, Venue, db
from diytracker.paths import INSTANCE_DIR
from diytracker.services.audit import record
from diytracker.services.auth import admin_required, current_user
from diytracker.services.built_scrapers.extract import (
    CODED_BLOCK_FIELDS,
    DETAIL_FIELDS,
    FIELDS,
    ConfigError,
    as_text,
    check_block,
    check_config,
    extract,
    extract_detail,
    is_blocked,
)
from diytracker.services.built_scrapers.feeds import find_feeds
from diytracker.services.built_scrapers.fetch import (
    FetchError,
    fetch_text,
    open_session,
)
from diytracker.services.built_scrapers.page import clean, looks_empty, render
from diytracker.services.built_scrapers.run import is_current, read_rows
from diytracker.services.scraper import BLOCKED, run_built_now
from diytracker.services.seo import slugify
from diytracker.services.transaction import unit_of_work
from diytracker.services.venue import normalize_name
from diytracker.services.venue_sources import get_sources

bp = Blueprint("scrapers", __name__, url_prefix="/admin/scrapers")

SNAPSHOT_DIR = INSTANCE_DIR / "scraper_snapshots"
PREVIEW_ROWS = 30
KEPT_DETAILS = 5  # event pages in a snapshot

AGGREGATORS = {"metalgigs": "metalgigs.ch", "petzi": "petzi.ch"}


def _coded():
    """{key: name} of the sources that are written in code."""
    return AGGREGATORS | {
        s.key: f"{s.venue.name.strip()}, {s.venue.city}" for s in get_sources()
    }


def _built_or_404(scraper_id):
    scraper = db.get_or_404(Scraper, scraper_id)
    if scraper.kind == "code":
        abort(404)
    return scraper


def _free_key(venue):
    """A key for a new scraper of *venue*. Made from its name, so a scraper that
    is deleted and built again still knows the events it found before.
    """
    taken = {key for (key,) in Scraper.query.with_entities(Scraper.key)}
    base = Scraper.BUILT_PREFIX + (slugify(venue.name)[:13] or "venue")
    return next(
        key
        for key in (base, *(f"{base}-{n}" for n in range(2, 100)))
        if key not in taken
    )


# --- Snapshots: the fetched page the builder works on -------------------------


def _snapshot_path(scraper_id):
    return SNAPSHOT_DIR / f"{int(scraper_id)}.json"


def _take_snapshot(url):
    with open_session() as session:
        html, final_url = fetch_text(url, session)
        return {
            "html": html,
            "url": final_url,
            "feeds": find_feeds(html, final_url, session),
            "empty": looks_empty(clean(html)),
        }


def _write_snapshot(scraper_id, snapshot):
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    _snapshot_path(scraper_id).write_text(json.dumps(snapshot), encoding="utf-8")


def _snapshot(scraper):
    try:
        return json.loads(_snapshot_path(scraper.id).read_text(encoding="utf-8"))
    except FileNotFoundError:
        snapshot = _take_snapshot(scraper.url)
        _write_snapshot(scraper.id, snapshot)
        return snapshot


# --- Pages --------------------------------------------------------------------


@bp.get("/")
@admin_required
def index():
    rows = {row.key: row for row in Scraper.query}
    totals = {
        source: (total, published)
        for source, total, published in db.session.query(
            ScrapedEvent.source,
            func.count(),
            func.count().filter(ScrapedEvent.status == ScrapedEvent.STATUS_PUBLISHED),
        ).group_by(ScrapedEvent.source)
    }
    built = [
        {"name": f"{r.venue.name}, {r.venue.city}", "key": r.key, "row": r}
        for r in rows.values()
        if r.kind != "code"
    ]
    coded = [
        {"name": name, "key": key, "row": rows.get(key)}
        for key, name in _coded().items()
    ]
    for group in (built, coded):
        for entry in group:
            entry["total"], entry["published"] = totals.get(entry["key"], (0, 0))
        group.sort(key=lambda e: e["name"].casefold())
    return render_template("admin_scrapers.html", built=built, coded=coded)


@bp.route("/new", methods=["GET", "POST"])
@admin_required
def new():
    form = ScraperForm()
    form.venue_id.choices = [
        (v.id, f"{v.name}, {v.city}")
        for v in Venue.query.order_by(func.lower(Venue.name))
    ]
    if form.validate_on_submit():
        try:
            snapshot = _take_snapshot(form.url.data)
        except FetchError as exc:
            form.url.errors = [str(exc)]
        else:
            with unit_of_work():
                venue = db.session.get(Venue, form.venue_id.data)
                scraper = Scraper(key=_free_key(venue), url=form.url.data, venue=venue)
                db.session.add(scraper)
                db.session.flush()
                record("scraper.create", "scraper", scraper.id, actor=current_user())
            _write_snapshot(scraper.id, snapshot)
            return redirect(url_for(".build", scraper_id=scraper.id))
    return render_template("scraper_new.html", form=form)


@bp.get("/<int:scraper_id>/")
@admin_required
def build(scraper_id):
    scraper = _built_or_404(scraper_id)
    try:
        snapshot = _snapshot(scraper)
    except FetchError as exc:
        flash(str(exc))
        return redirect(url_for(".index"))
    return render_template(
        "scraper_builder.html",
        scraper=scraper,
        feeds=snapshot["feeds"],
        empty=snapshot["empty"],
        fields=FIELDS,
        detail_fields=DETAIL_FIELDS,
    )


@bp.get("/<int:scraper_id>/page")
@admin_required
def page(scraper_id):
    """The venue's page, or with ?event= the page of an event opened before, for
    the builder's frame. Foreign HTML: besides having its scripts removed it is
    sandboxed, so it has no access to this site.
    """
    scraper = _built_or_404(scraper_id)
    try:
        snapshot = _snapshot(scraper)
    except FetchError:
        abort(404)
    if link := request.args.get("event"):
        snapshot = snapshot.get("details", {}).get(link) or abort(404)
    nonce = secrets.token_urlsafe(16)
    picker = Path(current_app.static_folder, "js", "scraper_picker.js")
    response = make_response(
        render(
            snapshot["html"], snapshot["url"], picker.read_text(encoding="utf-8"), nonce
        )
    )
    response.headers["Content-Security-Policy"] = (
        f"sandbox allow-scripts; default-src 'none'; script-src 'nonce-{nonce}'; "
        "style-src * 'unsafe-inline'; img-src * data:; font-src * data:; "
        "frame-ancestors 'self'"
    )
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


# --- What the builder's script calls ------------------------------------------


def _choice(scraper, snapshot):
    """(kind, feed URL, config) from the request. Raises ConfigError."""
    data = request.get_json()
    kind = data.get("kind") if isinstance(data, dict) else None
    if kind == "html":
        return kind, None, check_config(data.get("config"))
    known = [(f["kind"], f["url"]) for f in snapshot["feeds"]]
    if scraper.kind and scraper.kind != "html":
        known.append((scraper.kind, scraper.feed_url or snapshot["url"]))
    if (kind, data.get("feed_url") if kind else None) not in known:
        raise ConfigError("Pick an event on the page first.")
    feed_url = data["feed_url"] if kind != "jsonld" else None
    return kind, feed_url, check_block(data.get("config"))


@bp.post("/<int:scraper_id>/preview")
@admin_required
def preview(scraper_id):
    scraper = _built_or_404(scraper_id)
    try:
        snapshot = _snapshot(scraper)
        kind, feed_url, config = _choice(scraper, snapshot)
        with open_session() as session:
            rows = read_rows(
                kind,
                scraper.url,
                feed_url,
                config,
                session,
                page=(snapshot["html"], snapshot["url"]),
            )
        if detail := config.get("detail"):
            opened = snapshot.get("details", {})
            rows.sort(key=lambda r: r["link"] not in opened)
            for row in rows:
                if found := opened.get(row["link"]):
                    extract_detail(row, detail, found["html"], found["url"])
    except (FetchError, ConfigError) as exc:
        return jsonify(error=str(exc)), 422
    usable = [r for r in rows if r["title"] and r["date"]]
    shown = [r for r in rows if not is_blocked(r, config)]
    good = [r for r in shown if r["title"] and r["date"]]
    return jsonify(
        skipped=len(rows) - len(usable),
        blocked=len(usable) - len(good),
        good=len(good),
        upcoming=sum(1 for r in good if is_current(r)),
        rows=[
            {name: as_text(name, value)[:200] for name, value in row.items()}
            for row in shown[:PREVIEW_ROWS]
        ],
    )


@bp.post("/<int:scraper_id>/detail")
@admin_required
def open_detail(scraper_id):
    """Fetch the page of the next event that isn't in the snapshot yet."""
    scraper = _built_or_404(scraper_id)
    try:
        snapshot = _snapshot(scraper)
        data = request.get_json()
        config = check_config(data.get("config") if isinstance(data, dict) else None)
        links = [
            r["link"]
            for r in extract(config, snapshot["html"], snapshot["url"])
            if r["title"]
            and r["date"]
            and r["link"]
            and is_current(r)
            and not is_blocked(r, config)
        ]
        if not links:
            error = "No coming event with a title, a date and a link found."
            return jsonify(error=error), 422
        details = snapshot.setdefault("details", {})
        link = next((li for li in links if li not in details), links[0])
        html, final_url = fetch_text(link)
    except (FetchError, ConfigError) as exc:
        return jsonify(error=str(exc)), 422
    details[link] = {"html": html, "url": final_url}
    for old in list(details)[:-KEPT_DETAILS]:
        del details[old]
    _write_snapshot(scraper.id, snapshot)
    return jsonify(link=link, empty=looks_empty(clean(html)))


@bp.post("/<int:scraper_id>/save")
@admin_required
def save(scraper_id):
    scraper = _built_or_404(scraper_id)
    try:
        kind, feed_url, config = _choice(scraper, _snapshot(scraper))
    except (FetchError, ConfigError) as exc:
        return jsonify(error=str(exc)), 422
    if kind == "html" and not {"title", "date"} <= config["fields"].keys():
        return jsonify(error="Title and date are required."), 422
    with unit_of_work():
        if scraper.kind is None:
            scraper.enabled = True
        scraper.kind, scraper.feed_url, scraper.config = kind, feed_url, config
        scraper.last_error = scraper.last_count = scraper.last_good_count = None
        record("scraper.save", "scraper", scraper.id, actor=current_user())
    if scraper.enabled:
        flash(_("Scraper saved. It runs with the next scrape."))
    else:
        flash(_("Scraper saved. It is switched off."))
    name = normalize_name(scraper.venue.name)
    if any(normalize_name(s.venue.name) == name for s in get_sources()):
        flash(
            _(
                "%(venue)s also has a coded scraper. Switch one of the two off, or its shows arrive twice.",
                venue=scraper.venue.name,
            )
        )
    return jsonify(next=url_for(".index"))


# --- Buttons ------------------------------------------------------------------


@bp.post("/<int:scraper_id>/refresh")
@admin_required
def refresh(scraper_id):
    scraper = _built_or_404(scraper_id)
    try:
        _write_snapshot(scraper.id, _take_snapshot(scraper.url))
    except FetchError as exc:
        flash(str(exc))
    return redirect(url_for(".build", scraper_id=scraper.id))


@bp.post("/<key>/switch")
@admin_required
def switch(key):
    """Turn a source on or off: ?on=1 or ?on=0, so a double click is harmless."""
    scraper = Scraper.query.filter_by(key=key).first()
    if scraper is None and key not in _coded():
        abort(404)
    enabled = request.args.get("on") == "1"
    if scraper and scraper.kind is None:
        flash(_("This scraper is not finished yet."))
        return redirect(url_for(".index"))
    with unit_of_work():
        if scraper is None:
            scraper = Scraper(key=key, kind="code")
            db.session.add(scraper)
        scraper.enabled = enabled
        db.session.flush()
        record(
            "scraper.on" if enabled else "scraper.off",
            "scraper",
            scraper.id,
            actor=current_user(),
            detail=key,
        )
    return redirect(url_for(".index"))


@bp.route("/<key>/blocklist", methods=["GET", "POST"])
@admin_required
def blocklist(key):
    """The blocklist of a coded scraper; built ones have theirs in the builder."""
    name = _coded().get(key) or abort(404)
    scraper = Scraper.query.filter_by(key=key).first()
    block = scraper.config.get("block", {}) if scraper else {}
    if request.method == "POST":
        block = {f: request.form.get(f, "").split(",") for f in CODED_BLOCK_FIELDS}
        try:
            config = check_block({"block": block}, CODED_BLOCK_FIELDS)
        except ConfigError as exc:
            flash(str(exc))
        else:
            with unit_of_work():
                if scraper is None:
                    scraper = Scraper(key=key, kind="code", enabled=True)
                    db.session.add(scraper)
                scraper.config = config
                # Judge these again by the new list.
                SkippedUrl.query.filter_by(source=key, reason=BLOCKED).delete()
                db.session.flush()
                record(
                    "scraper.blocklist",
                    "scraper",
                    scraper.id,
                    actor=current_user(),
                    detail=f"{key} {json.dumps(config, ensure_ascii=False)}",
                )
            flash(_("Blocklist saved. It applies from the next scrape."))
            return redirect(url_for(".index"))
    return render_template(
        "scraper_blocklist.html", name=name, block=block, fields=CODED_BLOCK_FIELDS
    )


@bp.post("/<int:scraper_id>/run")
@admin_required
def run(scraper_id):
    scraper = _built_or_404(scraper_id)
    if scraper.kind is None:
        flash(_("This scraper is not finished yet."))
        return redirect(url_for(".index"))
    started, counts = run_built_now(current_app, scraper)
    if not started:
        flash(_("A scrape is running right now. Try again when it is done."))
    elif counts is None:
        flash(scraper.last_error)
    else:
        flash(
            _(
                "%(found)d events found, %(new)d new in the queue.",
                found=scraper.last_count,
                new=counts["created"],
            )
        )
    return redirect(url_for(".index"))


@bp.post("/<int:scraper_id>/delete")
@admin_required
def delete(scraper_id):
    """Remove a built scraper. What it found stays in the queue and calendar."""
    scraper = _built_or_404(scraper_id)
    with unit_of_work():
        record(
            "scraper.delete",
            "scraper",
            scraper.id,
            actor=current_user(),
            detail=f"{scraper.key} {scraper.url} {json.dumps(scraper.config)}",
        )
        db.session.delete(scraper)
    _snapshot_path(scraper_id).unlink(missing_ok=True)
    flash(_("Scraper deleted. Events it found are kept."))
    return redirect(url_for(".index"))
