import io
from datetime import datetime, timedelta

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from sqlalchemy import func
from sqlalchemy.orm import joinedload

from diytracker.forms import (
    DeleteEventForm,
    DeleteVenueForm,
    EventEditForm,
    PageTextForm,
    VenueForm,
    get_canton_choices,
)
from diytracker.models import Event, PageText, ScrapeSuspect, Venue, db
from diytracker.services import db_stats
from diytracker.services.analytics import (
    REPORT_PATH,
    STATS_INTERVAL_MINUTES,
    TIMEFRAMES,
    generate_report,
    kick_stats_generation,
    read_stats,
    stats_age_seconds,
)
from diytracker.services.audit import record
from diytracker.services.auth import admin_required, current_user
from diytracker.services.cache import bust_cache
from diytracker.services.calendar_image import generate_weekly_calendar_image
from diytracker.services.event_views import event_popularity
from diytracker.services.events import (
    clean_genre_string,
    compute_event_hash,
    detach_scrape_approvals,
    resolve_venue_from_form,
    upcoming_filter,
)
from diytracker.services.genre_catalog import OTHER, parent_genre_names
from diytracker.services.i18n import gettext as _
from diytracker.services.labels import all_label_choices
from diytracker.services.notifications import notify_label_event_edited
from diytracker.services.page_views import read_page_views
from diytracker.services.scraper import (
    SCRAPE_INTERVAL_HOURS,
    get_last_scrape_time,
    get_progress,
    is_running,
)
from diytracker.services.uploads import UPLOAD_FOLDER, save_flyer_file

bp = Blueprint("admin", __name__)


def _excel_safe(value):
    """Neutralise spreadsheet formula injection: user/scraper strings starting
    with a formula trigger character would otherwise execute when opened.
    """
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def _fmt_duration(td):
    total = int(abs(td.total_seconds()))
    if total < 60:
        return f"{total}s"
    if total < 3600:
        return f"{total // 60}m"
    hours = total // 3600
    minutes = (total % 3600) // 60
    return f"{hours}h {minutes}m" if minutes else f"{hours}h"


@bp.route("/admin", methods=["GET"])
@admin_required
def admin():
    now = datetime.now()
    # From the start of today, so tonight's shows stay editable after doors;
    # upcoming_filter() also keeps a festival that is still running.
    today_start = datetime.combine(now.date(), datetime.min.time())
    current = upcoming_filter(today_start)
    events = (
        Event.query.options(joinedload(Event.venue))
        .filter(current)
        .order_by(Event.date.asc())
        .all()
    )
    orphaned_venue_events = (
        Event.query.outerjoin(Venue, Event.venue_id == Venue.id)
        .filter(Venue.id.is_(None), current)
        .order_by(Event.date.desc())
        .all()
    )
    delete_form = DeleteEventForm()
    last_scrape = get_last_scrape_time()
    next_scrape = (
        (last_scrape + timedelta(hours=SCRAPE_INTERVAL_HOURS)) if last_scrape else None
    )
    time_since_last = (
        _fmt_duration(now - last_scrape) + " ago" if last_scrape else "never"
    )
    time_until_next = (
        _fmt_duration(next_scrape - now)
        if next_scrape and next_scrape > now
        else "soon"
    )
    today = now.date()
    current_monday = (today - timedelta(days=today.weekday())).isoformat()
    return render_template(
        "admin.html",
        events=events,
        orphaned_venue_events=orphaned_venue_events,
        delete_form=delete_form,
        last_scrape=last_scrape,
        next_scrape=next_scrape,
        time_since_last=time_since_last,
        time_until_next=time_until_next,
        scrape_running=is_running(),
        current_monday=current_monday,
        parent_genres_order=[*parent_genre_names(), OTHER],
        analytics_stats=read_stats(),
    )


@bp.route("/edit_event/<int:event_id>")
def edit_event_legacy(event_id):
    # Pre-0.31 URL; kept for old bookmarks.
    return redirect(url_for("admin.edit_event", event_id=event_id), code=301)


