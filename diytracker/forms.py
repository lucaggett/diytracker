from flask_wtf import FlaskForm

# Werkzeug-aware FileField: data is only ever a real uploaded FileStorage,
# never the obj attribute (a stored path string) leaking through on POSTs
# that carry no file part.
from flask_wtf.file import FileField
from wtforms import (
    DateField,
    IntegerField,
    PasswordField,
    SelectField,
    SelectMultipleField,
    StringField,
    TextAreaField,
    TimeField,
)
from wtforms.fields.datetime import DateTimeField
from wtforms.fields.simple import BooleanField, HiddenField
from wtforms.validators import (
    AnyOf,
    DataRequired,
    Email,
    EqualTo,
    Length,
    NumberRange,
    Optional,
    ValidationError,
)

from diytracker.services import venue_profiles
from diytracker.services.help_tasks import TASKS as HELP_TASKS
from diytracker.utils import MAX_EVENT_DAYS, is_safe_link

try:
    from flask_babel import lazy_gettext as _l  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - defensive fallback

    def _l(s):
        return s


class SafeLink:
    """Reject anything that isn't an absolute http(s) URL.

    Empty values pass so the validator can sit behind Optional().
    """

    def __call__(self, form, field):  # noqa: ARG002 - WTForms validator protocol
        if field.data and not is_safe_link(field.data):
            raise ValidationError(_l("Links must start with http:// or https://."))


def get_canton_choices():
    """Get list of Swiss cantons for SelectField
    :return: a list of tuples with canton abbreviations and names.
    """
    return [
        ("AG", "Aargau"),
        ("AI", "Appenzell Innerrhoden"),
        ("AR", "Appenzell Ausserrhoden"),
        ("BE", "Bern"),
        ("BL", "Basel Land"),
        ("BS", "Basel Stadt"),
        ("FR", "Fribourg"),
        ("GE", "Genève"),
        ("GL", "Glarus"),
        ("GR", "Graubünden"),
        ("JU", "Jura"),
        ("LU", "Luzern"),
        ("NE", "Neuchâtel"),
        ("NW", "Nidwalden"),
        ("OW", "Obwalden"),
        ("SG", "Sankt Gallen"),
        ("SH", "Schaffhausen"),
        ("SO", "Solothurn"),
        ("SZ", "Schwyz"),
        ("TG", "Thurgau"),
        ("TI", "Ticino"),
        ("UR", "Uri"),
        ("VD", "Vaud"),
        ("VS", "Wallis"),
        ("ZG", "Zug"),
        ("ZH", "Zürich"),
        ("LI", "Liechtenstein"),
    ]


