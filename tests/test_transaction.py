"""services/transaction.py: services stage, entry points commit."""

import pytest

from diytracker.models import Genre, db
from diytracker.services import transaction
from diytracker.services.transaction import after_commit, unit_of_work


def _count(name):
    return Genre.query.filter_by(name=name).count()


def test_commits_what_the_block_staged(app):
    with unit_of_work():
        db.session.add(Genre(name="Zeuhl"))
    db.session.expire_all()
    assert _count("Zeuhl") == 1


def test_rolls_everything_back_on_an_exception(app):
    def halfway():
        with unit_of_work():
            db.session.add(Genre(name="Zeuhl"))
            db.session.flush()
            raise RuntimeError("halfway")

    with pytest.raises(RuntimeError):
        halfway()
    assert _count("Zeuhl") == 0


def test_after_commit_runs_once_after_the_commit(app):
    calls = []

    def note():
        calls.append(1)

    with unit_of_work():
        db.session.add(Genre(name="Zeuhl"))
        after_commit(note)
        after_commit(note)  # the same callback twice runs once
        assert calls == []
    assert calls == [1]
    with unit_of_work():
        pass
    assert calls == [1]  # not carried over to the next transaction


def test_after_commit_is_dropped_on_rollback(app):
    calls = []

    def bail_out():
        with unit_of_work():  # nothing ran SQL yet: the subtle case
            after_commit(lambda: calls.append("ran"))
            raise RuntimeError

    with pytest.raises(RuntimeError):
        bail_out()
    with unit_of_work():
        pass
    assert calls == []


def test_a_failing_callback_does_not_undo_or_stop_the_rest(app, monkeypatch):
    calls = []
    logged = []
    monkeypatch.setattr(
        transaction.log, "exception", lambda msg, *args: logged.append(msg)
    )

    def broken():
        raise ValueError("cache down")

    with unit_of_work():
        db.session.add(Genre(name="Zeuhl"))
        after_commit(broken)
        after_commit(lambda: calls.append("ran"))
    assert calls == ["ran"]
    assert _count("Zeuhl") == 1
    assert logged == ["after_commit callback %r failed"]
