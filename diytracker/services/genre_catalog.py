"""The genre taxonomy: parent genres and the catalog genres filed under them.

Two tables, both admin-managed (see the /admin/genres pages):

- ParentGenre: the top-level genres. Each one is a calendar filter tag and a
  /genre/<slug>/ landing page, shown in `position` order.
- Genre: the catalog behind the event form's picker. Each row may point at a
  parent; rows without one (and free-text tokens that match no row) resolve
  to the fixed fallback "Other", which is not a row and has no landing page.

Events link to Genre rows through event_genre (models.EventGenre), so an
event's parents follow the taxonomy at once: there is nothing to recompute.
Free text (the form's picker, scraped styles) becomes genres in one place,
resolve_genres(); unknown names become unlisted genres for an admin to file
or merge.

Lookups go through taxonomy(), which is kept in the shared FileSystemCache
(so every gunicorn worker sees an admin's change after bust_cache()) and in
flask.g for the rest of the current request.
"""

import re

from flask import g
from flask_babel import lazy_gettext as _
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from diytracker.models import (
    Event,
    EventGenre,
    Genre,
    GenreAlias,
    GenreSlugRedirect,
    PageText,
    ParentGenre,
    db,
)
from diytracker.services.audit import record
from diytracker.services.cache import bust_cache, cache
from diytracker.services.seo import slugify
from diytracker.services.transaction import after_commit

OTHER = "Other"

_CACHE_KEY = "genre_taxonomy"

# Slugs the admin URLs under /admin/genres/ already use.
_RESERVED_SLUGS = {"unassigned", "parents", "genre"}

# The curated starting taxonomy: parents in display order, each with its
# catalog genres. seed_taxonomy() writes it into an empty parent table, which
# happens on a fresh database (`flask init-db`). From then on the tables are
# the source of truth and this list is never consulted again.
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
# Turning text into genres
# ---------------------------------------------------------------------------

# Several genres written as one: "punk / hardcore punk", "Oi | Punk".
_SEPARATORS = re.compile(r"[,·/|;]")

# Words sources put in their genre field that describe the event, not its
# music. Dropped wherever genre text is read.
GENRE_NOISE = {
    "concert",
    "konzert",
    "live",
    "club",
    "festival",
    "party",
    "workshop",
    "performance",
    "theatre",
    "theater",
    "movie",
    "outdoor",
    "free",
    "covers",
    "unbekannt",
    "unknown",
}

# loose_key(variant) -> catalog genre name. Only true spelling variants belong
# here; a genre in its own right should be a catalog row (under /genres).
# Variants that loose_key() already folds onto a catalog name ("post punk" ->
# "Post-punk") need no entry.
GENRE_ALIASES = {
    loose_key(variant): canonical
    for variant, canonical in [
        ("crust", "Crustpunk"),
        ("rock and roll", "Rock'n'Roll"),
        ("dnb", "Drum & Bass"),
        ("d&b", "Drum & Bass"),
        ("songwriter", "Singer-Songwriter"),
        ("songwriting", "Singer-Songwriter"),
    ]
}

_MAX_NAME = 100


def split_genre_tokens(raw):
    """The genre names in a piece of text, in order: split on , · / | ;,
    whitespace collapsed, empty tokens and noise words dropped.
    """
    out = []
    for part in _SEPARATORS.split(raw or ""):
        token = " ".join(part.split())
        if token and token.lower() not in GENRE_NOISE and loose_key(token):
            out.append(token[:_MAX_NAME])
    return out


def _aliased(token):
    """(loose key, name) for *token*, with a spelling alias applied."""
    key = loose_key(token)
    alias = GENRE_ALIASES.get(key)
    return (loose_key(alias), alias) if alias is not None else (key, token)


def _catalog_by_key():
    catalog = {}
    for genre in Genre.query.order_by(Genre.id):
        catalog.setdefault(loose_key(genre.name), genre)
    # Names merged away on /genres resolve to where they were merged, but a
    # catalog row of the same spelling always wins.
    for alias in GenreAlias.query.options(joinedload(GenreAlias.genre)):
        catalog.setdefault(alias.key, alias.genre)
    return catalog


def split_off_tags(names):
    """(genre names, tag names) for *names* (as resolve_genres takes them).

    A name that matches no catalog genre (aliases included) but does match
    an existing tag is a tag: 0010 moved descriptive words ("Spoken Word",
    "Experimental", "80s") from the genres to the tags, and without this the
    next scraped or submitted line with one of them re-created it as an
    unlisted genre. Unknown names stay genres, as before.
    """
    from diytracker.services.tags import resolvable_tags

    if isinstance(names, str):
        names = [names]
    catalog = _catalog_by_key()
    tags = resolvable_tags()
    genre_names, tag_names = [], []
    for raw in names:
        for token in split_genre_tokens(raw):
            key, _name = _aliased(token)
            tag = tags.get(token.casefold())
            if key not in catalog and tag is not None:
                tag_names.append(tag.name)
            else:
                genre_names.append(token)
    return genre_names, tag_names


