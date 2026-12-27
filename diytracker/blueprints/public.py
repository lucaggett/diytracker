import calendar
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from itertools import groupby

from dateutil.relativedelta import relativedelta
from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_babel import gettext as _
from sqlalchemy import or_
from sqlalchemy.orm import joinedload

from diytracker.forms import (
    AccessibilityForm,
    CollaboratorRequestForm,
    HelpAnswerForm,
)
from diytracker.models import (
    Event,
    Label,
    Venue,
    VenueAccessibility,
    VenueProfile,
    db,
    utcnow,
)
from diytracker.services import bands as band_service
from diytracker.services import help_tasks, seasonal, venue_profiles
from diytracker.services.acts import act_links, band_pages, canonical_slug
from diytracker.services.archive import (
    adjacent_months,
    archive_directory,
    archive_month_events,
)
from diytracker.services.auth import current_user, is_logged_in
from diytracker.services.cache import cache
from diytracker.services.calendars import calendars_by_country
from diytracker.services.cantons import canton_directory, known_canton_directory
from diytracker.services.cities import (
    cities_in_canton,
    city_directory,
    city_page_for,
)
from diytracker.services.contact import build_contact_logger, send_contact_email
from diytracker.services.events import upcoming_filter
from diytracker.services.genre_catalog import (
    RETIRED_SLUGS,
    genre_slug_redirect,
    parent_filter,
)
from diytracker.services.genres import genre_directory, known_genre_directory
from diytracker.services.i18n import (
    DEFAULT_LOCALE,
    SUPPORTED_LOCALES,
    canton_in,
    city_in,
    is_localized_request,
    validate_lang,
)
from diytracker.services.ics import build_calendar
from diytracker.services.limits import limiter
from diytracker.services.mail import build_logger
from diytracker.services.page_texts import get_page_text
from diytracker.services.redirects import lookup_redirect
from diytracker.services.scrape_detection import HONEYPOT_PATH
from diytracker.services.search import (
    normalise_query,
    search_events,
    search_venues,
)
from diytracker.services.seo import (
    band_json_ld,
    canonical_url,
    collection_json_ld,
    event_json_ld,
    hreflang_entries,
    localized_paths,
    parse_swiss_coords,
    slugify,
    venue_json_ld,
)
from diytracker.services.transaction import unit_of_work
from diytracker.services.venue import PLACEHOLDER_VENUE_NAME
from diytracker.services.venue_pages import (
    TOP_GENRES,
    nearby_venues,
    venue_directory,
    venue_genres,
    venue_local_bands,
)
from diytracker.services.venue_profiles import is_gone
from diytracker.utils import CANTONS, MAX_EVENT_DAYS, is_safe_link, resolve_canton

bp = Blueprint("public", __name__)

# Non-default locales get URL-prefixed twins of the public pages (/fr/about,
# /it/zuerich/, ...) registered under the SAME endpoint; the default locale
# keeps the bare URL (canonical + hreflang x-default), so nothing Google has
# already indexed ever redirects. `de` is deliberately absent: /de/... 404s.
# Past shows listed on one page; the archive has them all.
CITY_PAST_SHOWS = 20

_LANG_PREFIX = "/<any(fr, it, en):lang_prefix>"


def localized_route(rule, **options):
    """@bp.route plus a locale-prefixed twin under the same endpoint, so
    url_for picks the right rule from the presence of `lang_prefix`.
    """

    def decorator(f):
        endpoint = options.pop("endpoint", f.__name__)
        bp.add_url_rule(rule, endpoint, f, **options)
        bp.add_url_rule(_LANG_PREFIX + rule, endpoint, f, **options)
        return f

    return decorator


@bp.url_value_preprocessor
def _pull_lang_prefix(endpoint, values):
    if not values:
        return
    g.url_locale = values.pop("lang_prefix", None)
    if endpoint == "public.legal":
        g.url_locale = values.get("lang")


@bp.url_defaults
def _inject_lang_prefix(endpoint, values):
    if "lang_prefix" in values:
        # Explicit None means "give me the default-locale URL" (hreflang and
        # sitemap builders); pop it so it can't leak as a query arg.
        if values["lang_prefix"] is None:
            values.pop("lang_prefix")
        return
    locale = g.get("locale", DEFAULT_LOCALE)
    if locale != DEFAULT_LOCALE and current_app.url_map.is_endpoint_expecting(
        endpoint, "lang_prefix"
    ):
        values["lang_prefix"] = locale


_contact_logger = None


def _get_contact_logger():
    global _contact_logger
    if _contact_logger is None:
        _contact_logger = build_contact_logger()
    return _contact_logger


@bp.after_request
def _remember_locale_for_backstage(response):
    if (
        is_logged_in()
        and is_localized_request()
        and session.get("lang") != g.get("locale")
    ):
        session["lang"] = g.get("locale")
    return response


@bp.before_request
def _note_pending_flashes():
    # Rendering pops flashes from the session, so by after_request they are
    # gone; remember whether this response will carry any.
    g.had_flashes = "_flashes" in session


@bp.after_request
def _public_cache_headers(response):
    if request.endpoint != "public.calendar_view" or response.status_code != 200:
        return response
    if is_logged_in():
        return response
    # The URL decides the language; the cookie still decides the header
    # (logged in or not), and pending flashes are in it too.
    if g.get("had_flashes") or session.get("_flashes"):
        return response
    response.vary.update(("Cookie", "Accept-Encoding"))
    response.headers["Cache-Control"] = "public, max-age=300"
    response.add_etag()
    return response.make_conditional(request)


def _group_events_by_date(events):
    # Festivals (events with an end_date after their start) appear under every
    # day they run, not just the opening one.
    grouped_events = defaultdict(list)
    for event in events:
        start = event.date.date()
        last = event.end_date if event.end_date and event.end_date > start else start
        # The form and the queue refuse longer spans; this covers older rows.
        last = min(last, start + timedelta(days=MAX_EVENT_DAYS))
        day = start
        while day <= last:
            grouped_events[day].append(event)
            day += timedelta(days=1)
    return grouped_events


