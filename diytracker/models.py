import secrets
import sqlite3
import uuid
from datetime import UTC, datetime, timedelta

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import MetaData
from sqlalchemy import event as sa_event
from sqlalchemy.engine import Engine
from werkzeug.security import check_password_hash, generate_password_hash

from diytracker.utils import ALLOWED_VENUE_CANTONS

# Named constraints, so Alembic migrations can refer to them (SQLite can only
# drop or change a constraint by rebuilding the table, which needs its name).
# The ix_ pattern is SQLAlchemy's default and matches the existing indexes.
# No "uq" entry: the existing UNIQUE(...) clauses are unnamed, and SQLite
# reflects them without a name, so named ones in the models would look like
# new constraints to every autogenerate. A new unique belongs in a named
# unique Index, as Submitter and ScrapedEvent do.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

db = SQLAlchemy(metadata=MetaData(naming_convention=NAMING_CONVENTION))


def utcnow():
    """Naive UTC now — for *audit* columns (created_at, updated_at, first_seen,
    last_seen, token expiries), which store UTC.

    Not for wall-clock columns. Event.date/Event.doors/Event.end_date hold the
    local Swiss time a show actually starts, exactly as entered, and must be
    compared against datetime.now() — comparing them to this would treat every
    event as ending an hour or two late.
    """
    return datetime.now(UTC).replace(tzinfo=None)


@sa_event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_connection, _connection_record):
    # WAL + busy timeout so concurrent gunicorn workers don't hit
    # "database is locked" on simultaneous writes. foreign_keys is off by
    # default in SQLite and must be enabled per connection; without it a
    # venue delete can orphan events (event.venue becomes None and the
    # event page 500s).
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


