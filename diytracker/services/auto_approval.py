"""Which queue entries could be published without a person looking.

The aim is small, independent shows. A show qualifies only if it clears every
gate in ``Screener.check``:

- nothing about it is on the blocklist (bands, venues, organizers);
- it is complete, coming up, not cancelled, no possible duplicate, and its
  venue is certain;
- every band is cleared: it has played a show on the calendar, or an admin
  ticked it on /admin/auto-approval. A part of the line-up that can't be read
  counts as not cleared;
- past decisions on its genres and its venue lean towards yes;
- at least one band is local. At a large commercial house or with a large
  promoter, at least half of them are.

It holds rather than guesses: everything else stays in the queue as before.
A show that only lacks the band check is flagged there, with the names.

``AUTO_APPROVE`` decides what happens with a "yes": "off" (not computed),
"trial" (shown in the queue, default) or "on" (published after each scrape).
In both running modes each decision an admin takes is stored next to what this
module would have said (ScrapedEvent.auto_verdict), so a trial can be judged.

The blocklist is data (ScreenedName), edited on /admin/auto-approval. Never
put names in the code: the repository is public.
"""

import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from flask import current_app

# Lazy: the scrape job runs this without a request, so there is no language
# to translate into until a page shows the reason.
from flask_babel import lazy_gettext as _

from diytracker.models import (
    Act,
    Event,
    Genre,
    ScrapedEvent,
    ScreenedName,
    Tag,
    Venue,
    VenueProfile,
    db,
)
from diytracker.services import acts
from diytracker.services.audit import record
from diytracker.services.cache import cache
from diytracker.services.events import normalise_event_status
from diytracker.services.genre_catalog import split_genre_tokens
from diytracker.services.ingest_dedup import (
    find_duplicate_matches,
    is_strong_match,
    name_similarity,
)
from diytracker.services.seo import slugify
from diytracker.services.transaction import unit_of_work
from diytracker.services.venue import normalize_name

log = logging.getLogger(__name__)

OFF, TRIAL, ON = "off", "trial", "on"
MODES = (OFF, TRIAL, ON)

# Outcomes, stored in ScrapedEvent.auto_verdict when the row is resolved.
# FLAG: it fits, but a band in it hasn't been checked. The queue points that
# out and leaves the decision to a person; it is never published from here.
APPROVE, FLAG, HOLD, BLOCKED = "approve", "flag", "hold", "blocked"
PUBLISHED = "published"  # auto-approval itself published it

# Thresholds on the smoothed share of past approvals, see _rate(). Picked by
# replaying the decisions since September 2026: with these, 4 of 5 of the
# shows it would have published were ones an admin had approved.
MIN_GENRE_RATE = 0.5
MIN_VENUE_RATE = 0.4
# Houses this big count as large even when they aren't on the list.
LARGE_CAPACITY = 600
MAX_DAYS_AHEAD = 400

ACTOR = "auto-approval"


def mode():
    value = current_app.config.get("AUTO_APPROVE", TRIAL)
    return value if value in MODES else TRIAL


# --- Names ------------------------------------------------------------------


def name_key(name):
    """What a listed name is stored and compared under: no case, accents,
    spaces or punctuation, so "The Hall" and "the-hall" are one entry.
    """
    # slugify() drops other alphabets; those keep their own letters.
    return slugify(name or "").replace("-", "") or "".join(_words(name))


def _title_key(title):
    # Nights are numbered and dated: "Murmur #19", "Winter-Festival 2027".
    return name_key(re.sub(r"\d+", " ", title or ""))


def _words(text):
    return re.findall(r"\w+", normalize_name(text))


def _mentions(text, name):
    """Whether *name* stands in *text* as whole words."""
    wanted = " ".join(_words(name))
    return bool(wanted) and f" {wanted} " in f" {' '.join(_words(text))} "


# --- What past decisions say --------------------------------------------------


def _rate(counts):
    # Smoothed: a venue nobody has decided on starts at 0.25, below the bar.
    yes, no = counts or (0, 0)
    return (yes + 1) / (yes + no + 4)


def _genre_keys(text):
    return {token.casefold() for token in split_genre_tokens(text)}