@bp.app_context_processor
def _inject_today_local():
    # _partials/event_cards.html needs today's date to drop past days and to
    # stamp the current one. Event.date is a wall-clock Swiss time, so this is
    # the local date, matching the `upcoming_filter()` filters —
    # injected here so the partial can never be included without it.
    return {"today_local": datetime.now().date()}


@localized_route("/")
def calendar_view():
    now = datetime.now()

    months = []
    for i in range(3):
        month_date = now + relativedelta(months=i)
        months.append((month_date.year, month_date.month))

    start_date = datetime(months[0][0], months[0][1], 1)
    end_month = months[-1]
    last_day = calendar.monthrange(end_month[0], end_month[1])[1]
    end_date = datetime(end_month[0], end_month[1], last_day, 23, 59, 59)

    events = (
        Event.query.options(joinedload(Event.venue))
        .filter(
            Event.date <= end_date,
            or_(Event.date >= start_date, Event.end_date >= start_date.date()),
        )
        .order_by(Event.date.asc())
        .all()
    )

    # The filter panel's canton labels, in the page's language. LI isn't a canton but has venues on the calendar.
    canton_names = {code: _(name) for code, name in CANTONS.items()}
    canton_names["LI"] = _("Liechtenstein")
    return render_template(
        "calendar.html",
        grouped_events=_group_events_by_date(events),
        canton_names=canton_names,
    )


@localized_route("/about", methods=["GET", "POST"])
# Sending email on a public POST is generally a bad idea, so we ratelimit rather aggressively
@limiter.limit("5 per hour", methods=["POST"])
def about():
    form = CollaboratorRequestForm()
    if form.validate_on_submit():
        name = form.name.data.strip()
        sender_email = form.email.data.strip()
        message = form.message.data.strip()
        honeypot_filled = bool((form.website.data or "").strip())
        single_line_message = message.replace("\n", " \\n ")
        logger = _get_contact_logger()
        if honeypot_filled:
            logger.info(
                "honeypot name=%r email=%r message=%r",
                name,
                sender_email,
                single_line_message,
            )
        else:
            try:
                send_contact_email(name, sender_email, message)
            except Exception:
                logger.exception(
                    "send_failed name=%r email=%r message=%r",
                    name,
                    sender_email,
                    single_line_message,
                )
                current_app.logger.exception("Failed to send collaborator email")
                flash(
                    _(
                        "Your message could not be sent — please write to us directly at info@diytracker.ch."
                    )
                )
                return redirect(url_for("public.about"))
            logger.info(
                "sent name=%r email=%r message=%r",
                name,
                sender_email,
                single_line_message,
            )
        flash(_("Thanks! We will get back to you as soon as possible."))
        return redirect(url_for("public.about"))
    return render_template("about.html", form=form)


_help_logger = None


def _get_help_logger():
    global _help_logger
    if _help_logger is None:
        _help_logger = build_logger("help", "help_answers.log")
    return _help_logger


@localized_route("/contribute/", methods=["GET", "POST"])
# Same reasoning as /about: a public POST that sends mail. A little looser,
# since one person may answer several small questions in a row.
@limiter.limit("10 per hour", methods=["POST"])
def contribute():
    form = HelpAnswerForm()
    if form.validate_on_submit():
        task = form.task.data
        honeypot_filled = bool((form.website.data or "").strip())
        logger = _get_help_logger()
        if honeypot_filled:
            logger.info("honeypot task=%r answer=%r", task, form.answer.data[:200])
        else:
            with unit_of_work():
                row = help_tasks.record_answer(
                    task,
                    form.answer.data,
                    item=form.item.data,
                    link=form.link.data,
                    name=form.name.data,
                    email=form.email.data,
                    locale=g.get("locale", DEFAULT_LOCALE),
                )
            # Stored first, so a mail failure loses nothing: the answer is
            # on /admin/help either way.
            try:
                help_tasks.send_answer_email(
                    row, admin_url=url_for("admin.help_answers", _external=True)
                )
            except Exception:
                logger.exception("send_failed id=%s task=%r", row.id, task)
            else:
                logger.info("sent id=%s task=%r", row.id, task)
        flash(_("Thank you! Your answer has reached us."))
        return redirect(url_for("public.contribute", _anchor=task))
    failed = form if request.method == "POST" else None
    return render_template(
        "contribute.html",
        tasks=help_tasks.TASKS,
        task_titles=help_tasks.TASK_TITLES,
        lists=help_tasks.task_lists(),
        list_limit=help_tasks.LIST_LIMIT,
        failed=failed,
        canton_names={code: _(name) for code, name in CANTONS.items()},
    )


@localized_route("/calendars/")
def calendars():
    return render_template("calendars.html", groups=calendars_by_country())


@localized_route("/help")
def help_page():
    return render_template("help.html")


# The documents themselves live in templates/legal/, one file per locale.
@bp.route("/<lang>/<any(impressum, agb, datenschutz):doc>")
def legal(lang, doc):
    validate_lang(lang)
    return render_template("legal.html", doc=doc)


@bp.route("/accessibility/<token>", methods=["GET", "POST"])
def accessibility_form(token):
    venue = Venue.query.filter_by(accessibility_token=token).first_or_404()
    info = venue.accessibility
    if info is None:
        info = VenueAccessibility(venue_id=venue.id)
    form = AccessibilityForm(obj=info)
    if form.validate_on_submit():
        with unit_of_work():
            form.populate_obj(info)
            info.venue_id = venue.id
            info.updated_at = utcnow()
            # From here on these are the venue's own answers, not ours.
            info.source_url = info.source_checked = None
            db.session.add(info)
        flash(_("Accessibility info saved — thank you!"))
        return redirect(url_for("public.accessibility_form", token=token))
    return render_template("accessibility_form.html", form=form, venue=venue, info=info)