class EventForm(FlaskForm):
    # Existing event fields
    name = StringField(_l("Event Name"), validators=[DataRequired(), Length(max=100)])
    date = DateTimeField(
        _l("Event Date"), format="%Y-%m-%d", validators=[DataRequired()]
    )
    end_date = DateField(_l("End Date"), validators=[Optional()])
    is_festival = BooleanField(_l("Festival"))
    doors = TimeField(
        _l("Doors Open Time"), format="%H:%M", validators=[DataRequired()]
    )
    genre = SelectMultipleField(
        _l("Genre"), choices=[], validate_choice=False, validators=[Optional()]
    )
    # Free choice like the genres: a name that isn't a tag yet becomes one.
    tags = SelectMultipleField(
        _l("Tags"), choices=[], validate_choice=False, validators=[Optional()]
    )
    acts = TextAreaField(_l("Acts"), validators=[Optional()])
    flyer = FileField(_l("Flyer"), validators=[Optional()])
    # Only rendered on the admin edit form; the public submit template
    # doesn't include it, so submissions always default to "scheduled".
    status = SelectField(
        _l("Status"),
        choices=[
            ("scheduled", _l("Scheduled")),
            ("cancelled", _l("Cancelled")),
            ("postponed", _l("Postponed")),
        ],
        default="scheduled",
    )

    # Optional label attribution. Choices must be set by every view that
    # instantiates the form (before validate_on_submit), "" means no label.
    label_id = SelectField(_l("Label"), choices=[], validators=[Optional()])

    # Ticket Details
    ticket_price = StringField(_l("Ticket Price"), validators=[DataRequired()])
    # The link ends up in an href, so the scheme is validated here as well as
    # at render time: a `javascript:` URL would otherwise run in every
    # visitor's browser from the event cards on the calendar.
    ticket_link = StringField(
        _l("Ticket Link"), validators=[Optional(), SafeLink(), Length(max=200)]
    )

    venue_id = HiddenField("Venue ID")  # the picked venue's id, or "new"

    # Venue Details Fields (for new venues)
    venue_name = StringField(_l("Venue Name"), validators=[Optional()])
    venue_address = StringField(_l("Venue Address"), validators=[Optional()])
    venue_city = StringField(_l("City"), validators=[Optional()])
    venue_canton = StringField(_l("Canton"), validators=[Optional()])
    venue_plz = StringField(_l("ZIP Code"), validators=[Optional()])
    venue_coords = StringField(_l("Coordinates"), validators=[Optional()])

    def validate_end_date(self, field):
        if not (field.data and self.date.data):
            return
        nights = (field.data - self.date.data.date()).days
        if nights < 0:
            raise ValidationError(_l("The end date is before the event date."))
        if nights > MAX_EVENT_DAYS:
            raise ValidationError(
                _l(
                    "The end date is more than %(num)d days after the event date.",
                    num=MAX_EVENT_DAYS,
                )
            )

    def fill_from(self, event):
        """Prefill the edit page from *event*. Returns False when its venue
        no longer exists (the venue fields are then left empty).
        """
        self.label_id.data = str(event.label_id) if event.label_id else ""
        self.venue_id.data = str(event.venue_id)
        self.genre.data = [genre.name for genre in event.genres]
        self.tags.data = [tag.name for tag in event.tags]
        self.end_date.data = event.end_date
        self.is_festival.data = event.is_festival
        venue = event.venue
        self.venue_name.data = venue.name if venue else ""
        self.venue_address.data = venue.address if venue else ""
        self.venue_city.data = venue.city if venue else ""
        self.venue_canton.data = venue.canton if venue else ""
        self.venue_plz.data = venue.plz if venue else ""
        self.venue_coords.data = (venue.coords or "") if venue else ""
        return venue is not None


EventEditForm = EventForm


class LoginForm(FlaskForm):
    email = StringField(_l("Email"), validators=[DataRequired(), Email()])
    password = PasswordField(_l("Password"), validators=[DataRequired()])


class DeleteEventForm(FlaskForm):
    # Optional: the event this one duplicated. Its URL then 301s there.
    replaced_by = IntegerField(validators=[Optional()])


class ActOriginForm(FlaskForm):
    # /admin/bands: one row's decision. The slug identifies the act; name is
    # the display spelling.
    slug = HiddenField(validators=[DataRequired()])
    name = StringField(validators=[DataRequired(), Length(max=120)])
    origin = SelectField(
        choices=[
            ("local", _l("Local")),
            ("foreign", _l("Foreign")),
            ("unknown", _l("Unknown")),
            ("not_a_band", _l("Not a band")),
        ]
    )
    place = StringField(validators=[Optional(), Length(max=100)])
    # Optional: the band this is another spelling of (name or slug). Its
    # shows then count there, and the decision fields are ignored.
    same_as = StringField(validators=[Optional(), Length(max=120)])


class BandMemberForm(FlaskForm):
    # /admin/bands: give an existing account edit rights on one band.
    slug = HiddenField(validators=[DataRequired()])
    email = StringField(validators=[DataRequired(), Email(), Length(max=100)])


class RemoveBandMemberForm(FlaskForm):
    pass


# /admin/accounts. The type choices are the three non-admin types on
# purpose: there is no way to post "admin" (services/accounts.py refuses
# admin accounts as well).
_ACCOUNT_TYPE_CHOICES = [
    ("band", _l("Band only")),
    ("regular", _l("Regular")),
    ("promoter", _l("Promoter")),
]
_INVITE_LANG_CHOICES = [
    ("gsw", "Schwiizerdütsch"),
    ("en", "English"),
    ("fr", "Français"),
]


