import unicodedata
from difflib import SequenceMatcher

from flask_babel import gettext
from sqlalchemy import func

from diytracker.models import Event, Scraper, Venue, VenueAccessibility, db, utcnow
from diytracker.services.audit import record
from diytracker.services.cache import bust_cache
from diytracker.services.redirects import record_redirect
from diytracker.services.transaction import after_commit
from diytracker.services.venue_profiles import merge_profiles, stored_fields
from diytracker.utils import (
    ALLOWED_VENUE_CANTONS,
    official_city_name,
    resolve_canton,
    split_leading_plz,
    squash_ws,
)

# What the queue falls back to when a scraped row names no venue. It is a
# placeholder, not a name, so resolve_existing_venue never treats two of them as
# the same place — otherwise every nameless row would silently pile into one
# bucket venue, which is worse than a duplicate because it is invisible.
PLACEHOLDER_VENUE_NAME = "Unknown venue"


class VenueOutsideSwitzerlandError(ValueError):
    """A new venue whose canton isn't a Swiss canton (or LI), or can't be
    worked out from its city. The calendar is Swiss; see
    utils.ALLOWED_VENUE_CANTONS and the CHECK constraint on Venue.canton.
    """


def outside_switzerland_message():
    """The flash shown when a new venue is refused (translated per request)."""
    return gettext(
        "The venue must be in Switzerland or Liechtenstein. Enter its canton "
        "(for example ZH or BE)."
    )


def venue_canton(canton, city):
    """The canton code a new venue is stored with, or raise
    VenueOutsideSwitzerlandError. Accepts a code or a canton name in any case and
    falls back to the city when the canton is blank.
    """
    code = resolve_canton(canton or "", city or "")
    code = code.upper() if code else code
    if code not in ALLOWED_VENUE_CANTONS:
        raise VenueOutsideSwitzerlandError(canton or city or "")
    return code


def get_or_create_venue(name, address, city, canton, plz, coords=""):
    """Find venue by (name, city, plz) or create it. Returns (venue, created).
    Does not commit — caller is responsible for the transaction.

    A new venue needs a Swiss canton (or LI): raises VenueOutsideSwitzerlandError
    otherwise, before anything is written. The nameless-row placeholder is
    the one exception; it stands for "no venue", not for a place.
    """
    raw_city = city
    name, address, plz = squash_ws(name), squash_ws(address), squash_ws(plz)
    city = official_city_name(city)
    venue = Venue.query.filter_by(name=name, city=city, plz=plz).first()
    if venue is None and raw_city != city:
        # A row not yet rewritten by `flask cleanup data` still holds the
        # spelling the source used ("Bienne"): reuse it rather than fork it.
        venue = Venue.query.filter_by(name=name, city=raw_city, plz=plz).first()
    if venue:
        return venue, False
    if name == PLACEHOLDER_VENUE_NAME:
        canton = resolve_canton(canton or "", city or "") or None
        if canton not in ALLOWED_VENUE_CANTONS:
            canton = None
    else:
        canton = venue_canton(canton, city)
    venue = Venue(
        name=name,
        address=address,
        city=city,
        canton=canton,
        plz=plz,
        coords=coords or "",
    )
    db.session.add(venue)
    db.session.flush()
    return venue, True


class VenueInUseError(ValueError):
    """The venue still has events; *count* of them, *sample* the first few."""

    def __init__(self, count, sample):
        super().__init__(f"venue still has {count} events")
        self.count = count
        self.sample = sample


def update_venue(venue, *, name, address, city, canton, plz, coords):
    """Stage an admin edit of *venue*'s details. Blank optional fields are
    stored as NULL.
    """
    venue.name = squash_ws(name)
    venue.address = squash_ws(address) or None
    venue.city = official_city_name(city)
    venue.canton = canton or None
    venue.plz = squash_ws(plz)
    venue.coords = (coords or "").strip() or None
    # Name, city and canton show on public pages and decide the canton
    # bucket, so the edit invalidates cached data like any event write.
    after_commit(bust_cache)


