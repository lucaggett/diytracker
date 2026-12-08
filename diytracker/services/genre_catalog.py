"""The genre taxonomy: parent genres and the catalog genres filed under them.

Two tables, both admin-managed (see the /admin/genres pages):

- ParentGenre: the top-level genres. Each one is a calendar filter tag and a
  /genre/<slug>/ landing page, shown in `position` order.
- Genre: the catalog behind the event form's picker. Each row may point at a
  parent; rows without one (and free-text tokens that match no row) resolve
  to the fixed fallback "Other", which is not a row and has no landing page.

Event.genre stays free text. Event.parent_genres caches its resolution as a
',Metal,Punk,' sentinel string and is recomputed for every event whenever the
taxonomy changes, so the calendar filter and landing pages follow at once.

Lookups go through taxonomy(), which is kept in the shared FileSystemCache
(so every gunicorn worker sees an admin's change after bust_cache()) and in
flask.g for the rest of the current request.
"""

import re

from flask import g
from flask_babel import lazy_gettext as _
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from diytracker.models import (
    Event,
    Genre,
    GenreSlugRedirect,
    PageText,
    ParentGenre,
    db,
)
from diytracker.services.audit import record
from diytracker.services.cache import bust_cache, cache
from diytracker.services.seo import slugify
from diytracker.utils import _GENRE_NOISE, _split_genre_tokens, clean_genre_tokens

OTHER = "Other"

_CACHE_KEY = "genre_taxonomy"

# Slugs the admin URLs under /admin/genres/ already use.
_RESERVED_SLUGS = {"unassigned", "parents", "genre"}

# The curated starting taxonomy: parents in display order, each with its
# catalog genres. seed_taxonomy() writes it into an empty parent table, which
# happens on a fresh database and on the first boot after
# scripts/migrate_genre_taxonomy.py. From then on the tables are the source of
# truth and this list is never consulted again.
SEED_TAXONOMY = [
    (
        "Metal",
        [
            "Metal",
            "Heavy Metal",
            "Black Metal",
            "Melodic Black Metal",
            "Death Metal",
            "Melodic Death Metal",
            "Brutal Death Metal",
            "Doom",
            "Doom Metal",
            "Thrash Metal",
            "Speed Metal",
            "Power Metal",
            "Folk Metal",
            "Viking Metal",
            "Pagan Metal",
            "Gothic Metal",
            "Melodic Metal",
            "Progressive Metal",
            "Alternative Metal",
            "Nu Metal",
            "Extreme Metal",
            "Dark Metal",
            "Post-Metal",
            "Sludge",
            "Drone",
            "Djent",
        ],
    ),
    (
        "Hardcore",
        [
            "Hardcore",
            "Metalcore",
            "Deathcore",
            "Grindcore",
            "Goregrind",
            "Post-Hardcore",
            "Beatdown",
            "Crossover",
            "Emo",
            "Screamo",
            "Powerviolence",
            "Mathcore",
        ],
    ),
    ("Punk", ["Punk", "Punk Rock", "Crustpunk", "Post-punk"]),
    (
        "Rock",
        [
            "Rock",
            "Hard Rock",
            "Rock'n'Roll",
            "Alternative",
            "Indie",
            "Grunge",
            "Stoner",
            "Stoner Rock",
            "Garage",
            "Psychedelic",
            "Experimental",
            "Shoegaze",
        ],
    ),
    (
        "Goth/Industrial",
        [
            "Goth",
            "Gothic",
            "Industrial",
            "EBM",
            "Darkwave",
            "New Wave",
            "NDW",
            "Wave",
            "Neofolk",
            "Synthpop",
        ],
    ),
    (
        "Electronic",
        [
            "Electronic",
            "Electro",
            "Techno",
            "House",
            "Trance",
            "Drum & Bass",
            "Dubstep",
            "Synth",
            "Ambient",
            "Noise",
            "Hyperpop",
            "Gabber",
            "Psycore",
        ],
    ),
    ("Hip-Hop", ["Hip Hop", "Rap", "Urban"]),
    ("Folk", ["Folk", "Singer-Songwriter"]),
    ("Jazz/Blues", ["Jazz", "Blues", "Soul"]),
    ("Reggae/Ska", ["Reggae", "Dub", "Dancehall", "Ska"]),
    ("Pop", ["Pop"]),
]