@bp.route("/venues/<int:venue_id>/accessibility")
def venue_accessibility(venue_id):
    venue = Venue.query.get_or_404(venue_id)
    return render_template(
        "venue_accessibility.html", venue=venue, info=venue.accessibility
    )


def _redirect_or_404(kind, endpoint, id_arg, old_id):
    """301 to the page that replaced a merged or deleted one (same locale:
    url_defaults re-adds the prefix), else 404.
    """
    new_id = lookup_redirect(kind, old_id)
    if new_id is None:
        abort(404)
    return redirect(url_for(endpoint, **{id_arg: new_id}), code=301)


@localized_route("/events/<int:event_id>/")
def event_page(event_id):
    event = Event.query.options(joinedload(Event.venue)).filter_by(id=event_id).first()
    if event is None:
        return _redirect_or_404("event", "public.event_page", "event_id", event_id)
    # Past events stay live (they hold rankings for band/venue queries) but
    # get a visible notice plus pointers to what's coming up instead.
    more_at_venue = []
    if event.is_past:
        more_at_venue = (
            Event.query.filter(Event.venue_id == event.venue_id, upcoming_filter())
            .order_by(Event.date.asc())
            .limit(5)
            .all()
        )
    canton_name = CANTONS.get(resolve_canton(event.venue.canton, event.venue.city))
    canton_slug = slugify(canton_name) if canton_name else None
    if canton_slug not in known_canton_directory():
        canton_slug = canton_name = None
    # Parent-genre links, limited to genres that have a landing page.
    known_genres = known_genre_directory()
    genre_links = [
        (slugify(name), name)
        for name in event.parent_genre_names
        if slugify(name) in known_genres
    ]
    return render_template(
        "event_page.html",
        event=event,
        act_links=act_links(event),
        event_ld=event_json_ld(event),
        more_at_venue=more_at_venue,
        canton_slug=canton_slug,
        canton_name=canton_name,
        city_page=city_page_for(event.venue),
        genre_links=genre_links,
    )


@localized_route("/map")
def venue_map():
    # Same horizon as the calendar: now through three months out.
    now = datetime.now()
    upcoming_counts = dict(
        db.session.query(Event.venue_id, db.func.count(Event.id))
        .filter(upcoming_filter(now), Event.date <= now + relativedelta(months=3))
        .group_by(Event.venue_id)
        .all()
    )

    venues = (
        Venue.query.options(joinedload(Venue.profile))
        .filter(
            Venue.coords.isnot(None),
            Venue.coords != "",
        )
        .order_by(Venue.name.asc())
        .all()
    )

    markers = []
    for venue in venues:
        parsed = parse_swiss_coords(venue.coords)
        # Closed and moved venues are off the map, unless a show says otherwise.
        if parsed is None or (is_gone(venue) and venue.id not in upcoming_counts):
            continue
        lat, lon = parsed
        markers.append(
            {
                "id": venue.id,
                "name": venue.name,
                "lat": lat,
                "lon": lon,
                "address": venue.address or "",
                "city": venue.city,
                "plz": venue.plz or "",
                "upcoming": upcoming_counts.get(venue.id, 0),
            }
        )

    return render_template("map.html", markers=markers)


@localized_route("/venues/")
def venues_index():
    """Every venue with a show, filterable by canton and parent genre, the
    same way as /bands/.
    """
    venues = venue_directory()
    known_cantons = known_canton_directory()
    known_genres = known_genre_directory()
    canton_slug = request.args.get("canton") or None
    genre_slug = request.args.get("genre") or None
    if canton_slug and canton_slug not in known_cantons:
        abort(404)
    if genre_slug and genre_slug not in known_genres:
        abort(404)

    # Choices: only cantons and genres at least one listed venue has.
    cantons = sorted(
        (slug, known_cantons[slug]["name"])
        for slug in {venue["canton"] for venue in venues}
        if slug in known_cantons
    )
    genre_counts = Counter(slug for venue in venues for slug in venue["genre_slugs"])
    genres = sorted(
        (
            (slug, known_genres[slug]["name"])
            for slug in genre_counts
            if slug in known_genres
        ),
        key=lambda pair: (-genre_counts[pair[0]], pair[1]),
    )

    shown = [
        venue
        for venue in venues
        if (not canton_slug or venue["canton"] == canton_slug)
        and (not genre_slug or genre_slug in venue["genre_slugs"])
    ]
    page_title = _("DIY & punk venues in Switzerland")
    page_description = _(
        "%(num)d venues for DIY, punk and underground concerts, %(upcoming)d of "
        "them with shows coming up — dates, genres and addresses.",
        num=len(venues),
        upcoming=sum(1 for venue in venues if venue["upcoming"]),
    )
    return render_template(
        "venues_index.html",
        venue_types=venue_profiles.VENUE_TYPES,
        active=[venue for venue in shown if venue["upcoming"]],
        quiet=[v for v in shown if not v["upcoming"] and not v["gone"]],
        gone=[venue for venue in shown if venue["gone"]],
        shown=len(shown),
        total=len(venues),
        cantons=cantons,
        genres=genres,
        canton_slug=canton_slug,
        genre_slug=genre_slug,
        page_title=page_title,
        page_description=page_description,
        venues_ld={
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": page_title,
            "description": page_description,
            "url": canonical_url(),
            "mainEntity": {
                "@type": "ItemList",
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": i,
                        "url": canonical_url(
                            url_for("public.venue_page", venue_id=venue["id"])
                        ),
                        "name": venue["name"],
                    }
                    for i, venue in enumerate(venues, start=1)
                ],
            },
        },
    )