@bp.route("/admin/edit_event/<int:event_id>", methods=["GET", "POST"])
@admin_required
def edit_event(event_id):
    event = Event.query.get_or_404(event_id)
    form = EventEditForm(obj=event)
    form.label_id.choices = all_label_choices()
    if request.method == "GET":
        form.label_id.data = str(event.label_id) if event.label_id else ""
        form.venue_id.data = str(event.venue_id)
        if event.venue is None:
            # Dangling venue_id (venue was deleted out from under this event).
            flash(
                _(
                    "This event's venue no longer exists. Please select or "
                    "create a venue below."
                )
            )
            form.venue_name.data = ""
            form.venue_address.data = ""
            form.venue_city.data = ""
            form.venue_canton.data = ""
            form.venue_plz.data = ""
            form.venue_coords.data = ""
        else:
            form.venue_name.data = event.venue.name
            form.venue_address.data = event.venue.address
            form.venue_city.data = event.venue.city
            form.venue_canton.data = event.venue.canton
            form.venue_plz.data = event.venue.plz
            form.venue_coords.data = event.venue.coords or ""
        form.genre.data = [
            g.strip() for g in (event.genre or "").split(",") if g.strip()
        ]
        form.end_date.data = event.end_date
        form.is_festival.data = event.is_festival
    if request.method == "POST" and form.validate_on_submit():
        # Resolve the venue BEFORE touching the event: this runs queries, so
        # it autoflushes, and bailing out afterwards would push half-applied
        # edits into the transaction on the way to the redirect.
        venue, _created, error = resolve_venue_from_form(form)
        if error:
            flash(_("Selected venue does not exist."))
            return redirect(url_for("admin.edit_event", event_id=event_id))

        genre = clean_genre_string(form.genre.data or [])
        # event_hash is the dedup key the queue approval checks against, so it
        # has to follow the edit. Leaving it at its pre-edit value made it
        # describe an event that no longer exists, and a re-scrape of the
        # edited show would then be approved as a fresh one.
        new_hash = compute_event_hash(
            form.name.data,
            form.date.data,
            form.doors.data,
            genre,
            form.acts.data,
            form.ticket_link.data,
            form.ticket_price.data,
            venue.id,
        )
        clash = Event.query.filter(
            Event.event_hash == new_hash, Event.id != event.id
        ).first()
        if clash is not None:
            # The UNIQUE index would raise IntegrityError on the commit. Say
            # what happened instead of 500ing, and change nothing.
            flash(
                _(
                    "These values match event #%(id)s, which is already on the "
                    "calendar. Change something or delete the other event first.",
                    id=clash.id,
                )
            )
            return redirect(url_for("admin.edit_event", event_id=event_id))

        old_label_id = event.label_id
        event.name = form.name.data
        event.date = form.date.data
        event.end_date = form.end_date.data
        event.is_festival = form.is_festival.data
        event.doors = form.doors.data
        event.acts = form.acts.data
        event.ticket_price = form.ticket_price.data
        event.ticket_link = form.ticket_link.data
        event.status = form.status.data
        event.genre = genre
        event.label_id = int(form.label_id.data) if form.label_id.data else None
        event.venue_id = venue.id
        event.event_hash = new_hash

        saved = save_flyer_file(
            form.flyer.data, current_app.config.get("UPLOAD_FOLDER", UPLOAD_FOLDER)
        )
        if saved:
            event.flyer = saved

        label_note = (
            f" label {old_label_id}->{event.label_id}"
            if event.label_id != old_label_id
            else ""
        )
        actor = current_user()
        record(
            "event.edit",
            "event",
            event.id,
            actor=actor,
            detail=f"name={event.name!r} date={event.date}{label_note}",
        )
        db.session.commit()
        bust_cache()
        # After the commit, and never fatal: an SMTP failure must not
        # break the edit that already happened.
        if event.label is not None and event.label.promoter_id != actor.id:
            notify_label_event_edited(event.label.promoter, event, event.label)
        flash(_("Event updated successfully!"))
        return redirect(url_for("admin.admin"))

    return render_template("edit_event.html", form=form, event=event)