@cache.memoize()
def _history():
    """{"venues", "genres": {key: (yes, no)}, "titles": approved title keys}.

    Yes: every show on the calendar, however it got there, except those this
    module published, or it would learn from itself. No: what an admin
    rejected, leaving out rows rejected for another reason than taste
    (expired, abroad, or the same show was already on the calendar).
    """
    venues, genres = {}, {}

    def add(store, key, approved):
        yes, no = store.get(key, (0, 0))
        store[key] = (yes + approved, no + (not approved))

    own = {
        event_id
        for (event_id,) in db.session.query(ScrapedEvent.approved_event_id).filter(
            ScrapedEvent.auto_verdict == PUBLISHED
        )
    }
    by_day, titles = {}, set()
    for event in Event.query:
        by_day.setdefault(event.date.date(), []).append(event.name)
        if event.id in own:
            continue
        titles.add(_title_key(event.name))
        add(venues, normalize_name(event.venue.name), True)
        for genre in event.genres:
            add(genres, genre.name.casefold(), True)
    rejected = ScrapedEvent.query.filter(
        ScrapedEvent.status == ScrapedEvent.STATUS_REJECTED,
        db.func.coalesce(ScrapedEvent.reject_reason, "").notin_(
            ["past", "outside Switzerland"]
        ),
    )
    for rec in rejected:
        if any(
            name_similarity(rec.title, name) for name in by_day.get(rec.start_date, [])
        ):
            continue
        add(venues, normalize_name(rec.venue_name), False)
        for key in _genre_keys(rec.styles):
            add(genres, key, False)
    titles.discard("")
    return {"venues": venues, "genres": genres, "titles": titles}


# --- The check ----------------------------------------------------------------


@dataclass
class Verdict:
    outcome: str
    # [(code, text)]: why not, or for an approval what spoke for it.
    reasons: list = field(default_factory=list)
    # Names a person has to clear first: [{"name", "key", "is_title"}].
    unknown: list = field(default_factory=list)
    # Bands that are fine, but nobody has said where they are from.
    undecided: list = field(default_factory=list)
    # Whether any band could still turn out to be local.
    may_be_local: bool = False

    @property
    def only_names_missing(self):
        """Answering for the listed names could be all that is needed."""
        codes = {code for code, _text in self.reasons}
        return (
            bool(self.unknown or self.undecided)
            and codes <= {"unknown", "no_local", "few_local"}
            and (codes == {"unknown"} or self.may_be_local)
        )


# Words around band names that are no band: what is left over next to the
# names must consist of these, genres, places and numbers.
_FILLER = frozenset(
    [
        "support",
        "supports",
        "double",
        "headline",
        "farewell",
        "evening",
        "presents",
        "special",
        "guest",
        "guests",
        "and",
        "und",
        "et",
        "with",
        "mit",
        "avec",
        "the",
        "le",
        "la",
        "les",
        "der",
        "die",
        "das",
        "live",
        "tba",
        "tbc",
        "more",
        "plus",
        "vs",
        "show",
        "shows",
        "konzert",
        "concert",
        "tour",
        "doors",
        "release",
        "album",
        "ep",
        "in",
        "im",
        "am",
        "at",
        "feat",
    ]
)


