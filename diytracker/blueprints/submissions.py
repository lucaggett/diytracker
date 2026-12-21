from datetime import datetime

from dateutil.relativedelta import relativedelta
from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_babel import gettext as _

from diytracker.forms import DeleteScrapedEventForm, EventForm, GenreForm
from diytracker.models import (
    Event,
    Genre,
    ParentGenre,
    ScrapedEvent,
    Tag,
    db,
)
from diytracker.services import auto_approval, queue_approval, queue_review
from diytracker.services import tags as tag_catalog
from diytracker.services.acts import (
    apply_lineup_choices,
    choices_from_form,
    known_band_names,
    match_lineup,
)
from diytracker.services.auth import (
    admin_required,
    current_user,
    submitter_required,
)
from diytracker.services.errors import AdminError
from diytracker.services.events import (
    create_event,
    event_data_from_form,
    resolve_venue_from_form,
)
from diytracker.services.flyer_extract import extraction_enabled
from diytracker.services.genre_catalog import (
    TaxonomyError,
    add_genre,
    event_counts,
    find_genre,
    split_genre_tokens,
    upcoming_genre_counts,
)
from diytracker.services.genre_catalog import delete_genre as delete_catalog_genre
from diytracker.services.ingest_dedup import (
    find_calendar_duplicates,
)
from diytracker.services.labels import owned_label_choices
from diytracker.services.search import like_patterns, normalise_query
from diytracker.services.transaction import unit_of_work
from diytracker.services.uploads import UPLOAD_FOLDER, save_flyer_file
from diytracker.services.venue import (
    outside_switzerland_message,
)

bp = Blueprint("submissions", __name__)

_ALLOWED_QUEUE_PARAMS = {"date_from", "date_to", "source", "q", "page"}
QUEUE_PAGE_SIZE = 50


def _queue_redirect_args():
    """Preserve the queue's filter params across a POST redirect."""
    return {k: v for k, v in request.args.items() if k in _ALLOWED_QUEUE_PARAMS}


def _scraped_event_to_dict(rec):
    data = {
        "source": rec.source,
        "url": rec.url,
        "title": rec.title,
        "performers": rec.performers or rec.title,
        "styles": rec.styles,
        "description": rec.description,
        "start_date": rec.start_date.isoformat() if rec.start_date else None,
        "end_date": rec.end_date.isoformat() if rec.end_date else None,
        "doors_open": rec.doors_open.strftime("%H:%M") if rec.doors_open else None,
        "start_time": rec.start_time.strftime("%H:%M") if rec.start_time else None,
        "venue_name": rec.venue_name,
        "street_address": rec.street_address,
        "city": rec.city,
        "region": rec.region,
        "postal_code": rec.postal_code,
        "ticket_price": rec.ticket_price,
        "ticket_currency": rec.ticket_currency,
        "ticket_url": rec.ticket_url,
        "organizer": rec.organizer,
        "event_status": rec.event_status,
        "flyer": rec.flyer,
        "submitter": rec.submitter,
        "needs_review": rec.needs_review,
        "review_reason": rec.review_reason,
    }
    data["_event_date"] = (
        datetime.combine(rec.start_date, datetime.min.time())
        if rec.start_date
        else None
    )
    data["_scraped_id"] = rec.id
    # The edit row's genre picker starts from these.
    data["_genre_tokens"] = split_genre_tokens(rec.styles)
    return data


def parse_scraped_events(date_from=None, date_to=None, source=None, q=None, page=1):
    """Pending queue rows within the filters, as (dicts, pagination)."""
    now = datetime.now().date()
    if date_from is None:
        date_from = now
    if date_to is None:
        date_to = now + relativedelta(months=2)
    query = ScrapedEvent.query.filter(
        ScrapedEvent.status == ScrapedEvent.STATUS_PENDING,
        # Flagged possible-duplicates are kept out of the main web queue;
        # they're triaged on /queue/duplicates or in the admin TUI.
        ScrapedEvent.needs_review.is_(False),
        ScrapedEvent.start_date >= date_from,
        ScrapedEvent.start_date <= date_to,
    )
    if source:
        query = query.filter(ScrapedEvent.source == source)
    raw_q = normalise_query(q or "")
    if raw_q:
        for pattern in like_patterns(raw_q):
            query = query.filter(
                db.or_(
                    ScrapedEvent.title.ilike(pattern, escape="\\"),
                    ScrapedEvent.performers.ilike(pattern, escape="\\"),
                    ScrapedEvent.venue_name.ilike(pattern, escape="\\"),
                    ScrapedEvent.city.ilike(pattern, escape="\\"),
                    ScrapedEvent.organizer.ilike(pattern, escape="\\"),
                )
            )
    pagination = query.order_by(ScrapedEvent.start_date.asc()).paginate(
        page=page, per_page=QUEUE_PAGE_SIZE, error_out=False
    )
    return [_scraped_event_to_dict(rec) for rec in pagination.items], pagination