class AccountCreateForm(FlaskForm):
    email = StringField(validators=[DataRequired(), Email(), Length(max=100)])
    kind = SelectField(choices=_ACCOUNT_TYPE_CHOICES, default="regular")
    lang = SelectField(choices=_INVITE_LANG_CHOICES, default="gsw")


class AccountTypeForm(FlaskForm):
    kind = SelectField(choices=_ACCOUNT_TYPE_CHOICES)


class AccountInviteForm(FlaskForm):
    lang = SelectField(choices=_INVITE_LANG_CHOICES, default="gsw")


# /admin/labels. Length and uniqueness are checked in services/labels.py.
class LabelCreateForm(FlaskForm):
    name = StringField(validators=[DataRequired(), Length(max=100)])
    promoter_email = StringField(validators=[DataRequired(), Length(max=100)])


class LabelEditForm(FlaskForm):
    name = StringField(validators=[DataRequired(), Length(max=100)])
    description = TextAreaField(validators=[Optional(), Length(max=2000)])
    promoter_email = StringField(validators=[DataRequired(), Length(max=100)])


class LabelDeleteForm(FlaskForm):
    pass


class MergeForm(FlaskForm):
    # /admin/dedup/*: the ids are re-read from the database on submit, so a
    # stale page can't merge rows that are already gone.
    survivor = IntegerField(validators=[DataRequired()])
    losers = StringField(validators=[DataRequired(), Length(max=200)])


def _theme_choices(values, labels):
    return [(value, labels[value]) for value in values]


class BandProfileForm(FlaskForm):
    """The band's own page editor. The blocks post as parallel lists
    (block_kind/block_label/block_url) and are read by
    services/bands.parse_blocks, not by this form.
    """

    bio = TextAreaField(_l("About the band"), validators=[Optional(), Length(max=1500)])
    logo = FileField(_l("Logo or band photo"), validators=[Optional()])
    remove_logo = BooleanField(_l("Remove the current logo"))
    header_image = FileField(_l("Header image"), validators=[Optional()])
    remove_header_image = BooleanField(_l("Remove the current header image"))

    bg = StringField(_l("Background"), validators=[DataRequired(), Length(max=7)])
    text = StringField(_l("Text"), validators=[DataRequired(), Length(max=7)])
    accent = StringField(_l("Accent"), validators=[DataRequired(), Length(max=7)])
    display_font = SelectField(
        _l("Name font"),
        choices=_theme_choices(
            ("house", "mono", "serif", "sans", "heavy"),
            {
                "house": _l("Rubber stamp (diytracker)"),
                "mono": _l("Typewriter"),
                "serif": _l("Newspaper"),
                "sans": _l("Plain"),
                "heavy": _l("Heavy"),
            },
        ),
    )
    body_font = SelectField(
        _l("Text font"),
        choices=_theme_choices(
            ("mono", "serif", "sans"),
            {"mono": _l("Typewriter"), "serif": _l("Newspaper"), "sans": _l("Plain")},
        ),
    )
    texture = SelectField(
        _l("Background texture"),
        choices=_theme_choices(
            ("none", "grain", "halftone", "scanlines", "stripes"),
            {
                "none": _l("None"),
                "grain": _l("Photocopy grain"),
                "halftone": _l("Halftone dots"),
                "scanlines": _l("Scanlines"),
                "stripes": _l("Stripes"),
            },
        ),
    )
    buttons = SelectField(
        _l("Buttons"),
        choices=_theme_choices(
            ("stamp", "outline", "solid", "pill", "misreg"),
            {
                "stamp": _l("Stamp (offset shadow)"),
                "outline": _l("Outline"),
                "solid": _l("Solid"),
                "pill": _l("Rounded"),
                "misreg": _l("Misprint"),
            },
        ),
    )
    align = SelectField(
        _l("Alignment"),
        choices=[("center", _l("Centered")), ("left", _l("Left"))],
    )
    show_flyer_wall = BooleanField(_l("Show the flyer wall"))
    show_calendar_feed = BooleanField(_l("Offer a calendar subscription"))
    seasonal = BooleanField(_l("Join in the site's seasonal decorations"))