class Event(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    # Duplicates are found by services.ingest_dedup.find_calendar_duplicates;
    # the stored event_hash it replaced was dropped in migration 0002.
    name = db.Column(db.String(100), nullable=False)
    date = db.Column(db.DateTime, nullable=False, index=True)
    venue_id = db.Column(
        db.Integer, db.ForeignKey("venue.id"), nullable=False, index=True
    )
    venue = db.relationship("Venue", backref=db.backref("events", lazy=True))
    ticket_price = db.Column(db.String(50), nullable=False)
    ticket_link = db.Column(db.String(200), nullable=True)
    doors = db.Column(db.Time, nullable=False)  # Storing door time as 24-hour format
    end_date = db.Column(db.Date, nullable=True)
    is_festival = db.Column(db.Boolean, nullable=False, default=False)
    acts = db.Column(db.Text, nullable=True)
    description = db.Column(db.Text, nullable=True)
    source_url = db.Column(db.String(300), nullable=True)
    flyer = db.Column(db.String(200), nullable=True)  # File path to the uploaded flyer
    submitter_id = db.Column(db.Integer, db.ForeignKey("submitter.id"), nullable=True)
    submitter = db.relationship("Submitter", backref=db.backref("events", lazy=True))
    label_id = db.Column(
        db.Integer, db.ForeignKey("label.id"), nullable=True, index=True
    )
    label = db.relationship("Label", backref=db.backref("events", lazy=True))
    # scheduled/cancelled/postponed — drives schema.org eventStatus and the
    # visible badge on the event page.
    status = db.Column(db.String(20), nullable=False, default="scheduled")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    # The event's genres, in the order they were given. Set them with
    # genre_catalog.set_event_genres(); read them through the properties below.
    genre_links = db.relationship(
        "EventGenre",
        order_by="EventGenre.position",
        cascade="all, delete-orphan",
        lazy="selectin",
        back_populates="event",
    )

    @property
    def is_past(self):
        """Whether the event's last day is over. The same whole-day rule as
        services.events.upcoming_filter(), for a loaded event.
        """
        return (self.end_date or self.date.date()) < datetime.now().date()

    @property
    def genres(self):
        return [link.genre for link in self.genre_links]

    @property
    def genre_names(self):
        """The genres as display text: "Punk, Hardcore"."""
        return ", ".join(link.genre.name for link in self.genre_links)

    @property
    def parent_genre_names(self):
        """The parent genres, in the taxonomy's display order, "Other" last."""
        # Lazy import: genre_catalog imports these models.
        from diytracker.services.genre_catalog import parents_of

        return parents_of(self.genres)

    # The event's tags ("all ages", "benefit"), in the order they were given.
    # Set them with tags.set_event_tags(); read them through `tags`.
    tag_links = db.relationship(
        "EventTag",
        order_by="EventTag.position",
        cascade="all, delete-orphan",
        lazy="selectin",
        back_populates="event",
    )

    @property
    def tags(self):
        return [link.tag for link in self.tag_links]

    def __repr__(self):
        return f"<Event {self.id}: {self.name} @ {self.date} added by {self.submitter}>"


class EventGenre(db.Model):
    """One genre of one event. Deleting the event deletes its links; a genre
    still linked to events can't be deleted (merge it instead).
    """

    __tablename__ = "event_genre"

    event_id = db.Column(
        db.Integer, db.ForeignKey("event.id", ondelete="CASCADE"), primary_key=True
    )
    genre_id = db.Column(
        db.Integer,
        db.ForeignKey("genre.id", ondelete="RESTRICT"),
        primary_key=True,
        index=True,
    )
    position = db.Column(db.Integer, nullable=False)
    event = db.relationship("Event", back_populates="genre_links")
    genre = db.relationship("Genre", lazy="joined")


class Tag(db.Model):
    """A free-form event tag, next to the genres: "all ages", "benefit",
    "free entry". Anyone logged in can create one by typing it into the event
    form; the creator (if unused) or an admin can delete it, and admins
    rename and merge them on /genres. Names never contain , or ; (they are
    the separators wherever tags are written as text).
    """

    id = db.Column(db.Integer, primary_key=True)
    __table_args__ = (db.Index("ux_tag_name", "name", unique=True),)

    name = db.Column(db.String(50), nullable=False)
    added_by_id = db.Column(db.Integer, db.ForeignKey("submitter.id"), nullable=True)
    added_by = db.relationship("Submitter", backref=db.backref("tags_added", lazy=True))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __repr__(self):
        return f"<Tag {self.id}: {self.name}>"


class TagAlias(db.Model):
    """A tag name that was merged into another tag; see GenreAlias. key is
    the old name casefolded, as tags are matched.
    """

    __tablename__ = "tag_alias"

    key = db.Column(db.String(50), primary_key=True)
    tag_id = db.Column(
        db.Integer, db.ForeignKey("tag.id", ondelete="CASCADE"), nullable=False
    )
    tag = db.relationship("Tag")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class EventTag(db.Model):
    """One tag of one event. Deleting either side deletes the link."""

    __tablename__ = "event_tag"

    event_id = db.Column(
        db.Integer, db.ForeignKey("event.id", ondelete="CASCADE"), primary_key=True
    )
    tag_id = db.Column(
        db.Integer,
        db.ForeignKey("tag.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    position = db.Column(db.Integer, nullable=False)
    event = db.relationship("Event", back_populates="tag_links")
    tag = db.relationship("Tag", lazy="joined")


class Venue(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    address = db.Column(db.String(200), nullable=True)
    city = db.Column(db.String(100), nullable=False)
    # A canton code, or NULL when unknown. Only Swiss cantons and LI: the
    # calendar covers Switzerland, and venues elsewhere are refused at ingest
    # and at venue creation (services/venue.py) as well as here.
    canton = db.Column(db.String(100), nullable=True)
    plz = db.Column(db.String(10), nullable=False)
    coords = db.Column(db.String(50), nullable=True)
    accessibility_token = db.Column(
        db.String(64), nullable=True, unique=True, index=True
    )
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.CheckConstraint(
            "canton IS NULL OR canton IN ("
            + ", ".join(f"'{code}'" for code in sorted(ALLOWED_VENUE_CANTONS))
            + ")",
            name="canton",
        ),
    )

    def generate_accessibility_token(self):
        self.accessibility_token = secrets.token_urlsafe(32)
        return self.accessibility_token

    def __repr__(self):
        return f"<Venue {self.id}: {self.name} in {self.city}>"


class VenueAccessibility(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    venue_id = db.Column(
        db.Integer, db.ForeignKey("venue.id"), nullable=False, unique=True
    )
    updated_at = db.Column(db.DateTime, nullable=False)

    # Mobility & Wheelchair
    step_free_entrance = db.Column(db.String(20), nullable=True)  # yes/partial/no
    step_free_entrance_notes = db.Column(db.Text, nullable=True)
    step_free_interior = db.Column(db.String(20), nullable=True)  # yes/partial/no
    accessible_toilet = db.Column(db.String(20), nullable=True)  # yes/partial/no
    accessible_toilet_notes = db.Column(db.Text, nullable=True)
    wheelchair_spaces = db.Column(db.String(5), nullable=True)  # yes/no
    wheelchair_spaces_count = db.Column(db.Integer, nullable=True)
    floor_surface = db.Column(db.String(50), nullable=True)

    # Sensory, Epilepsy & Autism
    strobe_lights = db.Column(db.String(20), nullable=True)  # never/sometimes/regularly
    strobe_warning = db.Column(db.String(20), nullable=True)  # always/sometimes/never
    smoke_machines = db.Column(
        db.String(20), nullable=True
    )  # never/sometimes/regularly
    sound_level = db.Column(db.String(20), nullable=True)
    quiet_space = db.Column(db.String(5), nullable=True)  # yes/no
    earplugs_available = db.Column(db.String(5), nullable=True)  # yes/no
    sensory_friendly_events = db.Column(
        db.String(20), nullable=True
    )  # yes/sometimes/no

    # Hearing
    hearing_loop = db.Column(db.String(20), nullable=True)  # yes/no/unknown
    sign_language = db.Column(db.String(20), nullable=True)  # sometimes/rarely/never

    # Medical
    medication_fridge = db.Column(db.String(20), nullable=True)  # yes/no/ask_staff
    first_aid_kit = db.Column(db.String(5), nullable=True)  # yes/no
    aed_on_site = db.Column(db.String(20), nullable=True)  # yes/no/unknown

    # General / Social
    accessible_parking = db.Column(db.String(20), nullable=True)  # yes/nearby/no
    public_transport_notes = db.Column(db.Text, nullable=True)
    gender_neutral_toilets = db.Column(db.String(5), nullable=True)  # yes/no
    seating_areas = db.Column(db.String(5), nullable=True)  # yes/no
    guide_dogs_welcome = db.Column(db.String(5), nullable=True)  # yes/no
    quiet_entrance = db.Column(db.String(5), nullable=True)  # yes/no
    additional_notes = db.Column(db.Text, nullable=True)

    # Set when we took the info from a public source; NULL when the venue
    # filled it in itself. See services/venue_accessibility.py.
    source_url = db.Column(db.String(300), nullable=True)
    source_checked = db.Column(db.Date, nullable=True)

    venue = db.relationship("Venue", backref=db.backref("accessibility", uselist=False))


class VenueProfile(db.Model):
    """What a venue says about itself on its page, all optional. The option
    fields hold keys from services/venue_profiles.OPTIONS; a blank status
    means nobody has checked. Written only through that module.
    """

    id = db.Column(db.Integer, primary_key=True)
    venue_id = db.Column(
        db.Integer, db.ForeignKey("venue.id", ondelete="CASCADE"), nullable=False
    )
    website = db.Column(db.String(300), nullable=True)
    link_social_1 = db.Column(db.String(300), nullable=True)
    link_social_2 = db.Column(db.String(300), nullable=True)
    description = db.Column(db.Text, nullable=True)
    image = db.Column(db.String(200), nullable=True)  # same convention as Event.flyer
    venue_type = db.Column(db.String(20), nullable=True)
    capacity = db.Column(db.Integer, nullable=True)
    status = db.Column(db.String(20), nullable=True)
    status_note = db.Column(db.String(200), nullable=True)  # "moved to ..."
    payment = db.Column(db.String(20), nullable=True)
    age_limit = db.Column(db.String(20), nullable=True)
    awareness_team = db.Column(db.String(20), nullable=True)
    food = db.Column(db.String(20), nullable=True)
    getting_home = db.Column(db.String(300), nullable=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    venue = db.relationship("Venue", backref=db.backref("profile", uselist=False))

    __table_args__ = (db.Index("ux_venue_profile_venue_id", "venue_id", unique=True),)


class Submitter(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(100), nullable=False)
    submission_code = db.Column(db.String(100), unique=True, nullable=True)
    password_hash = db.Column(db.String(256), nullable=True)
    is_admin = db.Column(db.Boolean, nullable=False, default=False)
    is_promoter = db.Column(db.Boolean, nullable=False, default=False)
    # May publish events (/submit) and add genres/tags. Off for new accounts:
    # an account made only so a band can edit its page must not be able to
    # put events on the live calendar. Admins and promoters pass regardless
    # (see may_submit). Admins create accounts on /admin/accounts
    # (services/accounts.py), which sets this from the account type.
    can_submit = db.Column(
        db.Boolean, nullable=False, default=False, server_default=db.text("0")
    )
    invite_token = db.Column(db.String(64), nullable=True)
    invite_token_expiry = db.Column(db.DateTime, nullable=True)
    # Opt-out email when an admin edits an event carrying one of the user's
    # labels. Default on: the userbase is tiny and invited.
    notify_label_events = db.Column(
        db.Boolean, nullable=False, default=True, server_default=db.text("1")
    )

    # Unique indexes rather than UNIQUE constraints: that is how production
    # has them, and an index can be added without rebuilding the table.
    __table_args__ = (
        db.Index("ux_submitter_email", "email", unique=True),
        db.Index("ux_submitter_invite_token", "invite_token", unique=True),
    )

    def __init__(self, email, submission_code=None):
        self.email = email
        self.submission_code = submission_code or str(uuid.uuid4())

    @property
    def may_submit(self):
        return self.can_submit or self.is_admin or self.is_promoter

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        if not self.password_hash:
            return False
        return check_password_hash(self.password_hash, password)

    def generate_invite_token(self):
        self.invite_token = secrets.token_urlsafe(32)
        self.invite_token_expiry = utcnow() + timedelta(days=7)
        return self.invite_token

    def clear_invite_token(self):
        self.invite_token = None
        self.invite_token_expiry = None

    def __repr__(self):
        return f"{self.email} ({self.submission_code})"


class Label(db.Model):
    """A record label / collective owned by a promoter account. Events can
    optionally carry a label; each label gets a public /label/<slug>/ page.
    """

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, unique=True)
    # Stored (not derived like genre slugs): names are arbitrary user input,
    # so collisions get -2/-3 suffixes at write time. Regenerated on rename.
    slug = db.Column(db.String(120), nullable=False, unique=True, index=True)
    logo = db.Column(db.String(200), nullable=True)  # same convention as Event.flyer
    # Plain text, shown on the public label page's hero header.
    description = db.Column(db.Text, nullable=True)
    # Public profile links, all optional; URLs are SafeLink-validated at the
    # form and re-checked with is_safe_link() before rendering.
    website = db.Column(db.String(300), nullable=True)
    link_social_1 = db.Column(db.String(300), nullable=True)
    link_social_2 = db.Column(db.String(300), nullable=True)
    contact_email = db.Column(db.String(200), nullable=True)
    promoter_id = db.Column(db.Integer, db.ForeignKey("submitter.id"), nullable=False)
    promoter = db.relationship("Submitter", backref=db.backref("labels", lazy=True))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    def __repr__(self):
        return f"<Label {self.id}: {self.name} ({self.slug})>"


class PageText(db.Model):
    """Admin-editable intro paragraph for a landing page, one row per locale.
    kind is 'canton' or 'genre'; key is the page slug (zuerich, metal, ...).
    Lookup falls back to the default locale; no row means no paragraph.
    """

    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(20), nullable=False)
    key = db.Column(db.String(120), nullable=False)
    locale = db.Column(db.String(5), nullable=False)
    text = db.Column(db.Text, nullable=False)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.UniqueConstraint("kind", "key", "locale", name="ux_page_text"),
    )

    def __repr__(self):
        return f"<PageText {self.kind}/{self.key} [{self.locale}]>"


class Genre(db.Model):
    """One genre in the catalog. Events link to it through event_genre.

    Rows with added_by_id NULL are the curated seed set (only admins may
    delete them); user-added rows may be deleted by their creator or an
    admin, as long as no event uses them. Unlisted rows are genres that came
    in with an event (a submission, a scrape, the 0004 migration) and haven't
    been reviewed: events keep them, but the picker doesn't offer them.
    """

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, unique=True)
    added_by_id = db.Column(db.Integer, db.ForeignKey("submitter.id"), nullable=True)
    added_by = db.relationship(
        "Submitter", backref=db.backref("genres_added", lazy=True)
    )
    listed = db.Column(db.Boolean, nullable=False, default=True, server_default="1")
    # The parent genre this one files under on the calendar filter and the
    # landing pages. NULL means unassigned: it resolves to "Other".
    parent_id = db.Column(
        db.Integer,
        db.ForeignKey("parent_genre.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    parent = db.relationship(
        "ParentGenre", backref=db.backref("genres", lazy=True, passive_deletes=True)
    )
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __repr__(self):
        return f"<Genre {self.id}: {self.name}>"


class GenreAlias(db.Model):
    """A spelling that was merged into a genre on /genres. Without it the
    next scrape or submission still spelling it the old way missed the
    catalog and re-created the merged-away genre. key is loose_key() of the
    old name; a catalog row with the same key always wins over an alias.
    """

    __tablename__ = "genre_alias"

    key = db.Column(db.String(100), primary_key=True)
    genre_id = db.Column(
        db.Integer, db.ForeignKey("genre.id", ondelete="CASCADE"), nullable=False
    )
    genre = db.relationship("Genre")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class ParentGenre(db.Model):
    """A top-level genre: a calendar filter tag and a /genre/<slug>/ landing
    page. Admin-managed (add, rename, delete, reorder). "Other" is not a row:
    it is the fixed fallback for tokens without an assigned parent.
    """

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), nullable=False, unique=True)
    slug = db.Column(db.String(60), nullable=False, unique=True)
    position = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __repr__(self):
        return f"<ParentGenre {self.id}: {self.name}>"