def _approval_confirmation(rec, values, asked, band_choices=None):
    """Stop an approval and ask, instead of writing a near-duplicate.

    Renders the staged entry beside whatever it ran into (*asked*, a
    queue_approval.NeedsConfirmation), with every value re-emitted as a
    hidden override field so the answer is the same POST plus a decision:
    ``confirm_venue_id`` (an existing id, or "new"), ``confirm_duplicate``
    and/or ``confirm_same_date``. Nothing has been staged at this point.
    """
    candidates = asked.venue_candidates
    counts = dict(
        db.session.query(Event.venue_id, db.func.count(Event.id))
        .filter(Event.venue_id.in_([v.id for v in candidates] or [0]))
        .group_by(Event.venue_id)
    )
    if asked.canton_missing:
        flash(outside_switzerland_message())
    return render_template(
        "queue_approve_confirm.html",
        rec=_scraped_event_to_dict(rec),
        scraped_id=rec.id,
        overrides={f"override_{k}": v for k, v in values.as_overrides().items()},
        band_choices={f"band__{k}": v for k, v in (band_choices or {}).items()},
        venue_candidates=[
            {
                "id": v.id,
                "name": v.name.strip(),
                "city": (v.city or "").strip(),
                "plz": (v.plz or "").strip(),
                "address": (v.address or "").strip(),
                "events": counts.get(v.id, 0),
            }
            for v in candidates
        ],
        duplicates=list(asked.duplicates),
        same_date_events=list(asked.same_date_events),
        forced_venue=asked.forced_venue,
        canton_missing=asked.canton_missing,
        queue_args=_queue_redirect_args(),
    )


def _queue_refused(exc):
    if exc.reason == "venue_gone":
        flash(_("That venue no longer exists."))
    else:
        flash(_("Invalid event selection."))
    return redirect(url_for("submissions.event_queue", **_queue_redirect_args()))


# Admin-only: approving a queue entry publishes it to the live calendar, and
# deleting one is permanent. An invite grants /submit, not moderation.
def _approve_from_queue():
    """POST /queue: approve one row, with the edit row's overrides."""
    try:
        scraped_id = int(request.form.get("scraped_id"))
    except TypeError, ValueError:
        scraped_id = None
    rec = db.session.get(ScrapedEvent, scraped_id) if scraped_id else None
    if rec is None:
        return _queue_refused(queue_approval.QueueActionRefusedError("not_pending"))
    values = queue_approval.ApprovalValues.from_staged(
        rec,
        {
            key.removeprefix("override_"): value
            for key, value in request.form.items()
            if key.startswith("override_") and key != "override_genre"
        },
        # The picker posts one value per genre; the confirmation page sends
        # them back as one joined value, which getlist() also returns.
        genres=request.form.getlist("override_genre"),
    )
    try:
        with unit_of_work():
            outcome = queue_approval.approve(
                rec,
                values,
                current_user(),
                venue_choice=request.form.get("confirm_venue_id", ""),
                duplicate_confirmed=request.form.get("confirm_duplicate") == "1",
                same_date_confirmed=request.form.get("confirm_same_date") == "1",
                band_choices=choices_from_form(request.form),
            )
    except queue_approval.QueueActionRefusedError as exc:
        return _queue_refused(exc)
    if isinstance(outcome, queue_approval.NeedsConfirmation):
        return _approval_confirmation(
            rec, values, outcome, choices_from_form(request.form)
        )
    flash(_("Event approved and added to calendar!"))
    return redirect(url_for("submissions.event_queue", **_queue_redirect_args()))