@localized_route("/venues/<int:venue_id>/")
def venue_page(venue_id):
    venue = db.session.get(Venue, venue_id)
    if venue is None:
        return _redirect_or_404("venue", "public.venue_page", "venue_id", venue_id)
    events = (
        Event.query.filter(Event.venue_id == venue.id).order_by(Event.date.asc()).all()
    )
    upcoming = [event for event in events if not event.is_past]
    # A cancelled or postponed show did not happen here that day.
    past = [
        event
        for event in reversed(events)
        if event.is_past and event.status == "scheduled"
    ]
    canton_name = CANTONS.get(resolve_canton(venue.canton, venue.city))
    city_page = city_page_for(venue)
    place = f"{venue.plz} {venue.city}".strip()
    if venue.canton:
        place += f", {venue.canton}"
    if upcoming:
        page_description = _(
            "%(venue)s, %(place)s — upcoming shows: %(num)d, next on %(date)s. "
            "Dates, line-ups, flyers and accessibility info.",
            venue=venue.name,
            place=place,
            num=len(upcoming),
            date=upcoming[0].date.strftime("%d.%m.%Y"),
        )
    elif past:
        page_description = _(
            "%(venue)s, %(place)s — past shows: %(num)d. Dates, line-ups and "
            "flyers of DIY, punk and underground concerts.",
            venue=venue.name,
            place=place,
            num=len(past),
        )
    else:
        page_description = f"{venue.name} — {place}"
    coords = parse_swiss_coords(venue.coords)
    profile = venue.profile
    return render_template(
        "venue_page.html",
        venue=venue,
        profile=profile,
        options=venue_profiles.OPTIONS,
        gone=is_gone(venue),
        links=[
            (band_service.platform_of(url) or _("Website"), url)
            for field in venue_profiles.LINKS
            if (url := getattr(profile, field, None)) and is_safe_link(url)
        ],
        og_image=(
            canonical_url("/" + profile.image.lstrip("/"))
            if profile and profile.image
            else None
        ),
        events=upcoming,
        past_by_year=[
            (year, list(shows))
            for year, shows in groupby(past, key=lambda event: event.date.year)
        ],
        genres=venue_genres([*upcoming, *past])[:TOP_GENRES],
        bands=venue_local_bands([event.id for event in past]),
        flyers=band_service.flyer_wall([event.id for event in [*upcoming, *past]]),
        nearby=nearby_venues(venue),
        city_page=city_page,
        canton_name=canton_name,
        canton_slug=slugify(canton_name) if canton_name else None,
        page_description=page_description,
        coords=coords,
        venue_ld=venue_json_ld(venue, coords, upcoming),
    )


@localized_route("/<canton_slug:canton_slug>/")
def canton_page(canton_slug):
    # The canton_slug converter excludes reserved segments at routing time
    # (so /logout etc. keep their behavior), and static rules take
    # precedence anyway; unknown-but-valid slugs 404 here. A canton with
    # venues but nothing coming up still resolves: its URL keeps its ranking
    # through a quiet month, and the page lists the venues.
    # Cities with a page of their own share the URL space; a canton's name
    # always means the canton (services/cities.py leaves those cities out).
    info = known_canton_directory().get(canton_slug)
    if info is None:
        city = city_directory().get(canton_slug)
        if city is None:
            abort(404)
        return _render_city_page(canton_slug, city)
    events = (
        Event.query.options(joinedload(Event.venue))
        .filter(Event.venue_id.in_(info["venue_ids"]), upcoming_filter())
        .order_by(Event.date.asc())
        .all()
    )
    venues = (
        Venue.query.filter(Venue.id.in_(info["venue_ids"]))
        .order_by(Venue.name.asc())
        .all()
    )
    # Built once and used for both the <title>/<meta> pair and the JSON-LD, so
    # the two can't drift apart.
    page_title = _(
        "DIY & punk concerts %(in_canton)s", in_canton=canton_in(info["name"])
    )
    if events:
        page_description = _(
            "%(num)d upcoming DIY, punk and underground shows %(in_canton)s — "
            "dates, venues, prices and accessibility info.",
            num=len(events),
            in_canton=canton_in(info["name"]),
        )
    else:
        page_description = _(
            "DIY, punk and underground venues %(in_canton)s — no shows "
            "announced right now; new dates are added as they come in.",
            in_canton=canton_in(info["name"]),
        )
    return render_template(
        "canton.html",
        canton=info["name"],
        canton_slug=canton_slug,
        cities=cities_in_canton(info["code"]),
        events=events,
        venues=venues,
        grouped_events=_group_events_by_date(events),
        page_title=page_title,
        page_description=page_description,
        intro_text=get_page_text("canton", canton_slug),
        canton_ld=collection_json_ld(
            page_title,
            page_description,
            canonical_url(),
            events,
        ),
    )


def _render_city_page(slug, info):
    in_city = city_in(info["name"])
    events = (
        Event.query.options(joinedload(Event.venue))
        .filter(Event.venue_id.in_(info["venue_ids"]))
        .order_by(Event.date.asc())
        .all()
    )
    upcoming = [event for event in events if not event.is_past]
    past = [
        event
        for event in reversed(events)
        if event.is_past and event.status == "scheduled"
    ]
    shows_per_venue = Counter(event.venue_id for event in events)
    venues = (
        Venue.query.filter(
            Venue.id.in_(shows_per_venue), Venue.name != PLACEHOLDER_VENUE_NAME
        )
        .order_by(Venue.name.asc())
        .all()
    )
    # The canton page's wording: city_in() and canton_in() give the same kind of
    # phrase, so the translations are shared.
    page_title = _("DIY & punk concerts %(in_canton)s", in_canton=in_city)
    if upcoming:
        page_description = _(
            "%(num)d upcoming DIY, punk and underground shows %(in_canton)s — "
            "dates, venues, prices and accessibility info.",
            num=len(upcoming),
            in_canton=in_city,
        )
    else:
        page_description = _(
            "DIY, punk and underground shows %(in_city)s: %(venues)d venues and "
            "%(num)d past shows. New dates are added as they come in.",
            in_city=in_city,
            venues=len(venues),
            num=len(past),
        )
    canton_name = CANTONS.get(info["code"])
    return render_template(
        "city.html",
        city=info["name"],
        city_slug=slug,
        canton_name=canton_name,
        canton_slug=slugify(canton_name) if canton_name else None,
        grouped_events=_group_events_by_date(upcoming),
        past_events=past[:CITY_PAST_SHOWS],
        venues=venues,
        shows_per_venue=shows_per_venue,
        page_title=page_title,
        page_description=page_description,
        city_ld=collection_json_ld(
            page_title, page_description, canonical_url(), upcoming
        ),
    )