def loose_key(name):
    """Spelling-insensitive key: 'Hip-Hop', 'hip hop' and 'HipHop' all give
    'hiphop'; 'Drum & Bass' and 'drum and bass' give 'drumandbass'.
    """
    low = (name or "").lower().replace("&", "and")
    return re.sub(r"[^0-9a-zà-ÿ]+", "", low)


# ---------------------------------------------------------------------------
# Seeding
# ---------------------------------------------------------------------------


def seed_taxonomy():
    """Write SEED_TAXONOMY into an empty parent table. Idempotent: a no-op as
    soon as any parent genre exists, so admin deletions and renames stick.
    Seed genres already in the catalog (matched by loose spelling) keep their
    row and only get the parent if they have none; missing ones are added.
    Runs at every app startup after create_all().
    """
    if db.session.query(ParentGenre.id).first() is not None:
        return
    existing = {loose_key(genre.name): genre for genre in Genre.query.all()}
    try:
        for position, (parent_name, genre_names) in enumerate(SEED_TAXONOMY):
            parent = ParentGenre(
                name=parent_name, slug=slugify(parent_name), position=position
            )
            db.session.add(parent)
            for name in genre_names:
                genre = existing.get(loose_key(name))
                if genre is None:
                    genre = Genre(name=name)
                    existing[loose_key(name)] = genre
                    db.session.add(genre)
                if genre.parent is None and genre.parent_id is None:
                    genre.parent = parent
        db.session.commit()
    except IntegrityError:
        # Another gunicorn worker seeded concurrently; theirs won.
        db.session.rollback()
        return
    recompute_event_parents()


# Kept under its old name: app startup and the test fixtures call it.
seed_genres = seed_taxonomy


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------


def _load_taxonomy(connection):
    execute = (connection or db.session).execute
    parents = execute(
        select(ParentGenre.id, ParentGenre.name, ParentGenre.slug).order_by(
            ParentGenre.position, ParentGenre.id
        )
    ).all()
    names_by_id = {pid: name for pid, name, _slug in parents}
    exact, loose = {}, {}
    for name, parent_id in execute(select(Genre.name, Genre.parent_id)).all():
        parent = names_by_id.get(parent_id)
        if parent is None:
            continue
        exact[name.lower()] = parent
        loose.setdefault(loose_key(name), parent)
    slug_by_id = {pid: slug for pid, _name, slug in parents}
    redirects = {
        old: slug_by_id[pid]
        for old, pid in execute(
            select(GenreSlugRedirect.slug, GenreSlugRedirect.parent_id)
        ).all()
        if pid in slug_by_id
    }
    return {
        "parents": [(name, slug) for _pid, name, slug in parents],
        "slugs": {slug: name for _pid, name, slug in parents},
        "exact": exact,
        "loose": loose,
        "redirects": redirects,
    }


def taxonomy(connection=None):
    """{"parents": [(name, slug)] in display order, "slugs": {slug: name},
    "exact"/"loose": {genre key: parent name}, "redirects": {old: new slug}}.

    *connection* is for the Event ORM listener, which runs mid-flush and must
    not issue session queries; everyone else leaves it out.
    """
    cached = g.get("_genre_taxonomy")
    if cached is not None:
        return cached
    data = cache.get(_CACHE_KEY)
    if data is None:
        data = _load_taxonomy(connection)
        cache.set(_CACHE_KEY, data)
    setattr(g, "_genre_taxonomy", data)  # noqa: B010 - flask.g attribute
    return data


def invalidate_taxonomy():
    """Drop every cached copy (all workers' pages included)."""
    g.pop("_genre_taxonomy", None)
    bust_cache()


def parent_genre_names():
    """Parent genre names in display order, without "Other"."""
    return [name for name, _slug in taxonomy()["parents"]]


def genre_slugs():
    """{slug: parent name} for every parent genre (Other has no page)."""
    return taxonomy()["slugs"]


def genre_slug_redirect(slug):
    """The current slug for a pre-rename slug, or None."""
    return taxonomy()["redirects"].get(slug)


def parent_for_token(token, connection=None):
    """The parent genre name for one genre token, or "Other"."""
    data = taxonomy(connection)
    low = (token or "").strip().lower()
    return data["exact"].get(low) or data["loose"].get(loose_key(low)) or OTHER


def parent_genres(raw, connection=None):
    """Map a comma-separated genre string to its de-duplicated parents, in
    display order with "Other" last. Noise descriptors (concert, club, …)
    are dropped; unknown or unassigned tokens give "Other".
    """
    seen = set()
    for token in _split_genre_tokens(raw):
        if token.lower() in _GENRE_NOISE:
            continue
        seen.add(parent_for_token(token, connection=connection))
    order = [name for name, _slug in taxonomy(connection)["parents"]] + [OTHER]
    return [name for name in order if name in seen]