class DeleteScrapedEventForm(FlaskForm):
    pass


class LabelForm(FlaskForm):
    name = StringField(_l("Label Name"), validators=[DataRequired(), Length(max=100)])
    description = TextAreaField(
        _l("Description"), validators=[Optional(), Length(max=1000)]
    )
    website = StringField(
        _l("Website"), validators=[Optional(), SafeLink(), Length(max=300)]
    )
    link_social_1 = StringField(
        _l("Social link"), validators=[Optional(), SafeLink(), Length(max=300)]
    )
    link_social_2 = StringField(
        _l("Second social link"), validators=[Optional(), SafeLink(), Length(max=300)]
    )
    contact_email = StringField(
        _l("Contact email"), validators=[Optional(), Email(), Length(max=200)]
    )
    logo = FileField(_l("Logo"), validators=[Optional()])
    remove_logo = BooleanField(_l("Remove the current logo"))


class DeleteLabelForm(FlaskForm):
    pass


class UnclaimEventForm(FlaskForm):
    pass


class NotifyToggleForm(FlaskForm):
    pass


class ClaimEventForm(FlaskForm):
    # Choices must be set to the claiming promoter's labels by every view
    # that instantiates the form (before validate_on_submit).
    label_id = SelectField(_l("Label"), choices=[], validators=[DataRequired()])


class SetPasswordForm(FlaskForm):
    password = PasswordField(_l("Password"), validators=[DataRequired(), Length(min=8)])
    confirm_password = PasswordField(
        _l("Confirm Password"), validators=[DataRequired(), EqualTo("password")]
    )


class VenueForm(FlaskForm):
    name = StringField(_l("Venue Name"), validators=[DataRequired(), Length(max=200)])
    address = StringField(_l("Venue Address"), validators=[Optional(), Length(max=200)])
    city = StringField(_l("City"), validators=[DataRequired(), Length(max=100)])
    canton = SelectField(_l("Canton"), choices=[], validators=[Optional()])
    plz = StringField(_l("ZIP Code"), validators=[DataRequired(), Length(max=10)])
    coords = StringField(_l("Coordinates"), validators=[Optional(), Length(max=50)])


def _venue_option(label, field, blank="—"):
    """A dropdown over venue_profiles.OPTIONS[field]."""
    return SelectField(
        label,
        choices=[("", blank), *venue_profiles.OPTIONS[field].items()],
        validators=[Optional()],
    )


def _venue_text(label, field, cls=StringField, *validators):
    return cls(
        label,
        validators=[
            Optional(),
            *validators,
            Length(max=venue_profiles.MAX_LENGTHS[field]),
        ],
    )


class VenueProfileForm(FlaskForm):
    """The fields of VenueProfile (services/venue_profiles.py)."""

    venue_type = _venue_option(_l("Type of place"), "venue_type")
    capacity = IntegerField(
        _l("Capacity"),
        validators=[
            Optional(),
            NumberRange(min=1, max=venue_profiles.MAX_CAPACITY),
        ],
    )
    description = _venue_text(_l("Description"), "description", TextAreaField)
    website = _venue_text(_l("Website"), "website", StringField, SafeLink())
    link_social_1 = _venue_text(
        _l("Social link"), "link_social_1", StringField, SafeLink()
    )
    link_social_2 = _venue_text(
        _l("Second social link"), "link_social_2", StringField, SafeLink()
    )
    image = FileField(_l("Picture"), validators=[Optional()])
    remove_image = BooleanField(_l("Remove the current picture"))

    status = _venue_option(_l("Status"), "status", blank=_l("Not checked"))
    status_note = _venue_text(_l("Note on the status"), "status_note")

    payment = _venue_option(_l("Payment"), "payment")
    age_limit = _venue_option(_l("Age limit"), "age_limit")
    awareness_team = _venue_option(_l("Awareness team"), "awareness_team")
    food = _venue_option(_l("Food"), "food")
    getting_home = _venue_text(_l("Getting home at night"), "getting_home")

    def profile_values(self):
        return {field: self[field].data for field in venue_profiles.FIELDS}