@bp.route("/queue", methods=["GET", "POST"])
@admin_required
def event_queue():
    def _parse_date(key):
        raw = request.args.get(key, "").strip()
        try:
            return datetime.strptime(raw, "%Y-%m-%d").date() if raw else None
        except ValueError:
            return None

    filter_date_from = _parse_date("date_from")
    filter_date_to = _parse_date("date_to")
    filter_source = request.args.get("source", "").strip() or None
    filter_q = request.args.get("q", "").strip() or None
    page = request.args.get("page", 1, type=int)
    if request.method == "POST":
        return _approve_from_queue()
    # Before the query, or a date filter reaching back would list rows this
    # very request is about to reject. Not on POST: a row being approved from a
    # page opened before midnight shouldn't vanish from under the admin.
    with unit_of_work():
        queue_review.purge_past()
    events, pagination = parse_scraped_events(
        date_from=filter_date_from,
        date_to=filter_date_to,
        source=filter_source,
        q=filter_q,
        page=page,
    )
    now = datetime.now().date()
    dup_count = ScrapedEvent.query.filter(
        ScrapedEvent.status == ScrapedEvent.STATUS_PENDING,
        ScrapedEvent.needs_review.is_(True),
    ).count()
    verdicts = {}
    if auto_approval.mode() != auto_approval.OFF:
        screener = auto_approval.Screener()
        verdicts = {rec.id: screener.check(rec) for rec in pagination.items}
    for event in events:
        event["_auto"] = verdicts.get(event["_scraped_id"])
        event["_bands"] = match_lineup(event["performers"], event["title"])
    return render_template(
        "event_queue.html",
        events=events,
        # For the "same as…" fields: every band with a show or a decision.
        known_bands=known_band_names()
        if any(b["kind"] == "new" for e in events for b in e["_bands"])
        else [],
        pagination=pagination,
        filter_date_from=(filter_date_from or now).isoformat(),
        filter_date_to=(filter_date_to or (now + relativedelta(months=2))).isoformat(),
        filter_source=filter_source or "",
        filter_q=filter_q or "",
        dup_count=dup_count,
        delete_form=DeleteScrapedEventForm(),
    )


@bp.route("/queue/<int:scraped_id>/delete", methods=["POST"])
@admin_required
def delete_scraped_event(scraped_id):
    form = DeleteScrapedEventForm()
    if not form.validate_on_submit():
        abort(400)
    scraped = ScrapedEvent.query.get_or_404(scraped_id)
    reason = request.form.get("reject_reason", "").strip()[:300]
    try:
        with unit_of_work():
            queue_approval.reject(scraped, current_user(), reason)
    except queue_approval.QueueActionRefusedError:
        flash(_("That queue entry has already been resolved."))
        return redirect(url_for("submissions.event_queue", **_queue_redirect_args()))
    flash(_("Event removed from queue."))
    return redirect(url_for("submissions.event_queue", **_queue_redirect_args()))


@bp.route("/queue/bulk-reject", methods=["POST"])
@admin_required
def bulk_reject_scraped_events():
    form = DeleteScrapedEventForm()
    if not form.validate_on_submit():
        abort(400)
    ids = [x for x in request.form.getlist("scraped_ids") if x.isdigit()]
    reason = request.form.get("reject_reason", "").strip()[:300]
    with unit_of_work():
        count = queue_approval.reject_many(ids, current_user(), reason)
    flash(_("%(num)d events removed from queue.", num=count))
    return redirect(url_for("submissions.event_queue", **_queue_redirect_args()))


@bp.route("/queue/duplicates")
@admin_required
def queue_duplicates():
    with unit_of_work():
        queue_review.purge_past()
    rows, pagination = queue_review.list_flagged(
        page=request.args.get("page", 1, type=int), per_page=QUEUE_PAGE_SIZE
    )
    return render_template(
        "queue_duplicates.html",
        rows=rows,
        pagination=pagination,
        delete_form=DeleteScrapedEventForm(),
    )


@bp.route("/queue/duplicates/bulk/<action>", methods=["POST"])
@admin_required
def bulk_resolve_queue_duplicates(action):
    """Discard or unflag every checked row in one round trip.

    Clearing a konzibot re-push batch row by row is one confirm and one full
    page reload each; this mirrors bulk_reject_scraped_events for the flagged
    queue. Ids that went stale while the page was open are skipped, not fatal.
    """
    form = DeleteScrapedEventForm()
    if not form.validate_on_submit() or action not in ("discard", "unflag"):
        abort(400)
    ids = [int(x) for x in request.form.getlist("scraped_ids") if x.isdigit()]
    actor = current_user()
    with unit_of_work():
        if action == "discard":
            count = queue_review.discard_many(ids, actor=actor)
        else:
            count = queue_review.unflag_many(ids, actor=actor)
    if action == "discard":
        flash(_("%(num)d entries discarded.", num=count))
    else:
        flash(_("%(num)d entries unflagged — they are back in the queue.", num=count))
    return redirect(url_for("submissions.queue_duplicates"))