def all_genre_names():
    """All catalog genre names, sorted case-insensitively."""
    return sorted((g.name for g in Genre.query.all()), key=str.lower)


def find_genre(name):
    """Case-insensitive lookup; returns the Genre row or None."""
    return Genre.query.filter(func.lower(Genre.name) == (name or "").lower()).first()


def canonicalize_genre_string(raw):
    """Map a messy genre string onto the catalog's canonical spellings.

    Splits and drops noise via clean_genre_tokens, then replaces each token
    with the catalog's exact spelling when one matches case- and
    punctuation-insensitively (so "hip-hop"/"HARDCORE" become
    "Hip Hop"/"Hardcore"). Tokens with no catalog entry are kept verbatim.
    Returns a comma-joined string without duplicates.
    """
    catalog = {}
    for genre in Genre.query.all():
        catalog.setdefault(genre.name.lower(), genre.name)
        catalog.setdefault(loose_key(genre.name), genre.name)
    out = []
    for token in clean_genre_tokens(raw or ""):
        name = catalog.get(token.lower()) or catalog.get(loose_key(token)) or token
        if name not in out:
            out.append(name)
    return ", ".join(out)


def upcoming_genre_counts():
    """({parent name: upcoming events}, {genre loose key: upcoming events}).
    Events with several genres count once for each.
    """
    from diytracker.services.events import upcoming_filter

    by_parent, by_genre = {}, {}
    rows = db.session.query(Event.genre, Event.parent_genres).filter(upcoming_filter())
    for genre, parents in rows:
        for name in (parents or "").strip(",").split(","):
            if name:
                by_parent[name] = by_parent.get(name, 0) + 1
        for key in {loose_key(t) for t in clean_genre_tokens(genre or "")}:
            by_genre[key] = by_genre.get(key, 0) + 1
    return by_parent, by_genre


def unknown_event_tokens(events):
    """{token: [event, ...]} for genre tokens on *events* that match no
    catalog genre at all (case- and punctuation-insensitively).
    """
    known = set()
    for genre in Genre.query.all():
        known.add(loose_key(genre.name))
    found = {}
    for event in events:
        for token in clean_genre_tokens(event.genre or ""):
            if loose_key(token) in known:
                continue
            found.setdefault(token, []).append(event)
    return found


# ---------------------------------------------------------------------------
# Writes (admin). Each commits, then refreshes every event's parent_genres.
# ---------------------------------------------------------------------------


class TaxonomyError(ValueError):
    """A rejected taxonomy edit; the message is shown to the admin."""


def recompute_event_parents():
    """Rewrite Event.parent_genres wherever it no longer matches the taxonomy.
    A bulk UPDATE (no ORM hooks): updated_at is kept, since reclassifying is
    not an edit of the listing. Returns the number of events changed.
    """
    invalidate_taxonomy()
    rows = db.session.query(Event.id, Event.genre, Event.parent_genres).all()
    changed = 0
    for event_id, genre, stored in rows:
        parents = parent_genres(genre)
        value = "," + ",".join(parents) + "," if parents else None
        if value != stored:
            db.session.execute(
                update(Event)
                .where(Event.id == event_id)
                .values(parent_genres=value, updated_at=Event.updated_at)
                .execution_options(synchronize_session=False)
            )
            changed += 1
    db.session.commit()
    invalidate_taxonomy()
    return changed


def _commit_and_recompute():
    db.session.commit()
    recompute_event_parents()


def _clean_name(name):
    return " ".join((name or "").split())


def _check_parent_name(name, exclude_id=None):
    if not name:
        raise TaxonomyError(_("The name cannot be empty."))
    if len(name) > 50:
        raise TaxonomyError(_("The name is too long (50 characters at most)."))
    slug = slugify(name)
    if not slug:
        raise TaxonomyError(_("The name needs at least one letter or digit."))
    if name.lower() == OTHER.lower():
        raise TaxonomyError(_('"Other" is reserved for unassigned genres.'))
    if slug in _RESERVED_SLUGS:
        raise TaxonomyError(_("That name is reserved, please pick another."))
    for parent in ParentGenre.query.all():
        if parent.id == exclude_id:
            continue
        if parent.name.lower() == name.lower() or parent.slug == slug:
            raise TaxonomyError(
                _('A parent genre "%(name)s" already exists.', name=parent.name)
            )
    redirect = GenreSlugRedirect.query.filter_by(slug=slug).first()
    if redirect is not None and redirect.parent_id != exclude_id:
        raise TaxonomyError(
            _(
                'The address /genre/%(slug)s/ still redirects to "%(name)s".',
                slug=slug,
                name=redirect.parent.name,
            )
        )
    return slug


