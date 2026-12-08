"""Where commits happen: services stage, entry points commit.

The rule:
- Service functions only stage changes in the session (add, delete, flush).
  They never call ``db.session.commit()``.
- Entry points commit: routes, CLI commands and job runners, through
  ``unit_of_work()``. One user action is one transaction, so a failure
  halfway leaves nothing behind.
- What a change invalidates (cached pages and data, the genre taxonomy) is
  the service's to say, with ``after_commit(fn)``: ``fn`` runs once the
  transaction has committed, and is dropped if it rolls back. Callers never
  have to remember which cache a write affects.

    with unit_of_work():
        event = create_event(data, venue, submitter)   # stages, schedules
    # committed here; bust_cache() has run
"""

import logging
from contextlib import contextmanager

from sqlalchemy import event
from sqlalchemy.orm import Session

from diytracker.models import db

log = logging.getLogger(__name__)

_CALLBACKS = "diytracker_after_commit"


def after_commit(fn):
    """Run *fn* (no arguments) after the current transaction commits.

    Scheduling the same function twice runs it once. Dropped on rollback.
    *fn* runs inside SQLAlchemy's commit hook, so it must not use the
    session: clearing caches is what it's for.
    """
    callbacks = db.session.info.setdefault(_CALLBACKS, [])
    if fn not in callbacks:
        callbacks.append(fn)


@event.listens_for(Session, "after_commit")
def _run_after_commit(session):
    callbacks = session.info.pop(_CALLBACKS, [])
    for fn in callbacks:
        # The data is committed; a failing cache clear must not turn that
        # into an error page or skip the other callbacks.
        try:
            fn()
        except Exception:  # noqa: PERF203 - a handful of callbacks per commit
            log.exception("after_commit callback %r failed", fn)


@event.listens_for(Session, "after_soft_rollback")
def _drop_after_commit(session, _previous_transaction):
    session.info.pop(_CALLBACKS, None)


@contextmanager
def unit_of_work():
    """Commit what the block staged, or roll it all back if it raises.

    An early ``return`` inside the block still commits: stage nothing
    before deciding to bail out (or roll back explicitly first).
    """
    try:
        yield db.session
    except BaseException:
        db.session.rollback()
        # A rollback before any SQL ran fires no session events, so the
        # callbacks would otherwise leak into the next commit.
        db.session.info.pop(_CALLBACKS, None)
        raise
    db.session.commit()