@localized_route("/genre/<genre_slug>/")
def genre_page(genre_slug):
    # Genres with a show in the last two years or coming up resolve, so a
    # quiet genre keeps its URL; the directory maps slugs to canonical parent
    # genre names ("Other" excluded).
    info = known_genre_directory().get(genre_slug)
    if info is None:
        # A parent genre renamed in the admin keeps its old address alive.
        new_slug = genre_slug_redirect(genre_slug)
        if new_slug:
            return redirect(url_for("public.genre_page", genre_slug=new_slug), code=301)
        if genre_slug in RETIRED_SLUGS:
            return redirect(url_for("public.calendar_view"), code=301)
        abort(404)
    events = (
        Event.query.options(joinedload(Event.venue))
        .filter(
            parent_filter(info["name"]),
            upcoming_filter(),
        )
        .order_by(Event.date.asc())
        .all()
    )
    venues = (
        Venue.query.filter(Venue.id.in_(info["venue_ids"]))
        .order_by(Venue.name.asc())
        .all()
    )
    known_cantons = known_canton_directory()
    cantons = sorted(
        (slug, known_cantons[slug]["name"])
        for slug in info["canton_slugs"]
        if slug in known_cantons
    )
    page_title = _("%(genre)s concerts in Switzerland", genre=info["name"])
    if events:
        page_description = _(
            "%(num)d upcoming %(genre)s shows in Switzerland — dates, "
            "venues, prices and accessibility info.",
            num=len(events),
            genre=info["name"],
        )
    else:
        page_description = _(
            "%(genre)s venues in Switzerland — no shows announced right now; "
            "new dates are added as they come in.",
            genre=info["name"],
        )
    return render_template(
        "genre.html",
        genre=info["name"],
        genre_slug=genre_slug,
        events=events,
        venues=venues,
        cantons=cantons,
        grouped_events=_group_events_by_date(events),
        page_title=page_title,
        page_description=page_description,
        intro_text=get_page_text("genre", genre_slug),
        genre_ld=collection_json_ld(
            page_title,
            page_description,
            canonical_url(),
            events,
        ),
    )


@localized_route("/bands/")
def bands_index():
    """Every local band with a page, filterable by canton (where it plays)
    and parent genre. Filters are plain query links so the page works
    without JS; canonical_url() drops the query, so filtered views point
    their canonical at /bands/.
    """
    bands = band_service.band_directory()
    known_cantons = known_canton_directory()
    known_genres = known_genre_directory()
    canton_slug = request.args.get("canton") or None
    genre_slug = request.args.get("genre") or None
    # An unknown filter is a 404, like the .ics feed: a shared link that
    # silently showed every band would look like a broken filter.
    if canton_slug and canton_slug not in known_cantons:
        abort(404)
    if genre_slug and genre_slug not in known_genres:
        abort(404)

    # Choices: only cantons and genres at least one band has.
    canton_counts = Counter(c for band in bands for c in band["cantons"])
    genre_counts = Counter(g_slug for band in bands for g_slug, _n in band["genres"])
    cantons = sorted(
        (slug, known_cantons[slug]["name"])
        for slug in canton_counts
        if slug in known_cantons
    )
    genres = sorted(
        ((slug, known_genres[slug]["name"]) for slug in genre_counts),
        key=lambda pair: (-genre_counts[pair[0]], pair[1]),
    )

    shown = [
        band
        for band in bands
        if (not canton_slug or canton_slug in band["cantons"])
        and (not genre_slug or genre_slug in dict(band["genres"]))
    ]
    with_shows = sum(1 for band in bands if band["upcoming"])
    page_title = _("Local DIY & punk bands from Switzerland")
    page_description = _(
        "%(num)d local bands from the DIY, punk and underground scene, "
        "%(upcoming)d of them with shows coming up — dates, venues and links.",
        num=len(bands),
        upcoming=with_shows,
    )
    return render_template(
        "bands.html",
        bands=shown,
        total=len(bands),
        cantons=cantons,
        genres=genres,
        canton_slug=canton_slug,
        genre_slug=genre_slug,
        page_title=page_title,
        page_description=page_description,
        bands_ld={
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": page_title,
            "description": page_description,
            "url": canonical_url(),
            "mainEntity": {
                "@type": "ItemList",
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": i,
                        "url": canonical_url(
                            url_for("public.band_page", act_slug=band["slug"])
                        ),
                        "name": band["name"],
                    }
                    for i, band in enumerate(bands, start=1)
                ],
            },
        },
    )