def create_parent(name, actor):
    name = _clean_name(name)
    slug = _check_parent_name(name)
    last = db.session.query(func.max(ParentGenre.position)).scalar()
    parent = ParentGenre(name=name, slug=slug, position=(last or 0) + 1)
    db.session.add(parent)
    db.session.flush()
    record("parent_genre_create", "parent_genre", parent.id, actor, name)
    _commit_and_recompute()
    return parent


def rename_parent(parent, new_name, actor):
    """Rename a parent. When its slug changes, the landing-page texts move to
    the new slug and the old address keeps working as a 301.
    """
    new_name = _clean_name(new_name)
    new_slug = _check_parent_name(new_name, exclude_id=parent.id)
    old_name, old_slug = parent.name, parent.slug
    if new_name == old_name:
        return parent
    parent.name = new_name
    if new_slug != old_slug:
        parent.slug = new_slug
        PageText.query.filter_by(kind="genre", key=old_slug).update(
            {"key": new_slug}, synchronize_session=False
        )
        # Renaming back onto a former slug: that redirect would now loop.
        GenreSlugRedirect.query.filter_by(slug=new_slug).delete()
        db.session.add(GenreSlugRedirect(slug=old_slug, parent_id=parent.id))
    record(
        "parent_genre_rename",
        "parent_genre",
        parent.id,
        actor,
        f"{old_name} -> {new_name}",
    )
    _commit_and_recompute()
    return parent


def delete_parent(parent, actor):
    """Delete a parent. Its genres become unassigned (Other) and its landing
    page texts are dropped. Returns the number of genres unassigned.
    """
    orphaned = Genre.query.filter_by(parent_id=parent.id).update(
        {"parent_id": None}, synchronize_session=False
    )
    PageText.query.filter_by(kind="genre", key=parent.slug).delete()
    record(
        "parent_genre_delete",
        "parent_genre",
        parent.id,
        actor,
        f"{parent.name} ({orphaned} genres unassigned)",
    )
    db.session.delete(parent)
    _commit_and_recompute()
    return orphaned


def move_parent(parent, direction):
    """Swap *parent* with its neighbour; direction is "up" or "down"."""
    ordered = ParentGenre.query.order_by(ParentGenre.position, ParentGenre.id).all()
    # Normalise first: positions may have gaps or ties after deletes.
    for index, row in enumerate(ordered):
        row.position = index
    index = ordered.index(parent)
    other = index - 1 if direction == "up" else index + 1
    if 0 <= other < len(ordered):
        ordered[index].position, ordered[other].position = other, index
    db.session.commit()
    invalidate_taxonomy()


def set_genre_parent(genre, parent, actor, recompute=True):
    """File *genre* under *parent* (a ParentGenre, or None for unassigned)."""
    if genre.parent_id == (parent.id if parent else None):
        return
    genre.parent = parent
    record(
        "genre_set_parent",
        "genre",
        genre.id,
        actor,
        f"{genre.name} -> {parent.name if parent else OTHER}",
    )
    if recompute:
        _commit_and_recompute()


def add_genre(name, parent, actor, recompute=True):
    """Add *name* to the catalog under *parent*, or re-file the existing row
    of that name. Returns (genre, created).

    recompute=False leaves the commit to the caller, who must then call
    recompute_event_parents() (which commits) once for the whole batch.
    """
    name = _clean_name(name)
    if not name:
        raise TaxonomyError(_("The name cannot be empty."))
    if len(name) > 100:
        raise TaxonomyError(_("The name is too long (100 characters at most)."))
    genre = find_genre(name)
    if genre is not None:
        set_genre_parent(genre, parent, actor, recompute=recompute)
        return genre, False
    genre = Genre(name=name, added_by_id=getattr(actor, "id", None), parent=parent)
    db.session.add(genre)
    db.session.flush()
    record(
        "genre_create",
        "genre",
        genre.id,
        actor,
        f"{name} -> {parent.name if parent else OTHER}",
    )
    if recompute:
        _commit_and_recompute()
    return genre, True