class Screener:
    """Loads the lists and the history once, then checks any number of rows."""

    def __init__(self, today=None):
        self.today = today or datetime.now().date()
        listed = ScreenedName.query.order_by(ScreenedName.id).all()
        self.cleared = {
            row.key for row in listed if row.verdict == ScreenedName.CLEARED
        }
        self.blocked = [row for row in listed if row.verdict == ScreenedName.BLOCKED]
        self.large = [row for row in listed if row.verdict == ScreenedName.LARGE]
        self.large_venues = {
            normalize_name(name)
            for (name,) in db.session.query(Venue.name)
            .join(VenueProfile, VenueProfile.venue_id == Venue.id)
            .filter(VenueProfile.capacity >= LARGE_CAPACITY)
        }
        self.history = _history()
        self.index = acts.lineup_index()
        self.origins = {
            act.slug: act.origin
            for act in Act.query
            if not act.alias_of and act.source not in acts.UNREVIEWED_SOURCES
        }
        # Not "feat", "the" and the like from a genre or tag name's point of
        # view: a genre word next to a band name describes it.
        self.known_words = set(_FILLER)
        for model in (Genre, Tag):
            for (name,) in db.session.query(model.name):
                self.known_words.update(_words(name))

    # Blocked and large names match as whole words, so "X-TRA" finds "X-tra
    # Musikcafé". Better one show too many held than one let through.

    def _blocked_names(self, rec):
        if not self.blocked:
            return []
        everything = " \n ".join(
            filter(None, [rec.title, rec.performers, rec.description])
        )
        # Under its own name and, for another spelling, under the band's.
        lineup = {
            key
            for text in (rec.performers, rec.title)
            for band in acts.match_lineup(text, suggest=False, index=self.index)
            for key in (
                name_key(band["name"]),
                name_key(band["match"]["slug"]) if band["match"] else None,
            )
        }
        hits = []
        for row in self.blocked:
            if row.kind == "band":
                hit = row.key in lineup or _mentions(everything, row.name)
            elif row.kind == "venue":
                hit = _mentions(rec.venue_name, row.name)
            else:
                hit = _mentions(rec.organizer, row.name) or _mentions(
                    everything, row.name
                )
            if hit and row.name not in hits:
                hits.append(row.name)
        return hits

    def _is_large(self, rec):
        if normalize_name(rec.venue_name) in self.large_venues:
            return True
        # petzi names the house as the organizer, so both fields are checked
        # against both kinds.
        return any(
            _mentions(rec.venue_name, row.name) or _mentions(rec.organizer, row.name)
            for row in self.large
        )

    def _bands(self, rec):
        """(bands, unknown, unread): match_lineup() items, the names to clear,
        and the words that couldn't be assigned to anything.
        """
        # No event name passed on: split_lineup would drop a band the show is
        # named after, and an unchecked name must not get through.
        title = self._without_place(rec, rec.title or "")
        bands = acts.match_lineup(
            rec.performers or title, suggest=False, index=self.index
        )
        in_title = acts.match_lineup(title, suggest=False, index=self.index)
        single_title = len(in_title) <= 1
        if not single_title:
            seen = {band["slug"] for band in bands}
            bands += [band for band in in_title if band["slug"] not in seen]

        unknown = [
            {"name": band["name"], "key": name_key(band["name"]), "is_title": False}
            for band in bands
            if not (band["match"] and band["match"]["event_ids"])
            and name_key(band["name"]) not in self.cleared
        ]
        covered = self.known_words.union(
            *(_words(band["name"]) for band in bands),
            _words(rec.venue_name),
            _words(rec.city),
        )

        def unread(text):
            # A bracket that says where a band is from is read; others count.
            text = re.sub(
                r"[(\[]([^)\]]*)[)\]]",
                lambda m: (
                    " "
                    if acts.classify_from_tags(Counter([m[1].upper()]))[0] != "unknown"
                    or m[1].strip().upper() in acts.COUNTRY_AND_CANTON_CODES
                    else f" {m[1]} "
                ),
                text,
            )
            return [
                word
                for word in _words(text)
                if len(word) > 1 and not word.isdigit() and word not in covered
            ]

        left = unread(rec.performers or "")
        title_left = unread(title)
        if title_left and single_title:
            key = _title_key(title)
            if key not in self.history["titles"] and key not in self.cleared:
                unknown.append({"name": title, "key": key, "is_title": True})
        elif title_left:
            left += [word for word in title_left if word not in left]
        return bands, unknown, left

    @staticmethod
    def _without_place(rec, title):
        """Titles from metalgigs end in " – Schüür, Luzern – 29.12.2026"."""
        venue = " ".join((rec.venue_name or "").split())
        if venue:
            title = re.sub(
                rf"\s[–—-]\s+{re.escape(venue)}\b.*$", "", title, flags=re.IGNORECASE
            )
        return re.sub(r"\s[–—-]\s+\d{1,2}\.\d{1,2}\.\d{4}\s*$", "", title)

    def _origin(self, band):
        """What is stored about a band, else what its line-up tag says."""
        if band["match"] and band["match"]["origin"] != "unknown":
            return band["match"]["origin"]
        stored = self.origins.get(band["slug"], "unknown")
        return stored if stored != "unknown" else band["tag_origin"]

    def _same_night(self, rec, bands):
        """A copy of this show the calendar has under another title."""
        slugs = {band["slug"] for band in bands}
        day = datetime.combine(rec.start_date, time.min)
        for event in Event.query.filter(
            Event.date >= day, Event.date < day + timedelta(days=1)
        ):
            if slugs & {slugify(n) for n, _tags in acts.split_lineup(event.acts)}:
                return event.name
        return None

    def check(self, rec):
        from diytracker.services.queue_approval import find_venue

        blocked = self._blocked_names(rec)
        if blocked:
            return Verdict(
                BLOCKED,
                [
                    (
                        "blocked",
                        _("On the blocklist: %(names)s", names=", ".join(blocked)),
                    )
                ],
            )

        why = []
        day = rec.start_date
        if not day or day < self.today or day > self.today + timedelta(MAX_DAYS_AHEAD):
            why.append(("date", _("no usable date")))
        if normalise_event_status(rec.event_status) != "scheduled":
            why.append(("status", _("cancelled or postponed")))
        if not (rec.venue_name or "").strip():
            why.append(("venue", _("no venue")))

        keys = _genre_keys(rec.styles)
        genre_rate = (
            sum(_rate(self.history["genres"].get(key)) for key in keys) / len(keys)
            if keys
            else 0
        )
        if not keys:
            why.append(("genre", _("no genre")))
        elif genre_rate < MIN_GENRE_RATE:
            why.append(("genre", _("genres that are rarely approved")))
        venue_rate = _rate(self.history["venues"].get(normalize_name(rec.venue_name)))
        if venue_rate < MIN_VENUE_RATE:
            why.append(("venue_rate", _("venue that is new or rarely approved")))

        bands, unknown, unread = self._bands(rec)
        if unread:
            why.append(
                (
                    "unread",
                    _(
                        "line-up not fully readable: %(words)s",
                        words=" ".join(unread[:8]),
                    ),
                )
            )
        if unknown:
            why.append(
                (
                    "unknown",
                    _(
                        "not checked yet: %(names)s",
                        names=", ".join(item["name"] for item in unknown),
                    ),
                )
            )
        # Event names ("not_a_band") in a line-up count neither way.
        origins = [self._origin(band) for band in bands]
        origins = [origin for origin in origins if origin != "not_a_band"]
        asked = {item["key"] for item in unknown}
        undecided = [
            {"name": band["name"], "key": name_key(band["name"]), "is_title": False}
            for band in bands
            if self._origin(band) == "unknown" and name_key(band["name"]) not in asked
        ]
        local = origins.count("local")
        if not local:
            why.append(("no_local", _("no local band")))
        elif self._is_large(rec) and local * 2 < len(origins):
            why.append(("few_local", _("large house with less than half local bands")))

        # The remaining checks query per row, so only for what got this far.
        if not why:
            venue, _candidates = find_venue(
                rec.venue_name, rec.city, rec.postal_code, rec.street_address
            )
            if venue is None:
                why.append(("venue", _("venue not certain")))
            copies = [
                match["title"]
                for match in find_duplicate_matches(
                    day, rec.city, rec.venue_name, rec.title, exclude_scraped_id=rec.id
                )
                if is_strong_match(match)
            ]
            copy = copies[0] if copies else self._same_night(rec, bands)
            if copy or rec.needs_review:
                why.append(
                    ("duplicate", _("possible duplicate: %(title)s", title=copy or "?"))
                )
        if why:
            verdict = Verdict(HOLD, why, unknown, undecided, "unknown" in origins)
            if verdict.only_names_missing:
                verdict.outcome = FLAG
            return verdict
        return Verdict(
            APPROVE,
            [
                (
                    "ok",
                    _(
                        "%(local)d of %(total)d bands local, all checked; "
                        "genre %(genre)d%%, venue %(venue)d%%",
                        local=local,
                        total=len(origins),
                        genre=round(genre_rate * 100),
                        venue=round(venue_rate * 100),
                    ),
                )
            ],
        )