@bp.route("/queue/duplicates/<int:scraped_id>/<action>", methods=["POST"])
@admin_required
def resolve_queue_duplicate(scraped_id, action):
    form = DeleteScrapedEventForm()
    if not form.validate_on_submit() or action not in ("discard", "unflag"):
        abort(400)
    actor = current_user()
    try:
        with unit_of_work():
            if action == "discard":
                row = queue_review.discard(scraped_id, actor=actor)
            else:
                row = queue_review.unflag(scraped_id, actor=actor)
    except AdminError as exc:
        flash(str(exc))
        return redirect(url_for("submissions.queue_duplicates"))
    if action == "discard":
        flash(_("Discarded “%(title)s”.", title=row.title))
    else:
        flash(_("Unflagged “%(title)s” — it's back in the queue.", title=row.title))
    return redirect(url_for("submissions.queue_duplicates"))


def _render_submit(form, **context):
    """The submit page, with the band picker's autocomplete and whatever it
    had picked (a page sent back for an answer keeps its choices).
    """
    return render_template(
        "submit_event.html",
        form=form,
        known_bands=known_band_names(),
        flyer_reader_url=(
            url_for("api.extract_flyer") if extraction_enabled() else None
        ),
        band_fields={
            key: value
            for key, value in request.form.items()
            if key.startswith(("band__", "band_other__"))
        },
        **context,
    )


@bp.route("/submit", methods=["GET", "POST"])
@submitter_required
def submit_event_link():
    form = EventForm()
    submitter = current_user()
    form.label_id.choices = owned_label_choices(submitter)

    if form.validate_on_submit():
        with unit_of_work():
            venue, created, error = resolve_venue_from_form(
                form, require_new_venue_details=True
            )
            if error:
                db.session.rollback()
                # Re-rendered, not redirected: the submitter keeps what they
                # typed (genres, tags, acts, band picks) and only has to fix
                # the venue. A redirect threw the whole form away, which the
                # flyer reader made common: it fills a new venue's name and
                # city, and a missing postcode then cost everything.
                if error == "outside_switzerland":
                    flash(outside_switzerland_message())
                else:
                    flash(
                        _("Please provide all required venue details for a new venue.")
                        if error == "missing_details"
                        else _("Selected venue does not exist.")
                    )
                return _render_submit(form)
            # The same show already on the calendar: a double submit, or a
            # band someone else (or the scraper) listed first under another
            # title. Say so and let the submitter confirm.
            duplicates = find_calendar_duplicates(
                form.date.data.date(), form.name.data, venue.name, venue.city
            )
            if duplicates and request.form.get("confirm_duplicate") != "1":
                # Nothing is kept from this attempt: a venue created above is
                # only flushed, and the flyer has not been saved yet.
                db.session.rollback()
                return _render_submit(form, duplicates=duplicates)
            # Before the event exists, as in the queue. A non-admin's answer
            # is only a proposal: it is the weakest source and gives no band
            # page until an admin confirms it on /admin/bands.
            if form.acts.data:
                apply_lineup_choices(
                    form.acts.data,
                    form.name.data,
                    choices_from_form(request.form),
                    source="admin" if submitter.is_admin else "submitter",
                )
            if not created and form.venue_id.data in (None, "", "new"):
                flash(_("Venue already exists. Using existing venue."))
            # Saved only once every check has passed: each early return above
            # used to leave the uploaded file behind in static/uploads/.
            flyer = save_flyer_file(
                form.flyer.data,
                current_app.config.get("UPLOAD_FOLDER", UPLOAD_FOLDER),
            )
            create_event(
                event_data_from_form(form, submitter, flyer=flyer),
                venue=venue,
                submitter=submitter,
            )
        flash(_("Event submitted successfully!"))
        return redirect(url_for("public.calendar_view"))

    return _render_submit(form)