class Act(db.Model):
    """The stored origin of a band from the line-ups, keyed by its slug.

    Acts themselves aren't rows: services/acts.py parses them out of
    Event.acts at read time. A row records a decision about one: whether it
    is local (Switzerland, Liechtenstein, border region) and so gets a
    /bands/<slug>/ page, plus the display spelling. source says who decided:
    "tag" (the line-up said "(CH)"), "research" (the imported list) or
    "admin"; a weaker source never overwrites a stronger one.
    """

    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(120), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    origin = db.Column(
        db.String(10), nullable=False, default="unknown"
    )  # see acts.ORIGINS
    place = db.Column(db.String(100), nullable=True)
    source = db.Column(db.String(10), nullable=False)
    evidence = db.Column(db.String(300), nullable=True)
    # Set when this slug is another spelling of a band ("The Goodbye Jonnys"
    # → "the-goodbye-johnnys"): its shows count for that band, and its URL
    # redirects there. origin is then ignored.
    alias_of = db.Column(db.String(120), nullable=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (db.Index("ux_act_slug", "slug", unique=True),)

    def __repr__(self):
        return f"<Act {self.slug}: {self.origin} ({self.source})>"


class BandMember(db.Model):
    """An account allowed to edit one band's page. Granted by an admin on
    /admin/bands; an account can hold several bands and a band several
    accounts. Admins can edit every band without a row here.
    """

    id = db.Column(db.Integer, primary_key=True)
    act_id = db.Column(
        db.Integer, db.ForeignKey("act.id", ondelete="CASCADE"), nullable=False
    )
    submitter_id = db.Column(
        db.Integer, db.ForeignKey("submitter.id", ondelete="CASCADE"), nullable=False
    )
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)  # UTC

    act = db.relationship("Act")
    submitter = db.relationship(
        "Submitter",
        backref=db.backref("band_memberships", lazy=True, passive_deletes=True),
    )

    __table_args__ = (
        db.Index("ux_band_member_act_submitter", "act_id", "submitter_id", unique=True),
    )