@bp.route("/admin/delete_event/<int:event_id>", methods=["POST"])
@admin_required
def delete_event(event_id):
    form = DeleteEventForm()
    if not form.validate_on_submit():
        abort(400)
    event = Event.query.get_or_404(event_id)
    detach_scrape_approvals(event.id)
    record(
        "event.delete",
        "event",
        event.id,
        actor=current_user(),
        detail=(
            f"name={event.name!r} date={event.date} "
            f"venue={event.venue.name if event.venue else None!r}"
        ),
    )
    db.session.delete(event)
    db.session.commit()
    bust_cache()
    flash(_("Event deleted successfully!"))
    return redirect(url_for("admin.admin"))


@bp.route("/admin/venues", methods=["GET"])
@admin_required
def venues():
    rows = (
        db.session.query(Venue, func.count(Event.id).label("event_count"))
        .outerjoin(Event, Event.venue_id == Venue.id)
        .group_by(Venue.id)
        .order_by(func.lower(Venue.name).asc())
        .all()
    )
    return render_template("venues.html", venues=rows, delete_form=DeleteVenueForm())


@bp.route("/admin/venues/<int:venue_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_venue(venue_id):
    venue = Venue.query.get_or_404(venue_id)
    form = VenueForm(obj=venue)
    form.canton.choices = [("", _("— none —")), *get_canton_choices()]
    if request.method == "POST" and form.validate_on_submit():
        venue.name = form.name.data.strip()
        venue.address = (form.address.data or "").strip() or None
        venue.city = form.city.data.strip()
        venue.canton = form.canton.data or None
        venue.plz = form.plz.data.strip()
        venue.coords = (form.coords.data or "").strip() or None
        db.session.commit()
        # Venue name/city/canton appear on cached public pages and decide the
        # venue's canton bucket, so this write invalidates them like any other.
        bust_cache()
        flash(_("Venue updated successfully!"))
        return redirect(url_for("admin.venues"))
    return render_template("edit_venue.html", form=form, venue=venue)


@bp.route("/admin/venues/<int:venue_id>/delete", methods=["POST"])
@admin_required
def delete_venue(venue_id):
    form = DeleteVenueForm()
    if not form.validate_on_submit():
        abort(400)
    venue = Venue.query.get_or_404(venue_id)
    event_count = Event.query.filter_by(venue_id=venue.id).count()
    if event_count > 0:
        sample = (
            Event.query.filter_by(venue_id=venue.id)
            .order_by(Event.date.asc())
            .limit(3)
            .all()
        )
        names = ", ".join(e.name for e in sample)
        more = _(" and %(k)d more", k=event_count - 3) if event_count > 3 else ""
        flash(
            _(
                'Cannot delete venue "%(venue)s": it still has %(n)d event(s) '
                "(%(names)s%(more)s). Reassign or delete those events first.",
                venue=venue.name,
                n=event_count,
                names=names,
                more=more,
            )
        )
        return redirect(url_for("admin.venues"))
    # The accessibility row goes with the venue — its NOT NULL FK would
    # otherwise reject the delete.
    if venue.accessibility:
        db.session.delete(venue.accessibility)
    db.session.delete(venue)
    db.session.commit()
    bust_cache()
    flash(_("Venue deleted."))
    return redirect(url_for("admin.venues"))


# POST only: this rotates the token and so invalidates the venue's current
# link. As a GET, any cross-site <img> loaded in an admin's browser could do
# that silently. CSRF is checked by the global CSRFProtect.
@bp.route("/admin/venues/<int:venue_id>/accessibility-link", methods=["POST"])
@admin_required
def generate_accessibility_link(venue_id):
    venue = Venue.query.get_or_404(venue_id)
    venue.generate_accessibility_token()
    db.session.commit()
    # Only the sitemap's lastmod actually moves here (the token never reaches
    # a public page), but every venue write busting the cache is a rule worth
    # keeping exception-free — and this one runs a few times a year.
    bust_cache()
    link = url_for(
        "public.accessibility_form", token=venue.accessibility_token, _external=True
    )
    flash(link, "accessibility_link")
    return redirect(url_for("admin.venues"))


@bp.route("/admin/scrape-status")
@admin_required
def scrape_status():
    if not is_running():
        return jsonify({"running": False})
    progress = get_progress()
    total = progress.get("total", 0)
    processed = progress.get("processed", 0)
    started_at = progress.get("started_at")
    eta_seconds = None
    if started_at and processed > 0 and total > 0:
        elapsed = (datetime.now() - datetime.fromisoformat(started_at)).total_seconds()
        rate = elapsed / processed
        remaining = total - processed
        eta_seconds = int(rate * remaining)
    return jsonify(
        {
            "running": True,
            "phase": progress.get("phase", ""),
            "total": total,
            "processed": processed,
            "eta_seconds": eta_seconds,
        }
    )


@bp.route("/admin/export-excel")
@admin_required
def export_excel():
    import openpyxl
    from openpyxl.styles import Font

    events = (
        Event.query.options(joinedload(Event.venue)).order_by(Event.date.asc()).all()
    )
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Events"

    headers = [
        "Date",
        "Name",
        "Acts",
        "Genre",
        "Venue",
        "City",
        "Canton",
        "Doors",
        "Ticket Price",
        "Ticket Link",
        "Source URL",
    ]
    bold = Font(bold=True)

    current_date = None
    row_num = 1

    for event in events:
        event_date = event.date.date() if event.date else None
        if event_date != current_date:
            if current_date is not None:
                row_num += 1
            cell = ws.cell(
                row=row_num,
                column=1,
                value=event_date.strftime("%A, %d %B %Y") if event_date else "Unknown",
            )
            cell.font = bold
            row_num += 1
            for col, h in enumerate(headers, 1):
                cell = ws.cell(row=row_num, column=col, value=h)
                cell.font = bold
            row_num += 1
            current_date = event_date

        venue = event.venue
        ws.cell(
            row=row_num,
            column=1,
            value=event_date.strftime("%Y-%m-%d") if event_date else "",
        )
        ws.cell(row=row_num, column=2, value=_excel_safe(event.name))
        ws.cell(row=row_num, column=3, value=_excel_safe(event.acts))
        ws.cell(row=row_num, column=4, value=_excel_safe(event.genre))
        ws.cell(row=row_num, column=5, value=_excel_safe(venue.name) if venue else "")
        ws.cell(row=row_num, column=6, value=_excel_safe(venue.city) if venue else "")
        ws.cell(row=row_num, column=7, value=_excel_safe(venue.canton) if venue else "")
        ws.cell(
            row=row_num,
            column=8,
            value=event.doors.strftime("%H:%M") if event.doors else "",
        )
        ws.cell(row=row_num, column=9, value=_excel_safe(event.ticket_price))
        ws.cell(row=row_num, column=10, value=_excel_safe(event.ticket_link))
        ws.cell(row=row_num, column=11, value=_excel_safe(event.source_url))
        row_num += 1

    for col in ws.columns:
        max_len = 0
        col_letter = col[0].column_letter
        for cell in col:
            if cell.value:
                max_len = max(max_len, len(str(cell.value)))
        ws.column_dimensions[col_letter].width = min(max_len + 2, 50)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(
        buf,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=f"events_{datetime.now().strftime('%Y%m%d')}.xlsx",
    )


@bp.route("/admin/analytics", methods=["GET", "POST"])
@admin_required
def analytics():
    if request.method == "POST":
        timeframe = request.form.get("timeframe", "7d")
        valid = {t for t, _ in TIMEFRAMES}
        if timeframe not in valid:
            timeframe = "7d"
        success, message = generate_report(timeframe)
        flash(message, "success" if success else "error")
        return redirect(url_for("admin.analytics"))
    report_exists = REPORT_PATH.exists()
    report_mtime = (
        datetime.fromtimestamp(REPORT_PATH.stat().st_mtime) if report_exists else None
    )
    return render_template(
        "analytics.html",
        timeframes=TIMEFRAMES,
        report_exists=report_exists,
        report_mtime=report_mtime,
    )


@bp.route("/admin/analytics/view")
@admin_required
def analytics_view():
    if not REPORT_PATH.exists():
        flash(_("No report has been generated yet. Use the form to create one."))
        return redirect(url_for("admin.analytics"))
    return send_file(REPORT_PATH, mimetype="text/html")


@bp.route("/admin/analytics/stats")
@admin_required
def analytics_stats():
    stats = read_stats()
    age = stats_age_seconds()
    # Regenerate in the background when the cache is missing or the scheduler
    # looks dead (dev mode, or the first gunicorn worker died). Never generate
    # inline: parsing 60 days of logs must not block a request.
    if stats is None or age is None or age > 3 * STATS_INTERVAL_MINUTES * 60:
        # _get_current_object() is the documented LocalProxy escape hatch.
        kick_stats_generation(current_app._get_current_object())  # noqa: SLF001
    if stats is None:
        return jsonify({"status": "pending"}), 202
    return jsonify({"status": "ok", "age_seconds": age, **stats})


@bp.route("/admin/statistics")
@admin_required
def statistics():
    now = datetime.now()
    show_past = request.args.get("past") == "1"
    return render_template(
        "admin_statistics.html",
        popularity=event_popularity(include_past=show_past),
        show_past=show_past,
        page_views=read_page_views(),
        monthly=db_stats.monthly_series(),
        yearly=db_stats.events_per_year(),
        by_genre=db_stats.events_by_parent_genre(),
        by_canton=db_stats.events_by_canton(),
        top_venues=db_stats.top_venues(),
        price_stats=db_stats.ticket_price_stats(),
        now=now,
    )


@bp.route("/admin/scrape-suspects", methods=["GET"])
@admin_required
def scrape_suspects():
    import json

    suspects = ScrapeSuspect.query.order_by(ScrapeSuspect.last_seen.desc()).all()
    rows = [
        {
            "suspect": s,
            "signals": json.loads(s.signals or "[]"),
            "sample_paths": json.loads(s.sample_paths or "[]"),
        }
        for s in suspects
    ]
    return render_template("scrape_suspects.html", rows=rows)


@bp.route("/admin/scrape-suspects/clear", methods=["POST"])
@admin_required
def clear_scrape_suspects():
    deleted = ScrapeSuspect.query.delete()
    db.session.commit()
    flash(_("Cleared %(n)d suspect(s).", n=deleted), "success")
    return redirect(url_for("admin.scrape_suspects"))


@bp.route("/admin/weekly-image")
@admin_required
def weekly_calendar_image():
    week_param = request.args.get("week", "")
    try:
        ref = datetime.strptime(week_param, "%Y-%m-%d").date()
    except ValueError:
        ref = datetime.now().date()
    monday = ref - timedelta(days=ref.weekday())

    genre_param = (request.args.get("genre") or "").strip() or None
    if genre_param not in [*parent_genre_names(), OTHER]:
        genre_param = None

    img = generate_weekly_calendar_image(monday, parent_genre=genre_param)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    buf.seek(0)
    suffix = f"_{genre_param.lower().replace('/', '-')}" if genre_param else ""
    return send_file(
        buf,
        mimetype="image/png",
        as_attachment=True,
        download_name=f"events_week_{monday.strftime('%Y-%m-%d')}{suffix}.png",
    )


# --- Landing-page intro texts ------------------------------------------------


@bp.route("/admin/page-texts")
@admin_required
def page_texts():
    from diytracker.services.genre_catalog import genre_slugs
    from diytracker.services.seo import slugify
    from diytracker.utils import CANTONS

    # Which locales already have a text, per page: {(kind, key): {locales}}.
    locales_by_page = {}
    for row in PageText.query.all():
        locales_by_page.setdefault((row.kind, row.key), set()).add(row.locale)
    cantons = sorted((slugify(name), name) for name in CANTONS.values())
    genres = sorted(genre_slugs().items())
    return render_template(
        "page_texts.html",
        cantons=cantons,
        genres=genres,
        locales_by_page=locales_by_page,
    )


@bp.route("/admin/page-texts/<kind>/<key>", methods=["GET", "POST"])
@admin_required
def edit_page_text(kind, key):
    from diytracker.services.i18n import SUPPORTED_LOCALES
    from diytracker.services.page_texts import valid_page_text_keys

    if kind not in ("canton", "genre") or key not in valid_page_text_keys()[kind]:
        abort(404)

    rows = {row.locale: row for row in PageText.query.filter_by(kind=kind, key=key)}
    form = PageTextForm()
    if request.method == "POST" and form.validate_on_submit():
        for locale in SUPPORTED_LOCALES:
            text = (getattr(form, f"text_{locale}").data or "").strip()
            row = rows.get(locale)
            if text:
                if row is None:
                    db.session.add(
                        PageText(kind=kind, key=key, locale=locale, text=text)
                    )
                elif row.text != text:
                    row.text = text
            elif row is not None:
                # Blanking a locale deletes its row so the de-fallback applies.
                db.session.delete(row)
        db.session.commit()
        bust_cache()
        flash(_("Page text saved."))
        return redirect(url_for("admin.page_texts"))
    if request.method == "GET":
        for locale in SUPPORTED_LOCALES:
            if locale in rows:
                getattr(form, f"text_{locale}").data = rows[locale].text
    return render_template("edit_page_text.html", form=form, kind=kind, key=key)


# --- Genre taxonomy ----------------------------------------------------------
# The page itself is /genres (submissions.manage_genres), shared with every
# logged-in user; these are its admin-only actions. Each one redirects back
# to the section of /genres it was submitted from.


def _genres_url(section=None):
    """/genres, opened at one parent's section (its slug) or "other"."""
    if section is None:
        return url_for("submissions.manage_genres")
    return url_for("submissions.manage_genres", open=section) + f"#g-{section}"


def _genre_back():
    """Where a genre form posts back to: /genres, never off-site."""
    back = request.form.get("back") or ""
    if back.startswith("/genres") and "//" not in back:
        return redirect(back)
    return redirect(_genres_url())


def _parent_or_none(raw_id):
    """The ParentGenre for a form value; "" means unassigned (None)."""
    from diytracker.models import ParentGenre

    if not raw_id:
        return None
    try:
        parent = db.session.get(ParentGenre, int(raw_id))
    except ValueError:
        parent = None
    if parent is None:
        abort(400)
    return parent


# Addresses of the former standalone admin pages, kept for bookmarks.
@bp.route("/admin/genres")
@admin_required
def genres():
    return redirect(_genres_url(), code=301)


@bp.route("/admin/genres/<slug>")
@admin_required
def genre_detail(slug):
    return redirect(_genres_url(slug), code=301)


@bp.route("/admin/genres/parents", methods=["POST"])
@admin_required
def create_parent_genre():
    from diytracker.services.genre_catalog import TaxonomyError, create_parent

    try:
        parent = create_parent(request.form.get("name"), current_user())
    except TaxonomyError as exc:
        flash(str(exc))
        return redirect(_genres_url())
    flash(_("Parent genre '%(name)s' added.", name=parent.name))
    return redirect(_genres_url(parent.slug))


@bp.route("/admin/genres/parents/<int:parent_id>/rename", methods=["POST"])
@admin_required
def rename_parent_genre(parent_id):
    from diytracker.models import ParentGenre
    from diytracker.services.genre_catalog import TaxonomyError, rename_parent

    parent = db.get_or_404(ParentGenre, parent_id)
    old_name = parent.name
    try:
        rename_parent(parent, request.form.get("name"), current_user())
    except TaxonomyError as exc:
        db.session.rollback()
        flash(str(exc))
        return redirect(_genres_url(parent.slug))
    if parent.name != old_name:
        flash(_("Renamed '%(old)s' to '%(new)s'.", old=old_name, new=parent.name))
    # The section anchor follows the new slug.
    return redirect(_genres_url(parent.slug))


@bp.route("/admin/genres/parents/<int:parent_id>/delete", methods=["POST"])
@admin_required
def delete_parent_genre(parent_id):
    from diytracker.models import ParentGenre
    from diytracker.services.genre_catalog import delete_parent

    parent = db.get_or_404(ParentGenre, parent_id)
    name = parent.name
    orphaned = delete_parent(parent, current_user())
    flash(
        _(
            "Parent genre '%(name)s' deleted; %(count)d genres are now unassigned.",
            name=name,
            count=orphaned,
        )
    )
    return redirect(_genres_url("other"))


@bp.route("/admin/genres/parents/<int:parent_id>/move", methods=["POST"])
@admin_required
def move_parent_genre(parent_id):
    from diytracker.models import ParentGenre
    from diytracker.services.genre_catalog import move_parent

    parent = db.get_or_404(ParentGenre, parent_id)
    direction = request.form.get("direction")
    if direction not in ("up", "down"):
        abort(400)
    move_parent(parent, direction)
    return redirect(_genres_url())


@bp.route("/admin/genres/genre/<int:genre_id>/parent", methods=["POST"])
@admin_required
def set_genre_parent(genre_id):
    from diytracker.models import Genre
    from diytracker.services.genre_catalog import set_genre_parent as assign

    genre = db.get_or_404(Genre, genre_id)
    parent = _parent_or_none(request.form.get("parent_id"))
    assign(genre, parent, current_user())
    flash(
        _(
            "'%(name)s' now files under %(parent)s.",
            name=genre.name,
            parent=parent.name if parent else OTHER,
        )
    )
    return _genre_back()


# TEMPORARY: bulk assignment for the genres that were added to the catalog
# before parents were assignable (the "Other" section of /genres). Remove
# this route, together with that section's form, once production has none
# left.
@bp.route("/admin/genres/unassigned", methods=["GET", "POST"])
@admin_required
def genre_orphans():
    from diytracker.models import Genre
    from diytracker.services.genre_catalog import (
        TaxonomyError,
        add_genre,
        recompute_event_parents,
    )
    from diytracker.services.genre_catalog import set_genre_parent as assign

    if request.method == "GET":
        return redirect(_genres_url("other"), code=301)

    # Resolve every submitted parent before writing anything: a bad id aborts
    # with 400, and it used to do so after the first half of the form had
    # already been committed.
    # Catalog rows without a parent: field "genre-<id>" = parent id.
    genre_moves = []
    for genre in Genre.query.filter(Genre.parent_id.is_(None)).all():
        parent = _parent_or_none(request.form.get(f"genre-{genre.id}"))
        if parent is not None:
            genre_moves.append((genre, parent))
    # Event tokens missing from the catalog: "token-<n>" = parent id,
    # "token-name-<n>" = the token, added to the catalog as written.
    token_adds = []
    for key, value in request.form.items():
        if not key.startswith("token-") or key.startswith("token-name-"):
            continue
        parent = _parent_or_none(value)
        name = request.form.get(f"token-name-{key.removeprefix('token-')}")
        if parent is not None and name:
            token_adds.append((name, parent))

    # One transaction: every write is staged without committing, and the
    # single recompute at the end commits it together with the events'
    # reclassification (each add_genre used to commit and recompute all
    # events on its own).
    actor = current_user()
    try:
        for genre, parent in genre_moves:
            assign(genre, parent, actor, recompute=False)
        for name, parent in token_adds:
            add_genre(name, parent, actor, recompute=False)
    except TaxonomyError as exc:
        db.session.rollback()
        flash(str(exc))
        return redirect(_genres_url("other"))
    recompute_event_parents()
    assigned = len(genre_moves) + len(token_adds)
    flash(_("%(count)d genres assigned.", count=assigned))
    return redirect(_genres_url("other"))