@bp.route("/genres", methods=["GET", "POST"])
@submitter_required
def manage_genres():
    """The genre page: the parent genres with the catalog genres filed under
    each, then "Other" (genres without a parent). Any logged-in user can add
    a genre (it shows up in the event form's picker immediately, unassigned)
    and delete genres they added themselves. Admins also manage the tree
    here: their actions post to the admin blueprint's /admin/genres/... routes.
    """
    submitter = current_user()
    form = GenreForm()
    if form.validate_on_submit():
        name = " ".join(form.name.data.split())
        parent_id = request.form.get("parent_id") if submitter.is_admin else None
        existing = find_genre(name)
        if parent_id:
            parent = (
                db.session.get(ParentGenre, int(parent_id))
                if parent_id.isdigit()
                else None
            )
            if parent is None:
                abort(400)
            try:
                with unit_of_work():
                    genre, created = add_genre(name, parent, submitter)
            except TaxonomyError as exc:
                flash(str(exc))
                return redirect(url_for("submissions.manage_genres"))
            if created:
                flash(_("Genre '%(name)s' added.", name=genre.name))
            else:
                flash(
                    _(
                        "'%(name)s' now files under %(parent)s.",
                        name=genre.name,
                        parent=parent.name,
                    )
                )
            return redirect(
                url_for("submissions.manage_genres", open=parent.slug)
                + f"#g-{parent.slug}"
            )
        if existing and existing.listed:
            flash(_("'%(name)s' is already in the list.", name=existing.name))
        elif name:
            # A new genre, or one that came in with an event: adding it by
            # hand puts it in the picker. Unassigned either way.
            try:
                with unit_of_work():
                    genre, _created = add_genre(name, None, submitter)
            except TaxonomyError as exc:
                flash(str(exc))
                return redirect(url_for("submissions.manage_genres"))
            flash(_("Genre '%(name)s' added.", name=genre.name))
        return redirect(url_for("submissions.manage_genres"))

    parents = ParentGenre.query.order_by(ParentGenre.position, ParentGenre.id).all()
    by_parent_id = {}
    for genre in sorted(Genre.query.all(), key=lambda g: g.name.lower()):
        by_parent_id.setdefault(genre.parent_id, []).append(genre)
    parent_events, genre_events = upcoming_genre_counts()
    context = {
        "form": form,
        "submitter": submitter,
        "parents": parents,
        "genres_by_parent": by_parent_id,
        "parent_events": parent_events,
        "genre_events": genre_events,
        "genre_totals": event_counts(),
        "open_section": request.args.get("open"),
        "tags": tag_catalog.all_tags(),
        "tag_events": tag_catalog.upcoming_event_counts(),
        "tag_totals": tag_catalog.event_counts(),
    }
    return render_template("genre_manage.html", **context)


@bp.route("/genres/submit")
@submitter_required
def genre_submissions():
    """Old 'suggest a genre' URL — genres are user-managed now."""
    return redirect(url_for("submissions.manage_genres"))


@bp.route("/genres/<int:genre_id>/delete", methods=["POST"])
@submitter_required
def delete_genre(genre_id):
    submitter = current_user()
    genre = db.session.get(Genre, genre_id)
    if genre is None:
        abort(404)
    if not submitter.is_admin and genre.added_by_id != submitter.id:
        abort(403)
    name = genre.name
    try:
        with unit_of_work():
            delete_catalog_genre(genre, submitter)
    except TaxonomyError as exc:
        flash(str(exc))
        return redirect(url_for("submissions.manage_genres"))
    flash(_("Genre '%(name)s' removed.", name=name))
    return redirect(url_for("submissions.manage_genres"))


# --- Tags --------------------------------------------------------------------
# Listed on /genres under the genre tree (the "tags" section). Adding and
# deleting your own unused tags is open to everyone logged in; renaming,
# merging and deleting used tags are admin routes (admin.py).


def _tags_url():
    return url_for("submissions.manage_genres") + "#tags"


@bp.route("/tags", methods=["POST"])
@submitter_required
def add_tag_route():
    try:
        with unit_of_work():
            tag, created = tag_catalog.add_tag(
                request.form.get("name", ""), current_user()
            )
    except tag_catalog.TagError as exc:
        flash(str(exc))
        return redirect(_tags_url())
    if created:
        flash(_("Tag '%(name)s' added.", name=tag.name))
    else:
        flash(_("'%(name)s' is already in the list.", name=tag.name))
    return redirect(_tags_url())


@bp.route("/tags/<int:tag_id>/delete", methods=["POST"])
@submitter_required
def delete_tag(tag_id):
    """Creators may delete their own tags while no event uses them; admins
    may delete any tag, which takes it off its events.
    """
    submitter = current_user()
    tag = db.get_or_404(Tag, tag_id)
    if not submitter.is_admin and tag.added_by_id != submitter.id:
        abort(403)
    name = tag.name
    try:
        with unit_of_work():
            removed = tag_catalog.delete_tag(
                tag, submitter, allow_used=submitter.is_admin
            )
    except tag_catalog.TagError as exc:
        flash(str(exc))
        return redirect(_tags_url())
    if removed:
        flash(
            _(
                "Tag '%(name)s' removed from %(num)d events and deleted.",
                name=name,
                num=removed,
            )
        )
    else:
        flash(_("Tag '%(name)s' removed.", name=name))
    return redirect(_tags_url())