# --- Running it ---------------------------------------------------------------


def pending_rows(today=None):
    today = today or datetime.now().date()
    return (
        ScrapedEvent.query.filter(
            ScrapedEvent.status == ScrapedEvent.STATUS_PENDING,
            ScrapedEvent.needs_review.is_(False),
            ScrapedEvent.start_date >= today,
        )
        .order_by(ScrapedEvent.start_date, ScrapedEvent.id)
        .all()
    )


def note_decision(rec, screener=None):
    """Store what auto-approval would have said about a row an admin is about
    to resolve. Must run before the decision is staged: afterwards the show's
    own bands would count as known.
    """
    if mode() == OFF or rec.auto_verdict:
        return
    rec.auto_verdict = (screener or Screener()).check(rec).outcome


def publish_approved():
    """Publish every pending row that clears the gates. Returns how many.

    Does nothing unless AUTO_APPROVE is "on". One transaction per show, each
    checked against what the previous one put on the calendar.
    """
    from diytracker.services import queue_approval

    if mode() != ON:
        return 0
    count = 0
    for rec_id in [rec.id for rec in pending_rows()]:
        try:
            with unit_of_work():
                rec = db.session.get(ScrapedEvent, rec_id)
                verdict = Screener().check(rec)
                if verdict.outcome != APPROVE:
                    continue
                rec.auto_verdict = PUBLISHED
                outcome = queue_approval.approve(
                    rec,
                    queue_approval.ApprovalValues.from_staged(rec),
                    ACTOR,
                    same_date_confirmed=True,
                )
                if not isinstance(outcome, queue_approval.Approved):
                    rec.auto_verdict = None
                    continue
            count += 1
        except Exception:
            log.exception("Auto-approval failed for queue entry %s", rec_id)
    return count


