import io
import json
from collections import Counter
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
from flask_babel import gettext as _
from sqlalchemy import func
from sqlalchemy.orm import joinedload

from diytracker.forms import (
    AccountCreateForm,
    AccountInviteForm,
    AccountTypeForm,
    ActOriginForm,
    BandMemberForm,
    DeleteEventForm,
    DeleteVenueForm,
    EventEditForm,
    LabelCreateForm,
    LabelDeleteForm,
    LabelEditForm,
    MergeForm,
    PageTextForm,
    RemoveBandMemberForm,
    VenueEditForm,
    get_canton_choices,
)
from diytracker.models import (
    Act,
    BandMember,
    Event,
    Genre,
    HelpAnswer,
    Label,
    PageText,
    ParentGenre,
    ScrapedEvent,
    ScrapeSuspect,
    ScreenedName,
    Submitter,
    Tag,
    Venue,
    db,
    utcnow,
)
from diytracker.services import accounts as account_service
from diytracker.services import (
    auto_approval,
    db_stats,
    event_dedup,
    help_tasks,
    venue_profiles,
)
from diytracker.services import bands as band_service
from diytracker.services import labels as label_service
from diytracker.services import tags as tag_catalog
from diytracker.services.acts import (
    UNREVIEWED_SOURCES,
    act_directory,
    meets_show_threshold,
    set_alias,
    set_origin,
)
from diytracker.services.analytics import (
    REPORT_PATH,
    TIMEFRAMES,
    generate_report,
    read_stats,
    stats_age_seconds,
)
from diytracker.services.audit import record
from diytracker.services.auth import (
    admin_required,
    current_user,
    safe_redirect_target,
)
from diytracker.services.cache import bust_cache
from diytracker.services.calendar_image import generate_weekly_calendar_image
from diytracker.services.event_views import event_popularity
from diytracker.services.events import delete_event as delete_event_service
from diytracker.services.events import (
    event_data_from_form,
    resolve_venue_from_form,
    upcoming_filter,
    update_event,
)
from diytracker.services.genre_catalog import (
    OTHER,
    TaxonomyError,
    create_parent,
    delete_parent,
    find_genre,
    genre_slugs,
    merge_genre,
    move_parent,
    parent_genre_names,
    rename_parent,
)
from diytracker.services.genre_catalog import set_genre_parent as assign_genre_parent
from diytracker.services.i18n import SUPPORTED_LOCALES
from diytracker.services.ingest_dedup import find_calendar_duplicates
from diytracker.services.labels import all_label_choices
from diytracker.services.limits import limiter
from diytracker.services.notifications import notify_label_event_edited
from diytracker.services.page_texts import valid_page_text_keys
from diytracker.services.page_views import read_page_views
from diytracker.services.scraper import (
    SCRAPE_INTERVAL_HOURS,
    get_last_scrape_time,
    get_progress,
    is_running,
    next_scheduled_scrape,
)
from diytracker.services.seo import slugify
from diytracker.services.transaction import after_commit, unit_of_work
from diytracker.services.uploads import UPLOAD_FOLDER, save_flyer_file
from diytracker.services.venue import (
    VenueInUseError,
    outside_switzerland_message,
    planned_backfills,
    rotate_accessibility_link,
    update_venue,
    venue_event_counts,
)
from diytracker.services.venue import delete_venue as delete_venue_service
from diytracker.services.venue import merge_venues as merge_venues_service
from diytracker.services.venue import scan_duplicates as venue_dedup_scan
from diytracker.utils import CANTONS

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
    # The schedule belongs to the systemd timer; ask it. Off the server (dev,
    # tests) there is no timer, so estimate from the nominal interval.
    next_scrape = next_scheduled_scrape() or (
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
    if request.method == "GET" and not form.fill_from(event):
        # Dangling venue_id (venue was deleted out from under this event).
        flash(
            _(
                "This event's venue no longer exists. Please select or "
                "create a venue below."
            )
        )
    if request.method == "POST" and form.validate_on_submit():
        actor = current_user()
        with unit_of_work():
            # The venue before anything else: a bail-out after touching the
            # event would leave half the edit staged.
            venue, _created, error = resolve_venue_from_form(form)
            if error:
                db.session.rollback()
                flash(
                    outside_switzerland_message()
                    if error == "outside_switzerland"
                    else _("Selected venue does not exist.")
                )
                return redirect(url_for("admin.edit_event", event_id=event_id))
            flyer = save_flyer_file(
                form.flyer.data,
                current_app.config.get("UPLOAD_FOLDER", UPLOAD_FOLDER),
            )
            data = event_data_from_form(form, actor, flyer=flyer, with_status=True)
            update_event(event, data, venue=venue, actor=actor)
        # After the commit, and never fatal: an SMTP failure must not
        # break the edit that already happened.
        if event.label is not None and event.label.promoter_id != actor.id:
            notify_label_event_edited(event.label.promoter, event, event.label)
        flash(_("Event updated successfully!"))
        # Told, not stopped: an admin editing may well be merging two listings
        # by hand, and the other copy is theirs to delete.
        duplicates = find_calendar_duplicates(
            event.date.date(),
            event.name,
            venue.name,
            venue.city,
            exclude_event_id=event.id,
        )
        if duplicates:
            flash(
                _(
                    "This now looks like a show already on the calendar: "
                    "%(shows)s. Delete one of them if they are the same.",
                    shows=", ".join(f"#{m['id']} {m['title']}" for m in duplicates),
                )
            )
        return redirect(url_for("admin.admin"))

    return render_template("edit_event.html", form=form, event=event)


@bp.route("/admin/delete_event/<int:event_id>", methods=["POST"])
@admin_required
def delete_event(event_id):
    form = DeleteEventForm()
    if not form.validate_on_submit():
        abort(400)
    event = Event.query.get_or_404(event_id)
    replaced_by = form.replaced_by.data
    if replaced_by and (
        replaced_by == event.id or db.session.get(Event, replaced_by) is None
    ):
        flash(_("Event #%(id)d doesn't exist; nothing was deleted.", id=replaced_by))
        return redirect(url_for("admin.admin"))
    with unit_of_work():
        delete_event_service(event, current_user(), replaced_by=replaced_by)
    flash(_("Event deleted successfully!"))
    return redirect(url_for("admin.admin"))


@bp.route("/admin/bands", methods=["GET"])
@admin_required
def bands():
    # Acts with enough shows for a page, undecided ones first: those are the
    # ones waiting on a human. ?origin= narrows to one origin.
    # ?origin=review lists submitters' proposals awaiting an admin decision.
    wanted = request.args.get("origin") or None

    def needs_review(entry):
        return entry["source"] in UNREVIEWED_SOURCES

    def matches(entry):
        if wanted == "review":
            return needs_review(entry)
        return wanted is None or entry["origin"] == wanted

    eligible = [e for e in act_directory().values() if meets_show_threshold(e)]
    rows = [entry for entry in eligible if matches(entry)]
    rank = {"unknown": 0, "local": 1, "foreign": 2, "not_a_band": 3}
    rows.sort(
        key=lambda e: (
            -1 if needs_review(e) else rank[e["origin"]],
            -len(e["event_ids"]),
            e["slug"],
        )
    )
    counts = Counter(e["origin"] for e in eligible)
    counts["review"] = sum(1 for e in eligible if needs_review(e))
    venue_names = dict(db.session.query(Venue.id, Venue.name))
    return render_template(
        "admin_bands.html",
        rows=rows,
        counts=counts,
        wanted=wanted,
        venue_names=venue_names,
        form=ActOriginForm(),
        member_form=BandMemberForm(),
        remove_member_form=RemoveBandMemberForm(),
        act_ids=dict(db.session.query(Act.slug, Act.id)),
        members=band_service.members_by_act(),
    )


@bp.route("/admin/bands", methods=["POST"])
@admin_required
def set_band_origin():
    form = ActOriginForm()
    if not form.validate_on_submit():
        abort(400)
    actor = current_user()
    same_as = slugify((form.same_as.data or "").strip())
    if same_as == form.slug.data:
        flash(_("A band can't be another spelling of itself."), "error")
        return redirect(
            url_for("admin.bands", origin=request.args.get("origin") or None)
        )
    with unit_of_work():
        if same_as:
            set_alias(form.slug.data, same_as, "admin", name=form.name.data.strip())
            detail = f"slug={form.slug.data} alias_of={same_as}"
        else:
            set_origin(
                form.slug.data,
                form.origin.data,
                "admin",
                name=form.name.data.strip(),
                place=(form.place.data or "").strip(),
            )
            detail = (
                f"slug={form.slug.data} origin={form.origin.data} "
                f"name={form.name.data!r} place={form.place.data!r}"
            )
        record("act.origin", "act", 0, actor=actor, detail=detail)
        after_commit(bust_cache)
    flash(_("Saved %(name)s.", name=form.name.data))
    return redirect(url_for("admin.bands", origin=request.args.get("origin") or None))


def _back_to_bands():
    return redirect(url_for("admin.bands", origin=request.args.get("origin") or None))


@bp.route("/admin/bands/members", methods=["POST"])
@admin_required
def add_band_member():
    """Let an existing account edit one band's page. Accounts are created on
    /admin/accounts; this only grants the band.
    """
    form = BandMemberForm()
    if not form.validate_on_submit():
        flash(_("Enter a valid email address."), "error")
        return _back_to_bands()
    act = band_service.act_for(form.slug.data)
    if act is None:
        abort(404)
    email = form.email.data.strip()
    user = Submitter.query.filter(func.lower(Submitter.email) == email.lower()).first()
    if user is None:
        flash(
            _(
                "There is no account for %(email)s. Create it on the Accounts "
                "page first, then grant the band.",
                email=email,
            ),
            "error",
        )
        return _back_to_bands()
    if BandMember.query.filter_by(act_id=act.id, submitter_id=user.id).first():
        flash(
            _("%(email)s can already edit %(band)s.", email=user.email, band=act.name)
        )
        return _back_to_bands()
    with unit_of_work():
        db.session.add(BandMember(act_id=act.id, submitter_id=user.id))
        record(
            "band.grant",
            "act",
            act.id,
            actor=current_user(),
            detail=f"slug={act.slug} email={user.email}",
        )
    flash(_("%(email)s can now edit %(band)s.", email=user.email, band=act.name))
    return _back_to_bands()


@bp.route("/admin/bands/members/<int:member_id>/delete", methods=["POST"])
@admin_required
def remove_band_member(member_id):
    form = RemoveBandMemberForm()
    if not form.validate_on_submit():
        abort(400)
    member = db.get_or_404(BandMember, member_id)
    act, user = member.act, member.submitter
    with unit_of_work():
        db.session.delete(member)
        record(
            "band.revoke",
            "act",
            act.id,
            actor=current_user(),
            detail=f"slug={act.slug} email={user.email}",
        )
    flash(_("%(email)s can no longer edit %(band)s.", email=user.email, band=act.name))
    return _back_to_bands()


@bp.route("/admin/venues", methods=["GET"])
@admin_required
def venues():
    rows = (
        db.session.query(Venue, func.count(Event.id).label("event_count"))
        .options(joinedload(Venue.profile), joinedload(Venue.accessibility))
        .outerjoin(Event, Event.venue_id == Venue.id)
        .group_by(Venue.id)
        .order_by(func.lower(Venue.name).asc())
        .all()
    )
    total = len(rows)
    # ?missing= lists what is left to fill in.
    missing = request.args.get("missing")
    if missing == "coords":
        rows = [row for row in rows if not (row[0].coords or "").strip()]
    elif missing in ("website", "status"):
        rows = [row for row in rows if not getattr(row[0].profile, missing, None)]
    else:
        missing = None
    return render_template(
        "venues.html",
        venues=rows,
        total=total,
        missing=missing,
        statuses=venue_profiles.STATUSES,
        delete_form=DeleteVenueForm(),
    )


@bp.route("/admin/venues/<int:venue_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_venue(venue_id):
    venue = Venue.query.get_or_404(venue_id)
    form = VenueEditForm(obj=venue, data=venue_profiles.profile_values(venue.profile))
    form.canton.choices = [("", _("— none —")), *get_canton_choices()]
    if request.method == "POST" and form.validate_on_submit():
        # The upload is saved first: a failed one must not block the rest.
        folder = current_app.config.get("UPLOAD_FOLDER", UPLOAD_FOLDER)
        image = save_flyer_file(form.image.data, folder)
        with unit_of_work():
            update_venue(
                venue,
                name=form.name.data,
                address=form.address.data,
                city=form.city.data,
                canton=form.canton.data,
                plz=form.plz.data,
                coords=form.coords.data,
            )
            venue_profiles.save_profile(
                venue,
                form.profile_values(),
                current_user(),
                image=image,
                remove_image=form.remove_image.data,
            )
        if form.image.data and not image:
            flash(_("The picture could not be read and was not saved."), "error")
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
    try:
        with unit_of_work():
            delete_venue_service(venue)
    except VenueInUseError as exc:
        names = ", ".join(e.name for e in exc.sample)
        more = _(" and %(k)d more", k=exc.count - 3) if exc.count > 3 else ""
        flash(
            _(
                'Cannot delete venue "%(venue)s": it still has %(n)d event(s) '
                "(%(names)s%(more)s). Reassign or delete those events first.",
                venue=venue.name,
                n=exc.count,
                names=names,
                more=more,
            )
        )
        return redirect(url_for("admin.venues"))
    flash(_("Venue deleted."))
    return redirect(url_for("admin.venues"))


# POST only: this rotates the token and so invalidates the venue's current
# link. As a GET, any cross-site <img> loaded in an admin's browser could do
# that silently. CSRF is checked by the global CSRFProtect.
@bp.route("/admin/venues/<int:venue_id>/accessibility-link", methods=["POST"])
@admin_required
def generate_accessibility_link(venue_id):
    venue = Venue.query.get_or_404(venue_id)
    with unit_of_work():
        rotate_accessibility_link(venue)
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
        ws.cell(row=row_num, column=4, value=_excel_safe(event.genre_names))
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
    # Stats are regenerated by `flask stats` on a systemd timer, never from a
    # request. Stale numbers are still served; age_seconds says how stale.
    if stats is None:
        return jsonify({"status": "pending"}), 202
    return jsonify({"status": "ok", "age_seconds": age, **stats})


@bp.route("/admin/statistics")
@admin_required
def statistics():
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
    )


@bp.route("/admin/scrape-suspects", methods=["GET"])
@admin_required
def scrape_suspects():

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


@bp.route("/admin/auto-approval")
@admin_required
def auto_approval_page():
    """What auto-approval would do, the names it waits for, and its lists."""
    would, waiting = [], []
    if auto_approval.mode() != auto_approval.OFF:
        screener = auto_approval.Screener()
        for rec in auto_approval.pending_rows():
            verdict = screener.check(rec)
            if verdict.outcome == auto_approval.APPROVE:
                would.append((rec, verdict))
            elif verdict.outcome == auto_approval.FLAG:
                waiting.append((rec, verdict))
    lists = {verdict: [] for verdict in ScreenedName.VERDICTS}
    for row in ScreenedName.query.order_by(ScreenedName.kind, ScreenedName.key):
        lists[row.verdict].append(row)
    published = (
        db.session.query(Event)
        .join(ScrapedEvent, ScrapedEvent.approved_event_id == Event.id)
        .filter(ScrapedEvent.auto_verdict == auto_approval.PUBLISHED)
        .order_by(ScrapedEvent.approved_at.desc())
        .limit(50)
        .all()
    )
    return render_template(
        "admin_auto_approval.html",
        mode=auto_approval.mode(),
        would=would,
        waiting=waiting,
        lists=lists,
        published=published,
        summary=auto_approval.trial_summary(),
    )


@bp.route("/admin/auto-approval/names", methods=["POST"])
@admin_required
def screen_name():
    """Judge a name: from the list of unchecked bands, or typed in."""
    name = request.form.get("name", "").strip()
    kind = request.form.get("kind", "band")
    decision = request.form.get("decision", "")
    actor = current_user()
    with unit_of_work():
        if decision in ("local", "foreign", "not_a_band"):
            row = auto_approval.clear_name(
                name, decision, actor, is_title=request.form.get("is_title") == "1"
            )
        elif (
            decision in (ScreenedName.BLOCKED, ScreenedName.LARGE)
            and kind in ScreenedName.KINDS
        ):
            row = auto_approval.list_name(
                kind, name, decision, actor, note=request.form.get("note")
            )
        else:
            abort(400)
    flash(_("Saved: %(name)s", name=name) if row else _("That name can't be saved."))
    return redirect(url_for("admin.auto_approval_page"))


@bp.route("/admin/auto-approval/names/<int:name_id>/remove", methods=["POST"])
@admin_required
def unscreen_name(name_id):
    row = db.session.get(ScreenedName, name_id) or abort(404)
    with unit_of_work():
        auto_approval.unlist(row, current_user())
    return redirect(url_for("admin.auto_approval_page"))


@bp.route("/admin/help")
@admin_required
def help_answers():
    # Answers from /contribute/: open ones first, oldest first so nothing
    # waits forever; the last 50 done ones below for reference.
    open_rows = (
        db.session.query(HelpAnswer)
        .filter(HelpAnswer.done_at.is_(None))
        .order_by(HelpAnswer.created_at)
        .all()
    )
    done_rows = (
        db.session.query(HelpAnswer)
        .filter(HelpAnswer.done_at.isnot(None))
        .order_by(HelpAnswer.done_at.desc())
        .limit(50)
        .all()
    )
    return render_template(
        "admin_help.html",
        open_rows=open_rows,
        done_rows=done_rows,
        task_titles=help_tasks.TASK_TITLES,
    )


@bp.route("/admin/help/<int:answer_id>/done", methods=["POST"])
@admin_required
def help_answer_done(answer_id):
    row = db.get_or_404(HelpAnswer, answer_id)
    done = request.form.get("done", "1") == "1"
    with unit_of_work():
        help_tasks.set_done(row, done)
        action = "help_answer_done" if done else "help_answer_reopened"
        record(action, "help_answer", row.id, current_user())
    return redirect(url_for("admin.help_answers"))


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
    back = safe_redirect_target(request.form.get("back"))
    if back and back.startswith("/genres"):
        return redirect(back)
    return redirect(_genres_url())


def _parent_or_none(raw_id):
    """The ParentGenre for a form value; "" means unassigned (None)."""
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

    try:
        with unit_of_work():
            parent = create_parent(request.form.get("name"), current_user())
    except TaxonomyError as exc:
        flash(str(exc))
        return redirect(_genres_url())
    flash(_("Parent genre '%(name)s' added.", name=parent.name))
    return redirect(_genres_url(parent.slug))


@bp.route("/admin/genres/parents/<int:parent_id>/rename", methods=["POST"])
@admin_required
def rename_parent_genre(parent_id):

    parent = db.get_or_404(ParentGenre, parent_id)
    old_name = parent.name
    try:
        with unit_of_work():
            rename_parent(parent, request.form.get("name"), current_user())
    except TaxonomyError as exc:
        flash(str(exc))
        return redirect(_genres_url(parent.slug))
    if parent.name != old_name:
        flash(_("Renamed '%(old)s' to '%(new)s'.", old=old_name, new=parent.name))
    # The section anchor follows the new slug.
    return redirect(_genres_url(parent.slug))


@bp.route("/admin/genres/parents/<int:parent_id>/delete", methods=["POST"])
@admin_required
def delete_parent_genre(parent_id):

    parent = db.get_or_404(ParentGenre, parent_id)
    name = parent.name
    with unit_of_work():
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

    parent = db.get_or_404(ParentGenre, parent_id)
    direction = request.form.get("direction")
    if direction not in ("up", "down"):
        abort(400)
    with unit_of_work():
        move_parent(parent, direction)
    return redirect(_genres_url())


@bp.route("/admin/genres/genre/<int:genre_id>/parent", methods=["POST"])
@admin_required
def set_genre_parent(genre_id):

    genre = db.get_or_404(Genre, genre_id)
    parent = _parent_or_none(request.form.get("parent_id"))
    with unit_of_work():
        assign_genre_parent(genre, parent, current_user())
    flash(
        _(
            "'%(name)s' now files under %(parent)s.",
            name=genre.name,
            parent=parent.name if parent else OTHER,
        )
    )
    return _genre_back()


# Bulk filing for the genres without a parent: the "Other" section of
# /genres, where unlisted genres from scrapes and free entry end up.
@bp.route("/admin/genres/unassigned", methods=["GET", "POST"])
@admin_required
def genre_orphans():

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

    # One transaction for the whole form.
    actor = current_user()
    with unit_of_work():
        for genre, parent in genre_moves:
            assign_genre_parent(genre, parent, actor)
    flash(_("%(count)d genres assigned.", count=len(genre_moves)))
    return redirect(_genres_url("other"))


@bp.route("/admin/genres/merge", methods=["POST"])
@admin_required
def merge_genres():
    """Merge one genre into another: its events move over, and it's deleted."""
    source = find_genre(request.form.get("source", "").strip())
    target = find_genre(request.form.get("target", "").strip())
    if source is None or target is None:
        flash(_("Pick two genres from the list."))
        return redirect(_genres_url("other"))
    try:
        with unit_of_work():
            moved = merge_genre(source, target, current_user())
    except TaxonomyError as exc:
        flash(str(exc))
        return redirect(_genres_url("other"))
    flash(
        _(
            "Merged into %(name)s: %(num)d events moved.",
            name=target.name,
            num=moved,
        )
    )
    return redirect(_genres_url("other"))


# --- Tags --------------------------------------------------------------------
# Listed on /genres (submissions.manage_genres, its "tags" section); adding
# and deleting are submissions routes, open to everyone logged in.


def _tags_url():
    return url_for("submissions.manage_genres") + "#tags"


@bp.route("/admin/tags/<int:tag_id>/rename", methods=["POST"])
@admin_required
def rename_tag(tag_id):
    tag = db.get_or_404(Tag, tag_id)
    old_name = tag.name
    try:
        with unit_of_work():
            tag_catalog.rename_tag(tag, request.form.get("name", ""), current_user())
    except tag_catalog.TagError as exc:
        flash(str(exc))
        return redirect(_tags_url())
    if tag.name != old_name:
        flash(_("Tag renamed to '%(name)s'.", name=tag.name))
    return redirect(_tags_url())


@bp.route("/admin/tags/merge", methods=["POST"])
@admin_required
def merge_tags():
    """Merge one tag into another: its events move over, and it's deleted."""
    source = tag_catalog.find_tag(request.form.get("source", ""))
    target = tag_catalog.find_tag(request.form.get("target", ""))
    if source is None or target is None:
        flash(_("Pick two tags from the list."))
        return redirect(_tags_url())
    try:
        with unit_of_work():
            moved = tag_catalog.merge_tag(source, target, current_user())
    except tag_catalog.TagError as exc:
        flash(str(exc))
        return redirect(_tags_url())
    flash(
        _(
            "Merged into %(name)s: %(num)d events moved.",
            name=target.name,
            num=moved,
        )
    )
    return redirect(_tags_url())


# --- Labels (/admin/labels) --------------------------------------------------
# Moved from the diytracker-admin TUI. Promoters manage their own labels on
# /promoter/; this is where an admin creates one for a promoter, fixes a
# name, hands a label to another promoter or deletes it.


@bp.route("/admin/labels", methods=["GET"])
@admin_required
def labels():
    query = request.args.get("q", "")
    return render_template(
        "admin_labels.html",
        rows=label_service.list_labels(query),
        query=query,
        form=LabelCreateForm(),
    )


@bp.route("/admin/labels", methods=["POST"])
@admin_required
def create_label():
    form = LabelCreateForm()
    if not form.validate_on_submit():
        flash(_("Enter a label name and the promoter's email."), "error")
        return redirect(url_for("admin.labels"))
    try:
        with unit_of_work():
            label = label_service.create_label(
                form.name.data, form.promoter_email.data, current_user()
            )
    except label_service.LabelError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.labels"))
    flash(_("Label %(name)s created.", name=label.name))
    return redirect(url_for("admin.labels"))


@bp.route("/admin/labels/<int:label_id>", methods=["GET", "POST"])
@admin_required
def edit_label(label_id):
    label = db.get_or_404(Label, label_id)
    form = LabelEditForm(
        data=None
        if request.method == "POST"
        else {
            "name": label.name,
            "description": label.description,
            "promoter_email": label.promoter.email,
        }
    )
    if form.validate_on_submit():
        try:
            with unit_of_work():
                changes = label_service.edit_label(
                    label,
                    form.name.data,
                    form.description.data,
                    form.promoter_email.data,
                    current_user(),
                )
        except label_service.LabelError as exc:
            flash(str(exc), "error")
        else:
            flash(_("Saved.") if changes else _("Nothing changed."))
            return redirect(url_for("admin.edit_label", label_id=label.id))
    return render_template(
        "admin_label_edit.html",
        label=label,
        form=form,
        delete_form=LabelDeleteForm(),
        n_events=Event.query.filter_by(label_id=label.id).count(),
    )


@bp.route("/admin/labels/<int:label_id>/delete", methods=["POST"])
@admin_required
def delete_label(label_id):
    if not LabelDeleteForm().validate_on_submit():
        abort(400)
    label = db.get_or_404(Label, label_id)
    name = label.name
    with unit_of_work():
        detached = label_service.delete_label(label, current_user())
    flash(
        _(
            "Label %(name)s deleted; %(num)d events no longer carry it.",
            name=name,
            num=detached,
        )
    )
    return redirect(url_for("admin.labels"))


# --- Duplicate venues and events (/admin/dedup/...) -------------------------
# Moved from the diytracker-admin TUI. Merges can't be undone, so every merge
# goes through a confirm page that shows what will happen, re-reads the rows
# by id on submit, and leaves the losers' data in the audit log.

MAX_MERGE_LOSERS = 20


def _merge_ids(survivor_raw, losers_raw):
    """(survivor_id, [loser_ids]) from request values, or None if malformed."""
    try:
        survivor_id = int(survivor_raw)
        loser_ids = [int(part) for part in str(losers_raw or "").split(",") if part]
    except TypeError, ValueError:
        return None
    loser_ids = list(dict.fromkeys(loser_ids))
    if not loser_ids or survivor_id in loser_ids or len(loser_ids) > MAX_MERGE_LOSERS:
        return None
    return survivor_id, loser_ids


def _load_merge(model, survivor_raw, losers_raw):
    """(survivor, losers) re-read from the database, or None when the ids are
    malformed or any row is gone (merged away since the page was loaded).
    """
    ids = _merge_ids(survivor_raw, losers_raw)
    if ids is None:
        return None
    survivor = db.session.get(model, ids[0])
    losers = [db.session.get(model, loser_id) for loser_id in ids[1]]
    if survivor is None or any(loser is None for loser in losers):
        return None
    return survivor, losers


def _stale_merge(endpoint):
    flash(
        _("One of these was already merged or deleted. Here is a fresh scan."),
        "error",
    )
    return redirect(url_for(endpoint))


@bp.route("/admin/dedup/venues")
@admin_required
def dedup_venues():
    counts, groups, pairs = venue_dedup_scan()
    return render_template(
        "admin_dedup_venues.html", counts=counts, groups=groups, pairs=pairs
    )


@bp.route("/admin/dedup/venues/confirm")
@admin_required
def confirm_venue_merge():
    loaded = _load_merge(
        Venue, request.args.get("survivor"), request.args.get("losers")
    )
    if loaded is None:
        return _stale_merge("admin.dedup_venues")
    survivor, losers = loaded
    counts = venue_event_counts()
    return render_template(
        "admin_merge_confirm.html",
        kind="venue",
        survivor=survivor,
        losers=losers,
        counts=counts,
        backfills=planned_backfills(survivor, losers),
        events_moving=sum(counts.get(loser.id, 0) for loser in losers),
        form=MergeForm(
            survivor=survivor.id, losers=",".join(str(v.id) for v in losers)
        ),
        action=url_for("admin.merge_venues"),
        back=url_for("admin.dedup_venues"),
    )


@bp.route("/admin/dedup/venues/merge", methods=["POST"])
@admin_required
def merge_venues():
    form = MergeForm()
    if not form.validate_on_submit():
        abort(400)
    loaded = _load_merge(Venue, form.survivor.data, form.losers.data)
    if loaded is None:
        return _stale_merge("admin.dedup_venues")
    survivor, losers = loaded
    with unit_of_work():
        stats = merge_venues_service(survivor, losers, current_user())
    flash(
        _(
            "Merged into %(name)s: %(num)d events moved, %(venues)d venues deleted.",
            name=survivor.name,
            num=stats["events_repointed"],
            venues=stats["venues_deleted"],
        )
    )
    for warning in stats["warnings"]:
        flash(warning, "error")
    return redirect(url_for("admin.dedup_venues"))


@bp.route("/admin/dedup/events")
@admin_required
def dedup_events():
    include_past = request.args.get("past") == "1"
    n_scanned, pairs = event_dedup.scan(include_past=include_past)
    rows = []
    for event_a, event_b, shared in pairs:
        survivor, losers = event_dedup.select_survivor([event_a, event_b])
        rows.append((event_a, event_b, shared, survivor, losers))
    return render_template(
        "admin_dedup_events.html",
        rows=rows,
        n_scanned=n_scanned,
        include_past=include_past,
    )


@bp.route("/admin/dedup/events/confirm")
@admin_required
def confirm_event_merge():
    loaded = _load_merge(
        Event, request.args.get("survivor"), request.args.get("losers")
    )
    if loaded is None:
        return _stale_merge("admin.dedup_events")
    survivor, losers = loaded
    return render_template(
        "admin_merge_confirm.html",
        kind="event",
        survivor=survivor,
        losers=losers,
        preview=event_dedup.merge_preview(losers),
        form=MergeForm(
            survivor=survivor.id, losers=",".join(str(e.id) for e in losers)
        ),
        action=url_for("admin.merge_events"),
        back=url_for("admin.dedup_events"),
    )


@bp.route("/admin/dedup/events/merge", methods=["POST"])
@admin_required
def merge_events():
    form = MergeForm()
    if not form.validate_on_submit():
        abort(400)
    loaded = _load_merge(Event, form.survivor.data, form.losers.data)
    if loaded is None:
        return _stale_merge("admin.dedup_events")
    survivor, losers = loaded
    with unit_of_work():
        stats = event_dedup.merge_events(survivor, losers, current_user())
    flash(
        _(
            "Merged into %(name)s: %(num)d events deleted.",
            name=survivor.name,
            num=stats["events_deleted"],
        )
    )
    return redirect(url_for("admin.dedup_events"))


# --- Accounts (/admin/accounts) ---------------------------------------------
# Band-only, regular and promoter accounts. Admin rights, passwords and
# deleting accounts stay in diytracker-admin (SSH). Invite links are only
# ever emailed to the account's own address, never shown here.


def _per_admin():
    user = current_user()
    return f"admin:{user.id}" if user else request.remote_addr


@bp.route("/admin/accounts", methods=["GET"])
@admin_required
def accounts():
    query = request.args.get("q", "")
    return render_template(
        "admin_accounts.html",
        rows=account_service.list_accounts(query),
        query=query,
        account_type=account_service.account_type,
        now=utcnow(),
        form=AccountCreateForm(),
        type_form=AccountTypeForm(),
        invite_form=AccountInviteForm(),
    )


def _send_invite_or_warn(user, lang):
    try:
        account_service.send_invite(user, lang)
    except Exception:
        current_app.logger.exception("invite email to %s failed", user.email)
        flash(
            _(
                "The invite email to %(email)s could not be sent. Try "
                "resending it later.",
                email=user.email,
            ),
            "error",
        )
        return False
    return True


@bp.route("/admin/accounts", methods=["POST"])
@admin_required
@limiter.limit("20 per hour", key_func=_per_admin, methods=["POST"])
def create_account():
    form = AccountCreateForm()
    if not form.validate_on_submit():
        flash(_("Enter a valid email address."), "error")
        return redirect(url_for("admin.accounts"))
    try:
        with unit_of_work():
            user = account_service.create_account(
                form.email.data, form.kind.data, form.lang.data, current_user()
            )
    except account_service.AccountError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.accounts"))
    if _send_invite_or_warn(user, form.lang.data):
        flash(_("Account created; the invite went to %(email)s.", email=user.email))
    return redirect(url_for("admin.accounts"))


@bp.route("/admin/accounts/<int:user_id>/type", methods=["POST"])
@admin_required
def set_account_type(user_id):
    form = AccountTypeForm()
    if not form.validate_on_submit():
        abort(400)
    user = db.get_or_404(Submitter, user_id)
    try:
        with unit_of_work():
            changed = account_service.set_account_type(
                user, form.kind.data, current_user()
            )
    except account_service.AccountError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.accounts"))
    if changed:
        flash(_("%(email)s's account type changed.", email=user.email))
    return redirect(url_for("admin.accounts"))


@bp.route("/admin/accounts/<int:user_id>/invite", methods=["POST"])
@admin_required
@limiter.limit("20 per hour", key_func=_per_admin, methods=["POST"])
def resend_invite(user_id):
    form = AccountInviteForm()
    if not form.validate_on_submit():
        abort(400)
    user = db.get_or_404(Submitter, user_id)
    try:
        with unit_of_work():
            account_service.reissue_invite(user, form.lang.data, current_user())
    except account_service.AccountError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.accounts"))
    if _send_invite_or_warn(user, form.lang.data):
        flash(_("A new invite went to %(email)s.", email=user.email))
    return redirect(url_for("admin.accounts"))