class BandProfile(db.Model):
    """What a band wrote about itself for its /bands/<slug>/ page: bio,
    images, theme, and which optional sections show. The shows, flyers and
    venues on the page still come from the line-ups.

    theme is JSON, validated against services/bands.THEME_FIELDS on every
    write and again on read, so a bad value can never reach a <style>.
    """

    id = db.Column(db.Integer, primary_key=True)
    act_id = db.Column(
        db.Integer, db.ForeignKey("act.id", ondelete="CASCADE"), nullable=False
    )
    bio = db.Column(db.Text, nullable=True)
    logo = db.Column(db.String(200), nullable=True)  # same convention as Event.flyer
    header_image = db.Column(db.String(200), nullable=True)
    theme = db.Column(db.Text, nullable=True)
    show_flyer_wall = db.Column(
        db.Boolean, nullable=False, default=True, server_default=db.text("1")
    )
    show_calendar_feed = db.Column(
        db.Boolean, nullable=False, default=True, server_default=db.text("1")
    )
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    act = db.relationship("Act")
    blocks = db.relationship(
        "BandBlock",
        order_by="BandBlock.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy=True,
    )

    __table_args__ = (db.Index("ux_band_profile_act_id", "act_id", unique=True),)


class BandBlock(db.Model):
    """One entry in a band page's link list, in display order: a link
    button, a section heading, a divider, or a click-to-load player embed.
    url is SafeLink-checked for links; for embeds it is the player URL
    services/bands.embed_src() derived from what the band pasted.
    """

    id = db.Column(db.Integer, primary_key=True)
    profile_id = db.Column(
        db.Integer,
        db.ForeignKey("band_profile.id", ondelete="CASCADE"),
        nullable=False,
    )
    position = db.Column(db.Integer, nullable=False)
    kind = db.Column(db.String(10), nullable=False)  # see bands.BLOCK_KINDS
    label = db.Column(db.String(120), nullable=True)
    url = db.Column(db.String(500), nullable=True)

    __table_args__ = (
        db.Index("ix_band_block_profile_position", "profile_id", "position"),
    )