def trial_summary():
    """How far admins agreed: {outcome: {"published": n, "rejected": n}}."""
    summary = {
        o: {"published": 0, "rejected": 0} for o in (APPROVE, FLAG, HOLD, BLOCKED)
    }
    for outcome, status, count in (
        db.session.query(
            ScrapedEvent.auto_verdict, ScrapedEvent.status, db.func.count()
        )
        .filter(ScrapedEvent.auto_verdict.in_(list(summary)))
        .group_by(ScrapedEvent.auto_verdict, ScrapedEvent.status)
    ):
        if status in summary[outcome]:
            summary[outcome][status] = count
    return summary


# --- The lists ------------------------------------------------------------------


def list_name(kind, name, verdict, actor, note=None):
    """Put *name* on a list, replacing an earlier verdict on it. Returns the
    row, or None when the name has no letters or digits to go by.
    """
    if kind not in ScreenedName.KINDS or verdict not in ScreenedName.VERDICTS:
        raise ValueError(f"unknown kind or verdict: {kind!r}, {verdict!r}")
    name = " ".join((name or "").split())[:200]
    key = name_key(name)[:200]
    if not key:
        return None
    row = ScreenedName.query.filter_by(kind=kind, key=key).first()
    if row is None:
        row = ScreenedName(kind=kind, key=key)
        db.session.add(row)
    row.name, row.verdict = name, verdict
    row.note = (note or "").strip()[:300] or None
    db.session.flush()
    record(f"screening.{verdict}", "screened_name", row.id, actor, f"{kind} {name!r}")
    return row


def clear_name(name, origin, actor, *, is_title=False):
    """An admin looked at *name* and it is fine. *origin*: an acts.ORIGINS
    value, stored for the band directory too. Refuses (None) a blocked name.
    """
    key = _title_key(name) if is_title else name_key(name)
    if (
        not key
        or ScreenedName.query.filter_by(
            kind="band", key=key, verdict=ScreenedName.BLOCKED
        ).first()
    ):
        return None
    row = list_name("band", name, ScreenedName.CLEARED, actor)
    row.key = key
    if not is_title:
        acts.set_origin(slugify(name), origin, "admin", name=name)
    return row


def unlist(row, actor):
    record(
        "screening.remove",
        "screened_name",
        row.id,
        actor,
        f"{row.kind} {row.name!r} was {row.verdict}",
    )
    db.session.delete(row)
