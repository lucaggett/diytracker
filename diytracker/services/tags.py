"""Event tags: free-form labels next to the genres ("all ages", "benefit").

Unlike genres there is no taxonomy: a tag is a name. Events link to Tag rows
through event_tag (models.EventTag), in the order they were given.

Typed text becomes tags in one place, resolve_tags(): each name is matched
against the existing tags case-insensitively, and a name with no match
becomes a new tag at once (offered in the event form's picker from then on).

The tag management lives on /genres, under the genre tree: anyone logged in
can add a tag and delete an unused tag they added; admins can rename, merge
and delete any tag.

Every write stages its change (the caller commits, see
services/transaction.py) and busts the page cache once committed: tags show
on the cached public pages and in the cached /get_tags list.
"""

import re

from flask_babel import lazy_gettext as _
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from diytracker.models import Event, EventTag, Tag, TagAlias, db
from diytracker.services.audit import record
from diytracker.services.cache import bust_cache
from diytracker.services.transaction import after_commit

MAX_NAME = 50

# Several tags written as one: "free, all ages". The same characters separate
# tags wherever they are written out as text (the calendar's data-tags), so
# no tag name may contain them.
_SEPARATORS = re.compile(r"[,;]")


class TagError(ValueError):
    """A rejected tag edit; the message is shown to the user."""


def clean_tag_name(raw):
    """*raw* with whitespace collapsed and cut to MAX_NAME. Separators are
    not removed here: split_tag_names() splits on them first.
    """
    return " ".join((raw or "").split())[:MAX_NAME].strip()


def split_tag_names(names):
    """The tag names in *names* (a list of strings, or one string), in
    order: split on , and ;, whitespace collapsed, empties dropped.
    """
    if isinstance(names, str):
        names = [names]
    out = []
    for raw in names or []:
        for part in _SEPARATORS.split(raw or ""):
            name = clean_tag_name(part)
            if name:
                out.append(name)
    return out


def _by_key(*, aliases=False):
    tags = {tag.name.casefold(): tag for tag in Tag.query.order_by(Tag.id)}
    if aliases:
        # Merged-away names resolve to their merge target; a real tag of the
        # same name always wins. Only for resolving typed/scraped names:
        # find_tag() (the admin forms) means the real tag.
        for alias in TagAlias.query.options(joinedload(TagAlias.tag)):
            tags.setdefault(alias.key, alias.tag)
    return tags


def resolvable_tags():
    """{casefolded name: Tag} as resolve_tags() matches names, merged-away
    aliases included.
    """
    return _by_key(aliases=True)


def find_tag(name):
    """Case-insensitive lookup; returns the Tag row or None."""
    return _by_key().get(clean_tag_name(name).casefold())


def _changed():
    db.session.flush()
    after_commit(bust_cache)


def _create(name, actor):
    tag = Tag(name=name, added_by_id=getattr(actor, "id", None))
    db.session.add(tag)
    db.session.flush()
    record("tag_create", "tag", tag.id, actor if actor is not None else "system", name)
    _changed()
    return tag


def resolve_tags(names, actor=None):
    """Tag rows for *names*, in order and without repeats. A name matching no
    tag (case-insensitively) becomes a new tag, added and flushed (not
    committed) to the session.
    """
    existing = _by_key(aliases=True)
    out = []
    for name in split_tag_names(names):
        tag = existing.get(name.casefold())
        if tag is None:
            tag = existing[name.casefold()] = _create(name, actor)
        if tag not in out:
            out.append(tag)
    return out


def set_event_tags(event, tags):
    """Make *tags* (Tag rows, in order) the event's tags."""
    existing = {link.tag_id: link for link in event.tag_links if link.tag_id}
    links = []
    for position, tag in enumerate(tags):
        link = existing.get(tag.id) if tag.id is not None else None
        if link is None:
            link = EventTag(tag=tag)
        link.position = position
        links.append(link)
    event.tag_links = links


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------


def tag_names():
    """Every tag name, sorted case-insensitively: the picker's choices."""
    return sorted((tag.name for tag in Tag.query.all()), key=str.casefold)