class VenueEditForm(VenueForm, VenueProfileForm):
    """The admin's edit page: the venue row and its profile in one form."""


class DeleteVenueForm(FlaskForm):
    pass


class PageTextForm(FlaskForm):
    """Per-locale intro texts for a canton/genre landing page. All fields
    optional: blanking a locale deletes its row (de then serves as fallback).
    """

    text_de = TextAreaField(_l("German"), validators=[Optional()])
    text_fr = TextAreaField(_l("French"), validators=[Optional()])
    text_it = TextAreaField(_l("Italian"), validators=[Optional()])
    text_en = TextAreaField(_l("English"), validators=[Optional()])


_YPN = [("", "—"), ("yes", "Yes"), ("partial", "Partial"), ("no", "No")]
_YN = [("", "—"), ("yes", "Yes"), ("no", "No")]
_YNU = [("", "—"), ("yes", "Yes"), ("no", "No"), ("unknown", "Unknown")]
_NSR = [
    ("", "—"),
    ("never", "Never"),
    ("sometimes", "Sometimes"),
    ("regularly", "Regularly"),
]
_ASN = [("", "—"), ("always", "Always"), ("sometimes", "Sometimes"), ("never", "Never")]
_SIGN = [
    ("", "—"),
    ("sometimes", "Sometimes"),
    ("rarely", "Rarely"),
    ("never", "Never"),
]
_SOUND = [
    ("", "—"),
    ("very_loud", "Very loud (120 dB+)"),
    ("loud", "Loud"),
    ("moderate", "Moderate"),
    ("varies", "Varies"),
]
_SURFACE = [
    ("", "—"),
    ("flat", "Flat / smooth"),
    ("slight_slope", "Slight slope"),
    ("uneven", "Uneven"),
    ("cobblestones", "Cobblestones / gravel"),
]
_PARKING = [("", "—"), ("yes", "Yes, on-site"), ("nearby", "Nearby"), ("no", "No")]
_FRIDGE = [("", "—"), ("yes", "Yes"), ("no", "No"), ("ask_staff", "Ask staff")]
_YSN = [("", "—"), ("yes", "Yes"), ("sometimes", "Sometimes"), ("no", "No")]


