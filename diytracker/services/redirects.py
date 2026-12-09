"""Permanent redirects for venue and event pages that no longer exist.

When a venue is merged into another, or a duplicate event is deleted in
favour of the one that stays, the old URL would otherwise 404 and lose its
ranking and inbound links. record_redirect() stores old → new; the page
routes call lookup_redirect() before giving up with a 404.

Chains are collapsed when written: if B is later merged into C, every row
that pointed at B is repointed to C, so a lookup is always one step.
"""

from diytracker.models import UrlRedirect, db

KINDS = ("venue", "event")


def record_redirect(kind, old_id, new_id):
    """Stage old_id → new_id for *kind*. Rows that pointed at old_id now
    point at new_id; an existing row for old_id is replaced. Flushes nothing.
    """
    if kind not in KINDS:
        raise ValueError(f"unknown redirect kind: {kind!r}")
    if old_id == new_id:
        raise ValueError("a page can't redirect to itself")
    UrlRedirect.query.filter_by(kind=kind, new_id=old_id).update(
        {"new_id": new_id}, synchronize_session=False
    )
    # A reused ID (SQLite can hand out a deleted row's ID again) must not
    # loop back onto itself.
    UrlRedirect.query.filter_by(kind=kind, old_id=new_id).delete(
        synchronize_session=False
    )
    row = UrlRedirect.query.filter_by(kind=kind, old_id=old_id).first()
    if row is None:
        db.session.add(UrlRedirect(kind=kind, old_id=old_id, new_id=new_id))
    else:
        row.new_id = new_id


def lookup_redirect(kind, old_id):
    """The ID that replaced *old_id*, or None."""
    row = UrlRedirect.query.filter_by(kind=kind, old_id=old_id).first()
    return row.new_id if row else None