@localized_route("/bands/<act_slug>/")
def band_page(act_slug):
    # Local acts only (services/acts.py): a touring band from abroad, or one
    # nobody has classified yet, has no page.
    info = band_pages().get(act_slug)
    if info is None:
        # Another spelling of a band with a page: send it to the band's URL.
        target = canonical_slug(act_slug)
        if target != act_slug and target in band_pages():
            return redirect(url_for("public.band_page", act_slug=target), code=301)
        abort(404)
    events = (
        Event.query.options(joinedload(Event.venue))
        .filter(Event.id.in_(info["event_ids"]))
        .order_by(Event.date.asc())
        .all()
    )
    upcoming_ids = set(info["upcoming_ids"])
    upcoming = [event for event in events if event.id in upcoming_ids]
    past = [event for event in reversed(events) if event.id not in upcoming_ids]
    venues = (
        Venue.query.filter(Venue.id.in_(info["venue_ids"]))
        .order_by(Venue.name.asc())
        .all()
    )
    genre_counts = Counter(
        name for event in [*upcoming, *past] for name in event.parent_genre_names
    )
    known_genres = known_genre_directory()
    genres = [
        (slugify(name), name)
        for name, _count in genre_counts.most_common()
        if slugify(name) in known_genres
    ][:4]

    name = info["name"]
    page_title = _("%(band)s — concerts and dates", band=name)
    if upcoming:
        nxt = upcoming[0]
        page_description = _(
            "Next show: %(date)s at %(venue)s, %(city)s. %(num)d shows listed — "
            "dates, venues and tickets.",
            date=nxt.date.strftime("%d.%m.%Y"),
            venue=nxt.venue.name,
            city=nxt.venue.city,
            num=len(info["event_ids"]),
        )
    else:
        page_description = _(
            "%(num)d past shows by %(band)s — dates, venues and line-ups.",
            num=len(past),
            band=name,
        )
    act = band_service.act_for(act_slug)
    profile = band_service.profile_for(act)
    zone = band_service.zone_context(name, info["place"], profile)
    if profile and profile.bio:
        page_description = profile.bio[:155].strip()
    og_source = profile and (profile.header_image or profile.logo)
    user = current_user() if is_logged_in() else None
    return render_template(
        "band_page.html",
        band=info,
        band_slug=act_slug,
        name=name,
        place=info["place"],
        zone=zone,
        next_show=upcoming[0] if upcoming else None,
        edit_url=(
            url_for("band.edit", slug=act_slug)
            if band_service.can_edit(user, act)
            else None
        ),
        grouped_events=_group_events_by_date(upcoming),
        past_events=past,
        venues=venues,
        genres=genres,
        flyers=(
            band_service.flyer_wall(info["event_ids"])
            if profile is None or profile.show_flyer_wall
            else []
        ),
        show_calendar_feed=profile is None or profile.show_calendar_feed,
        og_image=canonical_url("/" + og_source.lstrip("/")) if og_source else None,
        page_title=page_title,
        page_description=page_description,
        band_ld=band_json_ld(name, info["place"], canonical_url(), upcoming),
        # Overrides the app-wide context processor: the site's seasonal
        # decoration shows only on bands that opted in from the editor.
        seasonal_theme=(
            seasonal.seasonal_theme() if zone["theme"]["seasonal"] else None
        ),
    )


@localized_route("/label/<label_slug>/")
def label_page(label_slug):
    # Label pages stay live even with no upcoming events (unlike genre
    # pages): promoters share the URL before their first show is posted.
    label = Label.query.filter_by(slug=label_slug).first_or_404()
    events = (
        Event.query.options(joinedload(Event.venue))
        .filter(Event.label_id == label.id, upcoming_filter())
        .order_by(Event.date.asc())
        .all()
    )
    # Label names are proper nouns, identical across locales — not wrapped in _().
    page_description = _(
        "Upcoming shows by %(label)s — dates, venues, prices and accessibility info.",
        label=label.name,
    )
    return render_template(
        "label_page.html",
        label=label,
        grouped_events=_group_events_by_date(events),
        page_title=label.name,
        page_description=page_description,
        label_ld=collection_json_ld(
            label.name,
            page_description,
            canonical_url(),
            events,
        ),
    )


# --- Calendar export --------------------------------------------------------

# A subscription is long-lived, so it looks further ahead than the calendar
# page's fixed three months.
ICS_HORIZON_MONTHS = 6


def _ics_response(body, filename=None):
    # mimetype only — Flask appends the charset itself, and passing it here
    # too produces a doubled "charset=utf-8; charset=utf-8".
    response = Response(body, mimetype="text/calendar")
    if filename:
        response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.headers["Cache-Control"] = "public, max-age=3600"
    return response


def _ics_feed_cache_key():
    # Locale AND filters. A feed looks locale-free but isn't: the calendar
    # description goes through _(), and the per-event URLs are built with
    # url_for(), which _inject_lang_prefix() prefixes from g.locale. Keying on
    # the filters alone meant the first requester's language was frozen into
    # the cache — one French fetch and every later subscriber, in any
    # language, got "Concerts DIY..." and /fr/events/<id>/ links.
    args = request.args
    parts = [
        args.get(name, "")
        for name in ("canton", "city", "genre", "label", "band", "venue")
    ]
    # And today's date, so a cached feed never outlives midnight with
    # yesterday's events still in it.
    today = datetime.now().date().isoformat()
    locale = getattr(g, "locale", DEFAULT_LOCALE)
    return f"calendar_ics:{today}:{locale}:" + ":".join(parts)