def all_tags():
    """Every tag row, sorted case-insensitively by name."""
    return sorted(Tag.query.all(), key=lambda tag: tag.name.casefold())


def event_counts():
    """{tag id: number of events (any date) linked to it}."""
    return dict(
        db.session.query(EventTag.tag_id, func.count()).group_by(EventTag.tag_id).all()
    )


def upcoming_event_counts():
    """{tag id: number of upcoming events linked to it}."""
    from diytracker.services.events import upcoming_filter

    return dict(
        db.session.query(EventTag.tag_id, func.count())
        .join(Event, Event.id == EventTag.event_id)
        .filter(upcoming_filter())
        .group_by(EventTag.tag_id)
        .all()
    )


# ---------------------------------------------------------------------------
# Writes
# ---------------------------------------------------------------------------


def _check_name(raw):
    name = clean_tag_name(raw)
    if not name:
        raise TagError(_("The name cannot be empty."))
    if _SEPARATORS.search(name):
        raise TagError(_("A tag name cannot contain a comma or a semicolon."))
    return name


def add_tag(name, actor):
    """Add a tag named *name*. Returns (tag, created): an existing tag of
    that name (any case) is returned as it is.
    """
    name = _check_name(name)
    tag = find_tag(name)
    if tag is not None:
        return tag, False
    return _create(name, actor), True


def rename_tag(tag, new_name, actor):
    """Rename *tag*. Renaming onto another tag's name is refused: that is a
    merge.
    """
    new_name = _check_name(new_name)
    other = find_tag(new_name)
    if other is not None and other.id != tag.id:
        raise TagError(
            _(
                'A tag "%(name)s" already exists. Merge the two instead.',
                name=other.name,
            )
        )
    if new_name == tag.name:
        return tag
    record("tag_rename", "tag", tag.id, actor, f"{tag.name} -> {new_name}")
    tag.name = new_name
    _changed()
    return tag


def merge_tag(source, target, actor):
    """Move every event from *source* to *target* and delete *source*.
    Returns the number of events that had *source*.
    """
    if source.id == target.id:
        raise TagError(_("A tag can't be merged into itself."))
    moved = event_counts().get(source.id, 0)
    # Events that already have the target just lose the source link.
    db.session.execute(
        EventTag.__table__.delete().where(
            EventTag.tag_id == source.id,
            EventTag.event_id.in_(
                select(EventTag.event_id).where(EventTag.tag_id == target.id)
            ),
        )
    )
    db.session.execute(
        EventTag.__table__.update()
        .where(EventTag.tag_id == source.id)
        .values(tag_id=target.id)
    )
    record(
        "tag_merge",
        "tag",
        target.id,
        actor,
        f"{source.name} -> {target.name} ({moved} events)",
    )
    # As for genres: remember the old name so it isn't re-created, and carry
    # earlier aliases of *source* over before the FK cascade drops them.
    db.session.execute(
        TagAlias.__table__.update()
        .where(TagAlias.tag_id == source.id)
        .values(tag_id=target.id)
    )
    key = source.name.casefold()
    if key != target.name.casefold():
        db.session.merge(TagAlias(key=key, tag_id=target.id))
    db.session.delete(source)
    _changed()
    # The link rows changed under the ORM (plain UPDATE/DELETE above); the
    # flush in _changed() wrote everything pending, so this loses nothing.
    db.session.expire_all()
    return moved


def delete_tag(tag, actor, *, allow_used=False):
    """Delete *tag*, taking it off every event when *allow_used* (admins).
    Without it a tag still in use is refused. Returns the number of events
    it was removed from.
    """
    used = event_counts().get(tag.id, 0)
    if used and not allow_used:
        raise TagError(
            _(
                '"%(name)s" is used by %(num)d events. Only an admin can delete it.',
                name=tag.name,
                num=used,
            )
        )
    record("tag_delete", "tag", tag.id, actor, f"{tag.name} ({used} events)")
    db.session.execute(EventTag.__table__.delete().where(EventTag.tag_id == tag.id))
    db.session.delete(tag)
    _changed()
    db.session.expire_all()
    return used
