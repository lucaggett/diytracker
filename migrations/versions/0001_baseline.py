"""Baseline: the production schema as it stood on 2026-12-08.

Until then the schema came from `db.create_all()` plus one-shot ALTER scripts,
so production had drifted from the models. This revision is production's own
DDL, copied verbatim from its sqlite_master, so a database built from scratch
starts exactly where production was. Production itself is stamped at this
revision rather than running it; 0002 then brings both in line with the models.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-08
"""

from alembic import op

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None

STATEMENTS = [
    """
CREATE TABLE venue (
	id INTEGER NOT NULL,
	name VARCHAR(200) NOT NULL,
	address VARCHAR(200),
	city VARCHAR(100) NOT NULL,
	canton VARCHAR(100),
	plz VARCHAR(10) NOT NULL,
	coords VARCHAR(50), accessibility_token VARCHAR(64), updated_at DATETIME,
	PRIMARY KEY (id)
)
    """,
    """
CREATE TABLE submitter (
	id INTEGER NOT NULL,
	email VARCHAR(100) NOT NULL,
	submission_code VARCHAR(100), password_hash VARCHAR(256), is_admin BOOLEAN NOT NULL DEFAULT 0, invite_token VARCHAR(64), invite_token_expiry DATETIME, is_promoter BOOLEAN NOT NULL DEFAULT 0, notify_label_events BOOLEAN NOT NULL DEFAULT 1,
	PRIMARY KEY (id),
	UNIQUE (submission_code)
)
    """,
    """
CREATE TABLE event (
	id INTEGER NOT NULL,
	event_hash VARCHAR(100) NOT NULL,
	name VARCHAR(100) NOT NULL,
	date DATETIME NOT NULL,
	venue_id INTEGER NOT NULL,
	ticket_price VARCHAR(50) NOT NULL,
	ticket_link VARCHAR(200),
	doors TIME NOT NULL,
	genre VARCHAR(100),
	acts TEXT,
	flyer VARCHAR(200),
	submitter_id INTEGER, description TEXT, source_url VARCHAR(300), end_date DATE, is_festival BOOLEAN NOT NULL DEFAULT 0, parent_genres VARCHAR(200), status VARCHAR(20) NOT NULL DEFAULT 'scheduled', updated_at DATETIME, created_at DATETIME, label_id INTEGER REFERENCES label(id),
	PRIMARY KEY (id),
	UNIQUE (event_hash),
	FOREIGN KEY(venue_id) REFERENCES venue (id),
	FOREIGN KEY(submitter_id) REFERENCES submitter (id)
)
    """,
    """
CREATE TABLE scraped_event (
	id INTEGER NOT NULL,
	source VARCHAR(20),
	url VARCHAR(300),
	title VARCHAR(200),
	performers TEXT,
	styles VARCHAR(200),
	description TEXT,
	start_date DATE,
	end_date DATE,
	doors_open TIME,
	start_time TIME,
	venue_name VARCHAR(200),
	street_address VARCHAR(200),
	city VARCHAR(100),
	region VARCHAR(100),
	postal_code VARCHAR(20),
	ticket_price VARCHAR(50),
	ticket_currency VARCHAR(10),
	ticket_url VARCHAR(300),
	organizer VARCHAR(200),
	event_status VARCHAR(100),
	approved BOOLEAN NOT NULL,
	approved_at DATETIME,
	approved_event_id INTEGER,
	created_at DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL, flyer VARCHAR(200), source_id VARCHAR(64), submitter VARCHAR(200), needs_review BOOLEAN NOT NULL DEFAULT 0, review_reason VARCHAR(300), status VARCHAR(20) NOT NULL DEFAULT 'pending', reject_reason VARCHAR(300),
	PRIMARY KEY (id),
	FOREIGN KEY(approved_event_id) REFERENCES event (id)
)
    """,
    """
CREATE TABLE venue_accessibility (
	id INTEGER NOT NULL,
	venue_id INTEGER NOT NULL,
	updated_at DATETIME NOT NULL,
	step_free_entrance VARCHAR(20),
	step_free_entrance_notes TEXT,
	step_free_interior VARCHAR(20),
	accessible_toilet VARCHAR(20),
	accessible_toilet_notes TEXT,
	wheelchair_spaces VARCHAR(5),
	wheelchair_spaces_count INTEGER,
	floor_surface VARCHAR(50),
	strobe_lights VARCHAR(20),
	strobe_warning VARCHAR(20),
	smoke_machines VARCHAR(20),
	sound_level VARCHAR(20),
	quiet_space VARCHAR(5),
	earplugs_available VARCHAR(5),
	sensory_friendly_events VARCHAR(20),
	hearing_loop VARCHAR(20),
	sign_language VARCHAR(20),
	medication_fridge VARCHAR(20),
	first_aid_kit VARCHAR(5),
	aed_on_site VARCHAR(20),
	accessible_parking VARCHAR(20),
	public_transport_notes TEXT,
	gender_neutral_toilets VARCHAR(5),
	seating_areas VARCHAR(5),
	guide_dogs_welcome VARCHAR(5),
	quiet_entrance VARCHAR(5),
	additional_notes TEXT,
	PRIMARY KEY (id),
	UNIQUE (venue_id),
	FOREIGN KEY(venue_id) REFERENCES venue (id)
)
    """,
    """
CREATE TABLE skipped_url (
	id INTEGER NOT NULL,
	url VARCHAR(300) NOT NULL,
	source VARCHAR(20),
	reason VARCHAR(200),
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (url)
)
    """,
    """
CREATE TABLE scrape_suspect (
	id INTEGER NOT NULL,
	ip VARCHAR(45) NOT NULL,
	first_seen DATETIME NOT NULL,
	last_seen DATETIME NOT NULL,
	score FLOAT NOT NULL,
	request_count INTEGER NOT NULL,
	signals TEXT,
	user_agent VARCHAR(300),
	sample_paths TEXT,
	PRIMARY KEY (id),
	UNIQUE (ip)
)
    """,
    """
CREATE TABLE event_daily_views (
	id INTEGER NOT NULL,
	event_id INTEGER NOT NULL,
	date DATE NOT NULL,
	hits INTEGER NOT NULL,
	visitors INTEGER NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT ux_event_daily_views UNIQUE (event_id, date)
)
    """,
    """
CREATE TABLE label (
	id INTEGER NOT NULL,
	name VARCHAR(100) NOT NULL,
	slug VARCHAR(120) NOT NULL,
	logo VARCHAR(200),
	promoter_id INTEGER NOT NULL,
	created_at DATETIME,
	updated_at DATETIME NOT NULL, description TEXT, website VARCHAR(300), link_social_1 VARCHAR(300), link_social_2 VARCHAR(300), contact_email VARCHAR(200),
	PRIMARY KEY (id),
	UNIQUE (name),
	FOREIGN KEY(promoter_id) REFERENCES submitter (id)
)
    """,
    """
CREATE TABLE genre (
	id INTEGER NOT NULL,
	name VARCHAR(100) NOT NULL,
	added_by_id INTEGER,
	created_at DATETIME NOT NULL, parent_id INTEGER REFERENCES parent_genre(id) ON DELETE SET NULL,
	PRIMARY KEY (id),
	UNIQUE (name),
	FOREIGN KEY(added_by_id) REFERENCES submitter (id)
)
    """,
    """
CREATE TABLE page_text (
	id INTEGER NOT NULL,
	kind VARCHAR(20) NOT NULL,
	"key" VARCHAR(120) NOT NULL,
	locale VARCHAR(5) NOT NULL,
	text TEXT NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT ux_page_text UNIQUE (kind, "key", locale)
)
    """,
    """
CREATE TABLE action_log (
	id INTEGER NOT NULL,
	created_at DATETIME NOT NULL,
	actor_id INTEGER,
	actor VARCHAR(200) NOT NULL,
	action VARCHAR(50) NOT NULL,
	target_type VARCHAR(20) NOT NULL,
	target_id INTEGER NOT NULL,
	detail TEXT,
	PRIMARY KEY (id),
	FOREIGN KEY(actor_id) REFERENCES submitter (id)
)
    """,
    """
CREATE TABLE ip_hostname (
	ip VARCHAR(45) NOT NULL,
	hostname VARCHAR(255),
	checked_at DATETIME NOT NULL,
	PRIMARY KEY (ip)
)
    """,
    """
CREATE TABLE parent_genre (
	id INTEGER NOT NULL,
	name VARCHAR(50) NOT NULL,
	slug VARCHAR(60) NOT NULL,
	position INTEGER NOT NULL,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (name),
	UNIQUE (slug)
)
    """,
    """
CREATE TABLE genre_slug_redirect (
	id INTEGER NOT NULL,
	slug VARCHAR(60) NOT NULL,
	parent_id INTEGER NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (slug),
	FOREIGN KEY(parent_id) REFERENCES parent_genre (id) ON DELETE CASCADE
)
    """,
    """
CREATE UNIQUE INDEX ix_venue_accessibility_token ON venue (accessibility_token)
    """,
    """
CREATE INDEX ix_event_parent_genres ON event (parent_genres)
    """,
    """
CREATE INDEX ix_event_date ON event (date)
    """,
    """
CREATE INDEX ix_event_venue_id ON event (venue_id)
    """,
    """
CREATE UNIQUE INDEX ux_scraped_event_url ON scraped_event (url)
    """,
    """
CREATE UNIQUE INDEX ux_submitter_email ON submitter (email)
    """,
    """
CREATE UNIQUE INDEX ux_scraped_event_source_source_id ON scraped_event (source, source_id)
    """,
    """
CREATE INDEX ix_event_daily_views_event_id ON event_daily_views (event_id)
    """,
    """
CREATE UNIQUE INDEX ix_label_slug ON label (slug)
    """,
    """
CREATE INDEX ix_action_log_action ON action_log (action)
    """,
    """
CREATE INDEX ix_action_log_target_id ON action_log (target_id)
    """,
    """
CREATE INDEX ix_scraped_event_status ON scraped_event (status)
    """,
    """
CREATE INDEX ix_genre_parent_id ON genre (parent_id)
    """,
]


def upgrade():
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade():
    raise NotImplementedError("The baseline cannot be downgraded.")