@bp.route("/calendar.ics")
@cache.cached(make_cache_key=_ics_feed_cache_key)
def calendar_ics():
    """Subscribable feed of upcoming shows, optionally filtered.

    ?canton=, ?city=, ?genre=, ?label= and ?band= take slugs and resolve
    through the same directories the landing pages use; ?venue= takes the
    venue's ID. An unknown value 404s rather than silently returning the
    unfiltered feed, so a shared subscription URL can never quietly widen into
    everything.
    """
    now = datetime.now()
    # upcoming_filter(), not Event.date >= now: a festival that has already
    # started must stay in subscribed calendars until it ends.
    query = Event.query.options(joinedload(Event.venue)).filter(
        upcoming_filter(now),
        Event.date <= now + relativedelta(months=ICS_HORIZON_MONTHS),
    )
    name_parts = []

    canton_slug = request.args.get("canton")
    if canton_slug:
        info = known_canton_directory().get(canton_slug)
        if info is None:
            abort(404)
        query = query.filter(Event.venue_id.in_(info["venue_ids"]))
        name_parts.append(info["name"])

    city_slug = request.args.get("city")
    if city_slug:
        info = city_directory().get(city_slug)
        if info is None:
            abort(404)
        query = query.filter(Event.venue_id.in_(info["venue_ids"]))
        name_parts.append(info["name"])

    genre_slug = request.args.get("genre")
    if genre_slug:
        info = known_genre_directory().get(genre_slug)
        if info is None:
            abort(404)
        query = query.filter(parent_filter(info["name"]))
        name_parts.append(info["name"])

    label_slug = request.args.get("label")
    if label_slug:
        label = Label.query.filter_by(slug=label_slug).first_or_404()
        query = query.filter(Event.label_id == label.id)
        name_parts.append(label.name)

    band_slug = request.args.get("band")
    if band_slug:
        info = band_pages().get(band_slug)
        if info is None:
            abort(404)
        query = query.filter(Event.id.in_(info["event_ids"]))
        name_parts.append(info["name"])

    venue_arg = request.args.get("venue")
    if venue_arg:
        venue_id = request.args.get("venue", type=int)
        if venue_id is None:
            abort(404)
        venue = db.session.get(Venue, venue_id)
        if venue is None:
            # Merged into another venue: answer with that one's shows instead
            # of a redirect, which some calendar apps don't follow.
            venue = db.session.get(Venue, lookup_redirect("venue", venue_id) or 0)
        if venue is None:
            abort(404)
        query = query.filter(Event.venue_id == venue.id)
        name_parts.append(venue.name)

    events = query.order_by(Event.date.asc()).all()
    name = "diytracker.ch"
    if name_parts:
        name += " · " + " · ".join(name_parts)
    body = build_calendar(
        events,
        name,
        _("DIY, punk and underground concerts in Switzerland."),
    )
    return _ics_response(body)


@bp.route("/events/<int:event_id>.ics")
def event_ics(event_id):
    event = (
        Event.query.options(joinedload(Event.venue))
        .filter_by(id=event_id)
        .first_or_404()
    )
    body = build_calendar(
        [event], event.name or event.acts or "diytracker.ch", description=None
    )
    filename = (slugify(event.name or event.acts or "event") or "event") + ".ics"
    return _ics_response(body, filename=filename)


# --- Search -----------------------------------------------------------------


@localized_route("/search")
# Every query is an uncached LIKE scan across events and venues; the limit is
# generous for a human typing and cheap insurance against a scripted sweep.
@limiter.limit("60 per hour")
def search():
    # Deliberately not cached: the query space is unbounded and the cache is
    # on disk, so caching results would fill it with single-use entries.
    raw_query = request.args.get("q", "")
    query = normalise_query(raw_query)
    include_past = request.args.get("past") == "1"
    events = search_events(query, include_past=include_past) if query else []
    venues = search_venues(query) if query else []
    return render_template(
        "search.html",
        query=query,
        include_past=include_past,
        events=events,
        venues=venues,
        grouped_events=_group_events_by_date(events),
    )


@localized_route("/archive/")
def archive_index():
    # Not to be confused with /events/archive/, the scrape-detection
    # honeypot below — this is the real, visible archive.
    return render_template(
        "archive_index.html", directory=archive_directory(), datetime=datetime
    )


@localized_route("/archive/<int:year>/<int:month>/")
def archive_month(year, month):
    months = dict(archive_directory().get(year, []))
    if month not in months:
        abort(404)
    prev_month, next_month = adjacent_months(year, month)
    return render_template(
        "archive_month.html",
        year=year,
        month=month,
        month_date=datetime(year, month, 1),
        grouped_events=archive_month_events(year, month),
        event_count=months[month],
        prev_month=prev_month,
        next_month=next_month,
        datetime=datetime,
    )


def _sitemap_entries(endpoint, changefreq, lastmod=None, **view_args):
    """One sitemap entry per locale variant of a localized page, all sharing
    the same alternate set. Locales are passed explicitly so the (cached)
    sitemap never inherits the requester's locale.
    """
    paths = localized_paths(endpoint, view_args)
    alternates = hreflang_entries(endpoint, view_args)
    return [
        {
            "loc": canonical_url(paths[loc]),
            "changefreq": changefreq,
            "lastmod": lastmod,
            "alternates": alternates,
        }
        for loc in SUPPORTED_LOCALES
    ]


def _sitemap_cache_key():
    # Dated: the sitemap lists upcoming events, and must not keep yesterday's.
    return f"sitemap:{datetime.now().date().isoformat()}"