class UrlRedirect(db.Model):
    """A venue or event page that no longer exists and the one that replaced
    it: a merged-away venue points at the venue it was merged into, a deleted
    duplicate event at the event that stayed. The page routes 301 old IDs here
    so the old URL's ranking and links carry over. old_id/new_id are not
    foreign keys: the old row is gone by design. Written via
    services/redirects.py, which keeps chains collapsed (A→B, B→C becomes
    A→C, B→C).
    """

    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(10), nullable=False)  # "venue" | "event"
    old_id = db.Column(db.Integer, nullable=False)
    new_id = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)  # UTC

    __table_args__ = (
        db.Index("ux_url_redirect_kind_old_id", "kind", "old_id", unique=True),
    )

    def __repr__(self):
        return f"<UrlRedirect {self.kind} {self.old_id} -> {self.new_id}>"


class GenreSlugRedirect(db.Model):
    """A landing-page slug a parent genre used before a rename; the genre
    page 301s it to the parent's current slug.
    """

    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(60), nullable=False, unique=True)
    parent_id = db.Column(
        db.Integer,
        db.ForeignKey("parent_genre.id", ondelete="CASCADE"),
        nullable=False,
    )
    parent = db.relationship(
        "ParentGenre",
        backref=db.backref("old_slugs", lazy=True, passive_deletes=True),
    )