def resolve_genres(names, actor=None):
    """Genre rows for *names* (a list of strings, or one comma-separated
    string), in order and without repeats. Each name is matched against the
    catalog spelling- and punctuation-insensitively, aliases applied; a name
    with no match becomes a new unlisted genre without a parent, added (and
    flushed, not committed) to the session.
    """
    if isinstance(names, str):
        names = [names]
    catalog = _catalog_by_key()
    out = []
    for raw in names:
        for token in split_genre_tokens(raw):
            key, name = _aliased(token)
            genre = catalog.get(key)
            if genre is None:
                genre = Genre(
                    name=name, listed=False, added_by_id=getattr(actor, "id", None)
                )
                db.session.add(genre)
                db.session.flush()
                record(
                    "genre_create",
                    "genre",
                    genre.id,
                    actor if actor is not None else "system",
                    f"{name} (unlisted)",
                )
                catalog[key] = genre
            if genre not in out:
                out.append(genre)
    return out


def set_event_genres(event, genres):
    """Make *genres* (Genre rows, in order) the event's genres."""
    existing = {link.genre_id: link for link in event.genre_links if link.genre_id}
    links = []
    for position, genre in enumerate(genres):
        link = existing.get(genre.id) if genre.id is not None else None
        if link is None:
            link = EventGenre(genre=genre)
        link.position = position
        links.append(link)
    event.genre_links = links


def canonical_genre_text(raw):
    """*raw* with each genre in the catalog's spelling, comma-joined; names
    without a catalog match are kept as written. For staged text (scraped
    styles) that isn't linked to genres until it is approved.
    """
    catalog = _catalog_by_key()
    out = []
    for token in split_genre_tokens(raw):
        key, name = _aliased(token)
        genre = catalog.get(key)
        if genre is not None:
            name = genre.name
        if name not in out:
            out.append(name)
    return ", ".join(out)


# ---------------------------------------------------------------------------
# Seeding
# ---------------------------------------------------------------------------


def seed_taxonomy():
    """Write SEED_TAXONOMY into an empty parent table. Idempotent: a no-op as
    soon as any parent genre exists, so admin deletions and renames stick.
    Seed genres already in the catalog (matched by loose spelling) keep their
    row and only get the parent if they have none; missing ones are added.
    Run by `flask init-db` (and the test fixtures). Stages only; the caller
    commits.
    """
    if db.session.query(ParentGenre.id).first() is not None:
        return
    existing = {loose_key(genre.name): genre for genre in Genre.query.all()}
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
                genre.listed = True
    _changed()


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------


def _load_taxonomy():
    parents = db.session.execute(
        select(ParentGenre.id, ParentGenre.name, ParentGenre.slug).order_by(
            ParentGenre.position, ParentGenre.id
        )
    ).all()
    slug_by_id = {pid: slug for pid, _name, slug in parents}
    redirects = {
        old: slug_by_id[pid]
        for old, pid in db.session.execute(
            select(GenreSlugRedirect.slug, GenreSlugRedirect.parent_id)
        ).all()
        if pid in slug_by_id
    }
    return {
        "parents": [(name, slug) for _pid, name, slug in parents],
        "names": {pid: name for pid, name, _slug in parents},
        "slugs": {slug: name for _pid, name, slug in parents},
        "redirects": redirects,
    }


def taxonomy():
    """{"parents": [(name, slug)] in display order, "names": {id: name},
    "slugs": {slug: name}, "redirects": {old slug: new slug}}.
    """
    cached = g.get("_genre_taxonomy")
    if cached is not None:
        return cached
    data = cache.get(_CACHE_KEY)
    if data is None:
        data = _load_taxonomy()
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


# Landing-page slugs of parent genres that no longer exist, current and
# pre-rename. Their pages 301 to the calendar. Other/Concept's genres became
# tags (migration 0010_concept_genres_to_tags).
RETIRED_SLUGS = frozenset(
    {
        "other-concept",
        "other-descriptive",
        "other-descriptive-tags",
        "other-descriptive-prefixes",
        "other-stylized",
    }
)


def genre_slug_redirect(slug):
    """The current slug for a pre-rename slug, or None."""
    return taxonomy()["redirects"].get(slug)


def parent_name(genre):
    """The parent genre name *genre* files under, or "Other"."""
    return taxonomy()["names"].get(genre.parent_id, OTHER)


def parents_of(genres):
    """The de-duplicated parent names of *genres*, in display order with
    "Other" last.
    """
    seen = {parent_name(genre) for genre in genres}
    return [name for name in [*parent_genre_names(), OTHER] if name in seen]


def parent_filter(name):
    """SQL condition: the event has a genre under parent *name* ("Other":
    a genre without a parent). Use with Event.query.filter().
    """
    if name == OTHER:
        return Event.genre_links.any(EventGenre.genre.has(Genre.parent_id.is_(None)))
    parent_id = next(
        (pid for pid, pname in taxonomy()["names"].items() if pname == name), None
    )
    return Event.genre_links.any(EventGenre.genre.has(Genre.parent_id == parent_id))