@bp.route("/sitemap.xml")
@cache.cached(make_cache_key=_sitemap_cache_key)
def sitemap():
    # Localized pages appear once per locale, each carrying the full
    # hreflang alternate set.
    pages = []
    pages += _sitemap_entries("public.calendar_view", "daily")
    pages += _sitemap_entries("public.about", "monthly")
    pages += _sitemap_entries("public.help_page", "monthly")
    pages += _sitemap_entries("public.venue_map", "weekly")
    pages += _sitemap_entries("public.venues_index", "daily")
    pages += _sitemap_entries("public.calendars", "monthly")
    pages += _sitemap_entries("public.contribute", "weekly")
    for doc in ("impressum", "agb", "datenschutz"):
        pages += _sitemap_entries("public.legal", "yearly", doc=doc)

    for slug in sorted(known_canton_directory()):
        pages += _sitemap_entries("public.canton_page", "daily", canton_slug=slug)

    for slug in sorted(city_directory()):
        pages += _sitemap_entries("public.canton_page", "daily", canton_slug=slug)

    for slug in sorted(known_genre_directory()):
        pages += _sitemap_entries("public.genre_page", "daily", genre_slug=slug)

    for label in Label.query.order_by(Label.slug.asc()).all():
        pages += _sitemap_entries(
            "public.label_page",
            "daily",
            label.updated_at.date().isoformat() if label.updated_at else None,
            label_slug=label.slug,
        )

    pages += _sitemap_entries("public.bands_index", "daily")
    for slug, info in sorted(band_pages().items()):
        pages += _sitemap_entries(
            "public.band_page",
            "weekly",
            info["lastmod"].date().isoformat() if info.get("lastmod") else None,
            act_slug=slug,
        )

    # Archive pages follow the same two-year sitemap horizon as past events
    # below; older months stay reachable through the archive index.
    horizon = datetime.now() - relativedelta(years=2)
    pages += _sitemap_entries("public.archive_index", "monthly")
    for year, month_counts in archive_directory().items():
        for month, _count in month_counts:
            if datetime(year, month, 1) + relativedelta(months=1) < horizon:
                continue
            pages += _sitemap_entries(
                "public.archive_month", "monthly", year=year, month=month
            )

    # Past events stay listed for two years — they keep ranking for band and
    # venue queries — then age out of the sitemap (the pages themselves stay).
    events = Event.query.filter(Event.date >= horizon).order_by(Event.date.asc()).all()
    for event in events:
        pages += _sitemap_entries(
            "public.event_page",
            "weekly",
            event.updated_at.date().isoformat() if event.updated_at else None,
            event_id=event.id,
        )

    # A venue's page lists its shows, so a changed show changes the page.
    shows_updated = dict(
        db.session.query(Event.venue_id, db.func.max(Event.updated_at)).group_by(
            Event.venue_id
        )
    )
    accessibility = {
        row.venue_id: row.updated_at
        for row in db.session.query(
            VenueAccessibility.venue_id, VenueAccessibility.updated_at
        )
    }
    profiles = dict(db.session.query(VenueProfile.venue_id, VenueProfile.updated_at))
    venues = Venue.query.order_by(Venue.id.asc()).all()
    for venue in venues:
        lastmod_candidates = [
            venue.updated_at,
            accessibility.get(venue.id),
            profiles.get(venue.id),
            shows_updated.get(venue.id),
        ]
        lastmod = max((ts for ts in lastmod_candidates if ts), default=None)
        pages += _sitemap_entries(
            "public.venue_page",
            "weekly",
            lastmod.date().isoformat() if lastmod else None,
            venue_id=venue.id,
        )
        if venue.id in accessibility:
            # Accessibility forms are not localized: single entry, no alternates.
            pages.append(
                {
                    "loc": canonical_url(
                        url_for("public.venue_accessibility", venue_id=venue.id)
                    ),
                    "changefreq": "monthly",
                    "lastmod": accessibility[venue.id].date().isoformat()
                    if accessibility[venue.id]
                    else None,
                    "alternates": [],
                }
            )

    xml = render_template("sitemap.xml", pages=pages)
    return Response(xml, mimetype="application/xml")


@bp.route("/robots.txt")
def robots():
    # The honeypot disallow doubles as bait: polite crawlers skip it,
    # scrapers that parse robots.txt for "interesting" paths walk into it.
    body = "\n".join(
        [
            # Awario's brand-monitoring crawler was the single heaviest
            # client in the July 2026 traffic audit (~17% of all requests)
            # with zero value to us. It honours robots.txt per
            # https://awario.com/bots.html — all its agent names are banned.
            "User-agent: AwarioBot",
            "User-agent: AwarioRssBot",
            "User-agent: AwarioSmartBot",
            "Disallow: /",
            "",
            "User-agent: *",
            f"Disallow: {HONEYPOT_PATH}",
            "Disallow: /admin",
            "Disallow: /login",
            # Unbounded query space: every ?q= is a distinct URL with no value
            # to an index, and the results page carries noindex to match.
            "Disallow: /search",
            "Disallow: /fr/search",
            "Disallow: /it/search",
            "Disallow: /en/search",
            # Retired language-switch redirects (now 410 Gone); harvested
            # copies of these URLs still circulate.
            "Disallow: /set-language/",
            "",
            f"Sitemap: {canonical_url(url_for('public.sitemap'))}",
            "",
        ]
    )
    return Response(body, mimetype="text/plain")


@bp.route("/llms.txt")
@cache.cached()
def llms_txt():
    # Curated Markdown index for LLM crawlers/agents (https://llmstxt.org):
    # unlike the sitemap, this lists only the site's bounded, stable
    # sections — individual events churn too fast to belong here.
    cantons = sorted(canton_directory().items(), key=lambda kv: kv[1]["name"])
    genres = sorted(genre_directory().items(), key=lambda kv: kv[1]["name"])
    cities = sorted(city_directory().items(), key=lambda kv: kv[1]["name"])
    labels = Label.query.order_by(Label.name.asc()).all()
    body = render_template(
        "llms.txt", cantons=cantons, cities=cities, genres=genres, labels=labels
    )
    return Response(body, mimetype="text/plain")


@bp.route(HONEYPOT_PATH)
def events_archive():
    # Scrape-detection honeypot (services/scrape_detection.py flags the hit
    # in its before_request hook). Render something plausible so scrapers
    # don't realise they've been spotted.
    return render_template("errors/404.html"), 200


@bp.route("/set-language/<path:_rest>")
def set_language_gone(_rest):
    # The language switcher used to go through this redirect, which stored the
    # choice in the session. It now links straight to the /fr/... pages; the
    # old URLs, still being fetched by scrapers that harvested them, get
    # nothing.
    return Response(
        "Gone. Pages exist per language: /, /fr/, /it/, /en/.\n",
        status=410,
        mimetype="text/plain",
        headers={"X-Robots-Tag": "noindex"},
    )


@bp.route("/kyuubi")
def kyuubi():
    return render_template("kyuubi.html")