class ScrapedEvent(db.Model):
    """Database model storing events scraped from external sources."""

    # Primary key
    id = db.Column(db.Integer, primary_key=True)

    # Scraped metadata
    source = db.Column(db.String(20), nullable=True)
    url = db.Column(db.String(300), nullable=True)
    title = db.Column(db.String(200), nullable=True)
    performers = db.Column(db.Text, nullable=True)
    styles = db.Column(db.String(200), nullable=True)
    description = db.Column(db.Text, nullable=True)
    start_date = db.Column(db.Date, nullable=True)
    end_date = db.Column(db.Date, nullable=True)
    doors_open = db.Column(db.Time, nullable=True)
    start_time = db.Column(db.Time, nullable=True)
    venue_name = db.Column(db.String(200), nullable=True)
    street_address = db.Column(db.String(200), nullable=True)
    city = db.Column(db.String(100), nullable=True)
    region = db.Column(db.String(100), nullable=True)
    postal_code = db.Column(db.String(20), nullable=True)
    ticket_price = db.Column(db.String(50), nullable=True)
    ticket_currency = db.Column(db.String(10), nullable=True)
    ticket_url = db.Column(db.String(300), nullable=True)
    organizer = db.Column(db.String(200), nullable=True)
    event_status = db.Column(db.String(100), nullable=True)

    # Multi-source ingest: flyer image + identity for sources without URLs
    flyer = db.Column(db.String(200), nullable=True)  # File path to the stored flyer
    source_id = db.Column(db.String(64), nullable=True)  # Stable per-source record id
    submitter = db.Column(db.String(200), nullable=True)  # Who posted it at the source

    __table_args__ = (
        db.Index("ux_scraped_event_url", "url", unique=True),
        db.Index(
            "ux_scraped_event_source_source_id", "source", "source_id", unique=True
        ),
    )

    # Resolution tracking. status is authoritative: 'pending' (in the queue),
    # 'published' (approved into an Event) or 'rejected' (removed without
    # publishing, optionally with a reason). approved_at is the resolution
    # time for both outcomes.
    STATUS_PENDING = "pending"
    STATUS_PUBLISHED = "published"
    STATUS_REJECTED = "rejected"

    status = db.Column(
        db.String(20),
        nullable=False,
        default=STATUS_PENDING,
        server_default=STATUS_PENDING,
        index=True,
    )
    reject_reason = db.Column(db.String(300), nullable=True)
    # When the row was resolved, either way (published or rejected). An audit
    # column like created_at, so naive UTC from utcnow(); rows resolved before
    # this was fixed hold local time.
    approved_at = db.Column(db.DateTime, nullable=True)
    approved_event_id = db.Column(db.Integer, db.ForeignKey("event.id"), nullable=True)

    # Stricter dedup for messy sources (konzibot): flagged when the event
    # collides on date + city/venue/title with something already on the
    # calendar or in the queue. Stays in the queue but is marked as a possible
    # duplicate so an admin looks twice before approving. review_reason holds a
    # human-readable summary of what it collided with, captured at ingest time.
    needs_review = db.Column(
        db.Boolean, nullable=False, default=False, server_default=db.text("0")
    )
    review_reason = db.Column(db.String(300), nullable=True)
    # What services/auto_approval.py would have said when an admin resolved
    # the row ("approve", "flag", "hold", "blocked"), or "published" when it resolved
    # the row itself. Blank while pending and for rows from before it existed.
    auto_verdict = db.Column(db.String(10), nullable=True)

    # Metadata. server_default rather than default=utcnow because these rows are
    # also written by bulk inserts that bypass the ORM; SQLite's now() is UTC
    # too, so the stored value means the same thing either way.
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.now())

    def __repr__(self):
        return f"<ScrapedEvent {self.id}: {self.title} on {self.start_date}>"