def listed_genre_names():
    """The picker's genre names: listed catalog genres, sorted
    case-insensitively.
    """
    return sorted(
        (genre.name for genre in Genre.query.filter_by(listed=True)), key=str.lower
    )


def find_genre(name):
    """Case-insensitive lookup; returns the Genre row or None."""
    return Genre.query.filter(func.lower(Genre.name) == (name or "").lower()).first()


def upcoming_genre_counts():
    """({parent name: upcoming events}, {genre id: upcoming events}).
    Events with several genres count once for each.
    """
    from diytracker.services.events import upcoming_filter

    by_parent, by_genre = {}, {}
    events = Event.query.filter(upcoming_filter()).all()
    for event in events:
        for name in event.parent_genre_names:
            by_parent[name] = by_parent.get(name, 0) + 1
        for genre in event.genres:
            by_genre[genre.id] = by_genre.get(genre.id, 0) + 1
    return by_parent, by_genre


def event_counts():
    """{genre id: number of events (any date) linked to it}."""
    return dict(
        db.session.query(EventGenre.genre_id, func.count())
        .group_by(EventGenre.genre_id)
        .all()
    )


# ---------------------------------------------------------------------------
# Writes (admin). Each stages its change (the caller commits, see
# services/transaction.py) and schedules the cached taxonomy's invalidation.
# ---------------------------------------------------------------------------


class TaxonomyError(ValueError):
    """A rejected taxonomy edit; the message is shown to the admin."""


def _changed():
    """Stage a taxonomy change: this request stops using its copy now, and
    every cached copy goes once the change is committed.
    """
    db.session.flush()
    g.pop("_genre_taxonomy", None)
    after_commit(invalidate_taxonomy)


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
    _changed()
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
    _changed()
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
    _changed()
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
    _changed()


def set_genre_parent(genre, parent, actor):
    """File *genre* under *parent* (a ParentGenre, or None for unassigned).
    Filing it under a parent also lists it in the picker: someone has looked
    at it.
    """
    listed = genre.listed or parent is not None
    if genre.parent_id == (parent.id if parent else None) and genre.listed == listed:
        return
    genre.parent = parent
    genre.listed = listed
    record(
        "genre_set_parent",
        "genre",
        genre.id,
        actor,
        f"{genre.name} -> {parent.name if parent else OTHER}",
    )
    _changed()


def add_genre(name, parent, actor):
    """Add *name* to the catalog under *parent*, or re-file (and list) the
    existing row of that name. Returns (genre, created).
    """
    name = _clean_name(name)
    if not name:
        raise TaxonomyError(_("The name cannot be empty."))
    if len(name) > 100:
        raise TaxonomyError(_("The name is too long (100 characters at most)."))
    genre = find_genre(name)
    if genre is not None:
        genre.listed = True
        set_genre_parent(genre, parent, actor)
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
    _changed()
    return genre, True


def merge_genre(source, target, actor):
    """Move every event from *source* to *target* and delete *source*: the
    fix for a misspelt or duplicate genre. Returns the number of events moved.
    """
    if source.id == target.id:
        raise TaxonomyError(_("A genre can't be merged into itself."))
    moved = event_counts().get(source.id, 0)
    # Events that already have the target just lose the source link.
    db.session.execute(
        EventGenre.__table__.delete().where(
            EventGenre.genre_id == source.id,
            EventGenre.event_id.in_(
                select(EventGenre.event_id).where(EventGenre.genre_id == target.id)
            ),
        )
    )
    db.session.execute(
        EventGenre.__table__.update()
        .where(EventGenre.genre_id == source.id)
        .values(genre_id=target.id)
    )
    record(
        "genre_merge",
        "genre",
        target.id,
        actor,
        f"{source.name} -> {target.name} ({moved} events)",
    )
    # Remember the merged-away spelling, or the next scrape or submission
    # writing it re-creates the genre. Aliases of *source* from earlier merges
    # move along (the FK cascade would otherwise drop them with it).
    db.session.execute(
        GenreAlias.__table__.update()
        .where(GenreAlias.genre_id == source.id)
        .values(genre_id=target.id)
    )
    key = loose_key(source.name)
    if key and key != loose_key(target.name):
        db.session.merge(GenreAlias(key=key, genre_id=target.id))
    db.session.delete(source)
    _changed()
    # The link rows changed under the ORM (plain UPDATE/DELETE above); the
    # flush in _changed() wrote everything pending, so this loses nothing.
    db.session.expire_all()
    return moved


def delete_genre(genre, actor):
    """Delete a genre no event uses. Raises TaxonomyError otherwise: events
    can't silently lose a genre, so a used one has to be merged instead.
    """
    used = event_counts().get(genre.id, 0)
    if used:
        raise TaxonomyError(
            _(
                '"%(name)s" is used by %(num)d events. Merge it into another '
                "genre instead.",
                name=genre.name,
                num=used,
            )
        )
    record("genre_delete", "genre", genre.id, actor, genre.name)
    db.session.delete(genre)
    _changed()