class AccessibilityForm(FlaskForm):
    # Mobility & Wheelchair
    step_free_entrance = SelectField(
        _l("Step-free entrance"), choices=_YPN, validators=[Optional()]
    )
    step_free_entrance_notes = TextAreaField(
        _l("Entrance notes"), validators=[Optional(), Length(max=500)]
    )
    step_free_interior = SelectField(
        _l("Step-free throughout interior"), choices=_YPN, validators=[Optional()]
    )
    accessible_toilet = SelectField(
        _l("Accessible toilet"), choices=_YPN, validators=[Optional()]
    )
    accessible_toilet_notes = TextAreaField(
        _l("Toilet notes"), validators=[Optional(), Length(max=500)]
    )
    wheelchair_spaces = SelectField(
        _l("Dedicated wheelchair spaces"), choices=_YN, validators=[Optional()]
    )
    wheelchair_spaces_count = IntegerField(
        _l("Number of wheelchair spaces"), validators=[Optional()]
    )
    floor_surface = SelectField(
        _l("Floor surface"), choices=_SURFACE, validators=[Optional()]
    )

    # Sensory, Epilepsy & Autism
    strobe_lights = SelectField(
        _l("Strobe / flashing lights"), choices=_NSR, validators=[Optional()]
    )
    strobe_warning = SelectField(
        _l("Warning given before strobes"), choices=_ASN, validators=[Optional()]
    )
    smoke_machines = SelectField(
        _l("Smoke / haze machines"), choices=_NSR, validators=[Optional()]
    )
    sound_level = SelectField(
        _l("Typical sound level"), choices=_SOUND, validators=[Optional()]
    )
    quiet_space = SelectField(
        _l("Quiet / low-stimulation room available"),
        choices=_YN,
        validators=[Optional()],
    )
    earplugs_available = SelectField(
        _l("Free earplugs provided"), choices=_YN, validators=[Optional()]
    )
    sensory_friendly_events = SelectField(
        _l("Sensory-friendly events / nights"), choices=_YSN, validators=[Optional()]
    )

    # Hearing
    hearing_loop = SelectField(
        _l("Hearing loop (induction loop)"), choices=_YNU, validators=[Optional()]
    )
    sign_language = SelectField(
        _l("Sign language interpretation at events"),
        choices=_SIGN,
        validators=[Optional()],
    )

    # Medical
    medication_fridge = SelectField(
        _l("Refrigerator for medication"), choices=_FRIDGE, validators=[Optional()]
    )
    first_aid_kit = SelectField(
        _l("First aid kit on site"), choices=_YN, validators=[Optional()]
    )
    aed_on_site = SelectField(
        _l("AED (defibrillator) on site"), choices=_YNU, validators=[Optional()]
    )

    # General / Social
    accessible_parking = SelectField(
        _l("Accessible parking"), choices=_PARKING, validators=[Optional()]
    )
    public_transport_notes = TextAreaField(
        _l("Public transport access"), validators=[Optional(), Length(max=500)]
    )
    gender_neutral_toilets = SelectField(
        _l("Gender-neutral toilets"), choices=_YN, validators=[Optional()]
    )
    seating_areas = SelectField(
        _l("Rest / seating areas inside"), choices=_YN, validators=[Optional()]
    )
    guide_dogs_welcome = SelectField(
        _l("Guide dogs & assistance animals welcome"),
        choices=_YN,
        validators=[Optional()],
    )
    quiet_entrance = SelectField(
        _l("Quiet / alternative entrance option"), choices=_YN, validators=[Optional()]
    )
    additional_notes = TextAreaField(
        _l("Additional accessibility notes"), validators=[Optional(), Length(max=2000)]
    )


class CollaboratorRequestForm(FlaskForm):
    name = StringField(_l("Name"), validators=[DataRequired(), Length(max=100)])
    email = StringField(
        _l("Email"), validators=[DataRequired(), Email(), Length(max=200)]
    )
    message = TextAreaField(
        _l("Message"), validators=[DataRequired(), Length(min=10, max=2000)]
    )
    # Honeypot — hidden via CSS, real users never fill it. Deliberately NOT
    # validated: a Length(max=0) here failed the whole form, so the view's
    # honeypot branch never ran (no telemetry) and the bot was handed a
    # visible error naming the one field it had to leave blank. The view
    # accepts the submission and silently drops it instead.
    website = StringField("Website", validators=[Optional(), Length(max=200)])


class GenreForm(FlaskForm):
    name = StringField(_l("Genre"), validators=[DataRequired(), Length(max=100)])


class HelpAnswerForm(FlaskForm):
    """One answer on /contribute/. Only the answer is required: people can
    help without leaving a name or an address.
    """

    task = HiddenField(validators=[DataRequired(), AnyOf(HELP_TASKS)])
    item = StringField(_l("Which one?"), validators=[Optional(), Length(max=200)])
    answer = TextAreaField(
        _l("Your answer"), validators=[DataRequired(), Length(min=2, max=2000)]
    )
    link = StringField(
        _l("Link (optional)"), validators=[Optional(), Length(max=300), SafeLink()]
    )
    name = StringField(_l("Name (optional)"), validators=[Optional(), Length(max=100)])
    email = StringField(
        _l("Email (optional)"), validators=[Optional(), Email(), Length(max=200)]
    )
    # Honeypot, as on CollaboratorRequestForm: deliberately not validated.
    website = StringField("Website", validators=[Optional(), Length(max=200)])