class ScreenedName(db.Model):
    """A band, venue or organizer an admin has judged, for auto-approval
    (services/auto_approval.py). "blocked" names always stop a show, for any
    problem with them; "large" houses and promoters need more local bands;
    "cleared" bands have been checked and are fine. The note is for admins
    only and never shown in public.
    """

    KINDS = ("band", "venue", "organizer")
    CLEARED, BLOCKED, LARGE = VERDICTS = ("cleared", "blocked", "large")

    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(10), nullable=False)
    key = db.Column(db.String(200), nullable=False)  # auto_approval.name_key()
    name = db.Column(db.String(200), nullable=False)
    verdict = db.Column(db.String(10), nullable=False)
    note = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)  # UTC

    __table_args__ = (
        db.Index("ux_screened_name_kind_key", "kind", "key", unique=True),
    )

    def __repr__(self):
        return f"<ScreenedName {self.kind} {self.key}: {self.verdict}>"


class SkippedUrl(db.Model):
    """URLs the scraper fetched and rejected (non-concert petzi rows, invalid
    payloads). Without a record of these, every scrape run re-downloads the
    same rejected pages; the scraper folds them into its known-URL set.
    """

    id = db.Column(db.Integer, primary_key=True)
    url = db.Column(db.String(300), nullable=False, unique=True)
    source = db.Column(db.String(20), nullable=True)
    reason = db.Column(db.String(200), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.now())

    def __repr__(self):
        return f"<SkippedUrl {self.url}: {self.reason}>"