def fill_venue(venue, values, actor):
    """Stage *values* (address, plz, coords) for those of *venue*'s fields
    that are blank; filled ones stay. Returns what was written.
    """
    new = {
        field: squash_ws(value)
        for field, value in values.items()
        if _filled(value) and not _filled(getattr(venue, field))
    }
    if not new:
        return {}
    for field, value in new.items():
        setattr(venue, field, value)
    record(
        "venue.fill",
        "venue",
        venue.id,
        actor=actor,
        detail="; ".join(f"{field}: {value!r}" for field, value in new.items()),
    )
    after_commit(bust_cache)
    return new


def delete_venue(venue):
    """Stage deleting a venue no event uses; raises VenueInUseError if any
    still does (they have to be reassigned or deleted first).
    """
    events = Event.query.filter_by(venue_id=venue.id)
    count = events.count()
    if count:
        sample = events.order_by(Event.date.asc()).limit(3).all()
        raise VenueInUseError(count, sample)
    # The accessibility row goes with the venue: its NOT NULL FK would
    # otherwise reject the delete.
    if venue.accessibility:
        db.session.delete(venue.accessibility)
    if venue.profile:
        db.session.delete(venue.profile)
    db.session.delete(venue)
    after_commit(bust_cache)


def rotate_accessibility_link(venue):
    """Stage a new accessibility-form token; the old link stops working."""
    venue.generate_accessibility_token()
    # Only the sitemap's lastmod actually moves here (the token never reaches
    # a public page), but every venue write clearing the cache is a rule
    # worth keeping exception-free, and this runs a few times a year.
    after_commit(bust_cache)


def canonical_venue_name(name, city):
    """Return an existing venue's exact name when this is the same venue.

    Matches an existing Venue whose normalized name equals *name*'s and whose
    normalized city matches (or either city is blank), returning that venue's
    stored spelling so get_or_create_venue reuses it instead of creating a
    near-duplicate. Falls back to *name* unchanged when there's no match.
    Used for sources that don't respect existing venue names (konzibot).
    """
    if not (name or "").strip():
        return name
    target_name = normalize_name(name)
    target_city = normalize_city(city or "")
    # Only the two columns the comparison reads. Normalization can't be
    # expressed in SQL, so the scan itself stays — but ingest calls this once
    # per staged row, and hydrating every Venue (plus its relationships) to
    # look at two strings made a scrape run's cost grow with the venue table.
    for venue_name, venue_city_raw in db.session.query(Venue.name, Venue.city).all():
        if normalize_name(venue_name) != target_name:
            continue
        venue_city = normalize_city(venue_city_raw or "")
        if not target_city or not venue_city or venue_city == target_city:
            return venue_name
    return name


def resolve_existing_venue(name, city, plz="", address=""):
    """Find the venue this really is, or the near-misses a human must judge.

    Returns ``(venue, candidates)``:

    * ``(Venue, [])`` — exactly one existing venue is certainly the same place;
      safe to reuse without asking.
    * ``(None, [Venue, ...])`` — plausible matches that must not be picked
      automatically, ranked most-complete first so the caller can preselect the
      row a merge would keep.
    * ``(None, [])`` — genuinely new.

    "Certainly the same place" is: normalized names equal (so casing, diacritics
    and stray whitespace don't matter), normalized cities equal or one of them
    blank, and PLZs equal or one of them blank. That last clause is the whole
    point — scraped rows routinely carry no postal code, and matching on the
    exact ``(name, city, plz)`` tuple is what minted a second venue every time
    one arrived.

    The ambiguous rules are the same signals ``find_dedup_candidates`` uses to
    propose a merge, so the two agree on what counts as "close".
    ``PLACEHOLDER_VENUE_NAME`` is never confident against itself.
    """
    target_name = normalize_name(name)
    if not target_name:
        return None, []
    target_city = normalize_city(city or "")
    target_plz = (plz or "").strip()
    target_address = normalize_address(address)
    is_placeholder = target_name == normalize_name(PLACEHOLDER_VENUE_NAME)

    confident, ambiguous = [], []
    for venue in Venue.query.all():
        venue_name = normalize_name(venue.name)
        venue_city = normalize_city(venue.city or "")

        if venue_name == target_name:
            if is_placeholder:
                ambiguous.append(venue)  # not a name; never auto-reuse
            elif target_city and venue_city and venue_city != target_city:
                ambiguous.append(venue)  # same name, genuinely different town?
            elif target_plz and venue.plz and target_plz != (venue.plz or "").strip():
                ambiguous.append(venue)  # one of the two PLZs is wrong
            else:
                confident.append(venue)
            continue

        # Everything below needs a shared city to mean anything.
        if not target_city or venue_city != target_city:
            continue
        shorter, longer = sorted((venue_name, target_name), key=len)
        close_name = (
            len(shorter) >= MIN_CONTAINMENT_LENGTH and shorter in longer
        ) or SequenceMatcher(None, venue_name, target_name).ratio() >= (
            FUZZY_RATIO_THRESHOLD
        )
        same_address = target_address and target_address == normalize_address(
            venue.address
        )
        if close_name or same_address:
            ambiguous.append(venue)

    if len(confident) == 1:
        return confident[0], []
    # Several venues each look certain: the database already holds a duplicate
    # pair, and picking one at random would pile a third row onto it.
    candidates = confident + ambiguous
    candidates.sort(key=lambda v: (-completeness_score(v), v.id))
    return None, candidates