class ScrapeSuspect(db.Model):
    """IPs flagged by services/scrape_detection.py as likely scrapers.
    Detection-only: rows are evidence for the admin view, nothing is blocked.
    """

    id = db.Column(db.Integer, primary_key=True)
    ip = db.Column(db.String(45), nullable=False, unique=True)  # v6 max length
    first_seen = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_seen = db.Column(db.DateTime, nullable=False, default=utcnow)
    score = db.Column(db.Float, nullable=False, default=0.0)
    request_count = db.Column(db.Integer, nullable=False, default=0)
    signals = db.Column(db.Text, nullable=True)  # JSON list of signal names
    user_agent = db.Column(db.String(300), nullable=True)
    sample_paths = db.Column(db.Text, nullable=True)  # JSON list of paths

    def __repr__(self):
        return f"<ScrapeSuspect {self.ip} score={self.score}>"


class IpHostname(db.Model):
    """Cached reverse-DNS answers for the admin traffic views.

    A PTR lookup is a network round trip, so the hosts breakdown would either
    block the TUI or hammer the resolver on every refresh. Answers are kept
    here instead, failures included: hostname NULL means "asked, no PTR", and
    checked_at (UTC, audit-column clock) is what makes an answer expire.
    """

    ip = db.Column(db.String(45), primary_key=True)  # v6 max length
    hostname = db.Column(db.String(255), nullable=True)
    checked_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __repr__(self):
        return f"<IpHostname {self.ip}: {self.hostname or '(none)'}>"


class EventDailyViews(db.Model):
    """Per-day hit/visitor counts for /events/<id>/ pages, distilled from
    nginx access logs by services/event_views.py on the analytics schedule.
    event_id is deliberately not a foreign key: log lines may reference
    events that were deleted later, and rows must outlive the log window
    (days that rotate out of the logs are never recomputed).
    """

    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, nullable=False, index=True)
    date = db.Column(db.Date, nullable=False)
    hits = db.Column(db.Integer, nullable=False, default=0)
    visitors = db.Column(db.Integer, nullable=False, default=0)  # distinct IPs

    __table_args__ = (
        db.UniqueConstraint("event_id", "date", name="ux_event_daily_views"),
    )

    def __repr__(self):
        return f"<EventDailyViews event={self.event_id} {self.date}: {self.hits}>"


class ActionLog(db.Model):
    """Append-only record of moderation and promoter actions, written via
    services/audit.py. target_id is deliberately not a foreign key: log
    rows must outlive the events, queue entries and labels they describe.
    actor is a snapshot (email, or "tui" for the admin tool) so the row
    stays readable after the account is deleted.
    """

    id = db.Column(db.Integer, primary_key=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)  # UTC
    actor_id = db.Column(db.Integer, db.ForeignKey("submitter.id"), nullable=True)
    actor = db.Column(db.String(200), nullable=False)
    action = db.Column(db.String(50), nullable=False, index=True)
    target_type = db.Column(db.String(20), nullable=False)
    target_id = db.Column(db.Integer, nullable=False, index=True)
    detail = db.Column(db.Text, nullable=True)

    def __repr__(self):
        return f"<ActionLog {self.action} {self.target_type}={self.target_id} by {self.actor}>"


class HelpAnswer(db.Model):
    """An answer sent through /contribute/, where anyone can help without a
    GitHub account. task is a key from services/help_tasks.TASKS; item names
    what the answer is about (a venue, a band) when the task has a list.
    Each answer is also mailed to the contact address; done_at is set by an
    admin once the answer is in the data, or dismissed.
    """

    id = db.Column(db.Integer, primary_key=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)  # UTC
    task = db.Column(db.String(40), nullable=False)
    item = db.Column(db.String(200), nullable=True)
    answer = db.Column(db.Text, nullable=False)
    link = db.Column(db.String(300), nullable=True)
    name = db.Column(db.String(100), nullable=True)
    email = db.Column(db.String(200), nullable=True)
    locale = db.Column(db.String(5), nullable=False)
    done_at = db.Column(db.DateTime, nullable=True)  # UTC

    __table_args__ = (db.Index("ix_help_answer_done_at", "done_at"),)

    def __repr__(self):
        return f"<HelpAnswer {self.id}: {self.task}>"