# ── deduplication ─────────────────────────────────────────────────────────────

# Same-city venues with different names only become merge candidates when one
# name contains the other (and the shorter isn't trivially short) or the names
# are this similar — and even then they need manual confirmation.
MIN_CONTAINMENT_LENGTH = 4
FUZZY_RATIO_THRESHOLD = 0.80

_BACKFILL_FIELDS = ("address", "city", "plz", "canton", "coords")

_CANTON_CODES = frozenset(
    [
        "ag",
        "ai",
        "ar",
        "be",
        "bl",
        "bs",
        "fr",
        "ge",
        "gl",
        "gr",
        "ju",
        "lu",
        "ne",
        "nw",
        "ow",
        "sg",
        "sh",
        "so",
        "sz",
        "tg",
        "ti",
        "ur",
        "vd",
        "vs",
        "zg",
        "zh",
    ]
)


def _fold_diacritics(text):
    """Strip accents so "Bahnhöfli"/"Bahnhofli" and "Château"/"Chateau" compare equal."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).replace(
        "ß", "ss"
    )


def normalize_name(name):
    """Lowercase, fold diacritics, trim, and collapse internal whitespace."""
    return _fold_diacritics(" ".join((name or "").split()).lower())


def normalize_city(city):
    """Like normalize_name, but also strips a leading 4-digit PLZ ("8005 Zürich")
    and a trailing canton abbreviation ("Bremgarten AG"), and flattens the
    punctuation the sources disagree about — the same town arrives as
    "St. Gallen", "St-Gallen" and "St.gallen", and three spellings of one city
    means three copies of every venue in it.
    """
    normalized = normalize_name(
        split_leading_plz(city)[1].replace(".", " ").replace("-", " ").replace("/", " ")
    )
    tokens = normalized.split()
    if len(tokens) > 1 and tokens[-1] in _CANTON_CODES:
        normalized = " ".join(tokens[:-1])
    return normalized


def normalize_address(address):
    """Normalize the street part of an address: anything after the first comma
    (", 2504 Biel/Bienne") is dropped so differently-padded entries compare equal.
    """
    return normalize_name((address or "").split(",", 1)[0])


def _filled(value):
    return bool((value or "").strip())


def completeness_score(venue):
    """How many optional fields are filled — used to pick merge survivors."""
    return sum(
        _filled(value)
        for value in (
            venue.address,
            venue.plz,
            venue.coords,
            venue.canton,
            venue.accessibility_token,
        )
    )


def find_dedup_candidates(venues):
    """Split duplicate venues into auto-mergeable groups and pairs for review.

    Returns (auto_groups, interactive_pairs):
      * auto_groups: lists of venues sharing a normalized name whose cities
        are compatible (equal after normalization, or empty) — safe to merge.
      * interactive_pairs: (venue_a, venue_b, reason) tuples for same-name
        venues in different cities (typo or genuinely distinct?) and same-city
        venues with similar names or the same street address.

    The ``PLACEHOLDER_VENUE_NAME`` rows are left out: there is one per city
    on purpose, standing for "no venue known", so they are never duplicates
    of each other (or of a real venue whose name contains "venue").
    """
    auto_groups = []
    pairs = []
    placeholder = normalize_name(PLACEHOLDER_VENUE_NAME)
    venues = [venue for venue in venues if normalize_name(venue.name) != placeholder]

    by_name = {}
    for venue in venues:
        by_name.setdefault(normalize_name(venue.name), []).append(venue)

    for group in by_name.values():
        if len(group) < 2:
            continue
        by_city = {}
        for venue in group:
            by_city.setdefault(normalize_city(venue.city), []).append(venue)
        if len([city for city in by_city if city]) <= 1:
            auto_groups.append(sorted(group, key=lambda v: v.id))
            continue
        # Same name across several cities: same-city subsets still merge
        # automatically, but anything across city lines needs a human.
        buckets = sorted(by_city.items())
        for city, bucket in buckets:
            if city and len(bucket) > 1:
                auto_groups.append(sorted(bucket, key=lambda v: v.id))
        for i, (_city_a, bucket_a) in enumerate(buckets):
            for _city_b, bucket_b in buckets[i + 1 :]:
                pairs.extend(
                    (a, b, "same name, city differs")
                    for a in bucket_a
                    for b in bucket_b
                )

    by_city = {}
    for venue in venues:
        city = normalize_city(venue.city)
        if city:
            by_city.setdefault(city, []).append(venue)
    for raw_bucket in by_city.values():
        bucket = sorted(raw_bucket, key=lambda v: v.id)
        for i, a in enumerate(bucket):
            name_a = normalize_name(a.name)
            for b in bucket[i + 1 :]:
                name_b = normalize_name(b.name)
                if name_a == name_b:
                    continue  # handled by the exact-name pass above
                shorter, longer = sorted((name_a, name_b), key=len)
                address_a = normalize_address(a.address)
                if len(shorter) >= MIN_CONTAINMENT_LENGTH and shorter in longer:
                    pairs.append((a, b, "one name contains the other"))
                elif (
                    SequenceMatcher(None, name_a, name_b).ratio()
                    >= FUZZY_RATIO_THRESHOLD
                ):
                    pairs.append((a, b, "similar names"))
                elif address_a and address_a == normalize_address(b.address):
                    pairs.append((a, b, "same address"))

    return auto_groups, pairs


def select_survivor(group, event_counts):
    """Pick the venue to keep: most filled fields, then most events, then oldest."""
    ranked = sorted(
        group,
        key=lambda v: (-completeness_score(v), -event_counts.get(v.id, 0), v.id),
    )
    return ranked[0], ranked[1:]


def planned_backfills(survivor, losers):
    """The (field, value, source_venue_id) backfills merge_group would apply."""
    backfills = []
    for field in _BACKFILL_FIELDS:
        if _filled(getattr(survivor, field)):
            continue
        for loser in losers:
            value = getattr(loser, field)
            if _filled(value):
                backfills.append((field, value, loser.id))
                break
    return backfills


def merge_group(survivor, losers):
    """Fold `losers` into `survivor`: backfill empty fields, repoint events,
    accessibility data and the profile, then delete the losers. Flushes but does not commit.
    Returns a stats dict describing what happened.
    """
    stats = {
        "backfilled": planned_backfills(survivor, losers),
        "accessibility": [],
        "warnings": [],
        "events_repointed": 0,
        "venues_deleted": len(losers),
    }
    loser_ids = [loser.id for loser in losers]

    for field, value, _source_id in stats["backfilled"]:
        setattr(survivor, field, value)
    stats["profile"] = merge_profiles(survivor, losers)
    Scraper.query.filter(Scraper.venue_id.in_(loser_ids)).update(
        {"venue_id": survivor.id}
    )

    survivor_acc = VenueAccessibility.query.filter_by(venue_id=survivor.id).first()
    loser_accs = (
        VenueAccessibility.query.filter(VenueAccessibility.venue_id.in_(loser_ids))
        .order_by(VenueAccessibility.updated_at.desc())
        .all()
    )
    # What a venue said itself beats what we looked up, whichever row is kept.
    loser_accs.sort(key=lambda acc: acc.source_url is not None)
    if (
        survivor_acc
        and survivor_acc.source_url
        and loser_accs
        and not loser_accs[0].source_url
    ):
        stats["warnings"].append(
            f"dropped researched accessibility data of venue #{survivor.id}"
        )
        db.session.delete(survivor_acc)
        db.session.flush()
        survivor_acc = None
    if loser_accs:
        keep = None
        if survivor_acc is None:
            keep = loser_accs[0]
            stats["accessibility"].append(
                f"moved accessibility data from venue #{keep.venue_id}"
            )
            keep.venue_id = survivor.id
        for acc in loser_accs:
            if acc is not keep:
                stats["warnings"].append(
                    f"dropped accessibility data of venue #{acc.venue_id}"
                )
                db.session.delete(acc)
        db.session.flush()

    if not _filled(survivor.accessibility_token):
        donor = next(
            (loser for loser in losers if _filled(loser.accessibility_token)), None
        )
        if donor:
            token = donor.accessibility_token
            donor.accessibility_token = None
            # Flush so the UNIQUE(accessibility_token) constraint never sees
            # the token on two rows at once (update order follows primary key).
            db.session.flush()
            survivor.accessibility_token = token
            stats["accessibility"].append(f"moved accessibility token from #{donor.id}")
    for loser in losers:
        if _filled(loser.accessibility_token):
            stats["warnings"].append(
                f"discarded accessibility token of venue #{loser.id} "
                "(survivor keeps its own; the old link stops working)"
            )

    # Bulk UPDATE bypasses the ORM onupdate, so bump updated_at by hand —
    # the sitemap <lastmod> must reflect the venue change on these events.
    # Two events that were the same show at the two venues end up side by
    # side; /admin/dedup/events finds those.
    stats["events_repointed"] = Event.query.filter(
        Event.venue_id.in_(loser_ids)
    ).update(
        {"venue_id": survivor.id, "updated_at": utcnow()},
        synchronize_session=False,
    )
    # The survivor's page changes even without backfills (it absorbs events).
    survivor.updated_at = utcnow()

    for loser in losers:
        # The loser's URL keeps working: /venues/<loser>/ 301s to the survivor.
        record_redirect("venue", loser.id, survivor.id)
        db.session.delete(loser)
    db.session.flush()
    return stats


# --- Admin dedup page (/admin/dedup/venues) ---------------------------------


def venue_event_counts():
    """{venue_id: number of events}."""
    return dict(
        db.session.query(Event.venue_id, func.count(Event.id)).group_by(Event.venue_id)
    )


def scan_duplicates():
    """One pass over all venues for the admin dedup page.

    Returns (counts, groups, pairs): *groups* are exact-name groups as
    (survivor, losers), *pairs* are candidates needing a human look as
    (venue_a, venue_b, reason, survivor, losers). The survivor is only a
    suggestion; the admin can pick the other side on the confirm page.
    """
    counts = venue_event_counts()
    auto_groups, pairs = find_dedup_candidates(Venue.query.all())
    groups = [select_survivor(group, counts) for group in auto_groups]
    pair_rows = [
        (a, b, reason, *select_survivor([a, b], counts)) for a, b, reason in pairs
    ]
    return counts, groups, pair_rows


def merge_venues(survivor, losers, actor):
    """merge_group plus the audit entry and the cache bust. The audit detail
    keeps each loser's fields, so a wrong merge can be rebuilt by hand.
    Stages; the caller commits.
    """
    record(
        "venue.merge",
        "venue",
        survivor.id,
        actor=actor,
        detail="; ".join(
            f"#{loser.id} name={loser.name!r} address={loser.address!r} "
            f"city={loser.city!r} plz={loser.plz!r} canton={loser.canton!r} "
            f"coords={loser.coords!r}"
            + (f" profile={stored_fields(loser.profile)!r}" if loser.profile else "")
            for loser in losers
        ),
    )
    stats = merge_group(survivor, losers)
    after_commit(bust_cache)
    return stats
