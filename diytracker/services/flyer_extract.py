"""Read an uploaded flyer into the submit form's fields.

The submit page posts the flyer it was given to /api/extract_flyer before
the form is sent; this module asks Claude (a hosted vision model) what the
flyer says and turns the answer into form values: dates as YYYY-MM-DD, the
doors time as HH:MM, a known venue as its id, the line-up in the acts
field's comma format. The page only fills fields that are still empty and
the submitter checks them, so a wrong or missing answer costs nothing more
than typing the field by hand.

Off without ANTHROPIC_API_KEY. Every failure (no key, a refusal, a timeout,
an undecodable image) ends as "nothing read", never as an error page.

`flask eval-flyers` (diytracker/cli.py) runs the same call over published
events' flyers to measure how often each field comes back right.
"""

import base64
import contextlib
import fcntl
import io
import logging
import re
from datetime import date
from pathlib import Path

import anthropic
from flask import current_app
from PIL import ExifTags, Image, ImageOps
from pydantic import BaseModel, Field, ValidationError

from diytracker.models import Venue, db
from diytracker.services.acts import known_band_names
from diytracker.services.uploads import open_image
from diytracker.services.venue import resolve_existing_venue
from diytracker.utils import infer_canton_from_city

log = logging.getLogger(__name__)

# Claude reads images up to about this size on the long side; larger ones are
# scaled down by the API anyway, so sending them only costs upload time.
_MAX_SIDE = 1568
# One attempt, no SDK retry: a retry doubled the worst case to 60s+, past
# gunicorn's worker timeout (gunicorn_conf.py), which killed the worker
# mid-request and wasted the paid call. Server-side fallback happens inside
# the same request, so this bounds it too. Keep well under that timeout.
_TIMEOUT_S = 25
# At most this many extractions at once across all gunicorn workers: each
# one holds a (sync) worker for several seconds while it waits for the API.
_SLOTS = 2

_PLZ_RE = re.compile(r"^\d{4}$")
_TIME_RE = re.compile(r"^([01]?\d|2[0-3])[:.h]([0-5]\d)$")


class FlyerEvent(BaseModel):
    """What Claude is asked to read off a flyer. Every field may be null."""

    name: str | None = Field(
        description="The event's own title if the flyer has one apart from "
        "the band names (e.g. a festival or party name), else null."
    )
    date: str | None = Field(description="Date of the (first) show, YYYY-MM-DD.")
    end_date: str | None = Field(
        description="Last day, YYYY-MM-DD, only if the event spans several days."
    )
    doors: str | None = Field(
        description="Doors time (Türöffnung, portes, doors), HH:MM 24h. If only "
        "a start time is printed, use that."
    )
    venue_name: str | None
    venue_city: str | None
    venue_address: str | None = Field(description="Street and number, if printed.")
    # A new venue can't be saved without one (services/events.py), so a flyer
    # that prints it saves the submitter a lookup.
    venue_plz: str | None = Field(
        default=None, description="The venue's 4-digit Swiss postcode, if printed."
    )
    acts: list[str] = Field(
        description="Every act playing, in billing order, spelled as printed. "
        "Keep an origin tag printed with a name in brackets, e.g. 'Zodiak (ZH)'."
    )
    ticket_price: str | None = Field(
        description="Price as printed, e.g. '15.-', '20/25 CHF', 'Kollekte'."
    )
    ticket_link: str | None = Field(description="Ticket URL, if printed.")


_INSTRUCTIONS = """\
You read gig and event flyers for diytracker.ch, a calendar of DIY and \
underground shows in Switzerland. Flyers are often hand-drawn or use hard to \
read fonts, and mix German, French, Italian and English.

Report only what the flyer shows. When a field is not on the flyer or you \
can't read it with confidence, return null for it (or an empty list for \
acts) rather than guessing.

Dates: if the flyer gives no year, use the next occurrence on or after \
today's date (given in the request).

Venues and bands already on the calendar are listed below. When the flyer \
names one of them, use the spelling from the list.
"""


def system_prompt():
    """Instructions plus the known venues and bands. Sorted, so the text
    stays byte-identical between requests and the prompt cache hits.
    """
    venues = sorted(
        {
            f"{name} ({city})" if city else name
            for name, city in db.session.query(Venue.name, Venue.city)
        },
        key=str.casefold,
    )
    return (
        _INSTRUCTIONS
        + "\nKnown venues:\n"
        + "\n".join(venues)
        + "\n\nKnown bands:\n"
        + "\n".join(known_band_names())
    )


def prepare_image(data):
    """(bytes, media type) Claude can take, or ValueError if *data* isn't an
    image. Large flyers are scaled down; a GIF is sent as its first frame.
    """
    try:
        with open_image(io.BytesIO(data)) as img:
            img.load()
            fmt = img.format
            upright = img.getexif().get(ExifTags.Base.Orientation, 1) == 1
            if fmt in ("JPEG", "PNG") and upright and max(img.size) <= _MAX_SIDE:
                return data, f"image/{fmt.lower()}"
            img = ImageOps.exif_transpose(img)  # noqa: PLW2901 - upright copy
            rgb = img if img.mode in ("RGB", "L") else img.convert("RGB")
            rgb.thumbnail((_MAX_SIDE, _MAX_SIDE), Image.LANCZOS)
            out = io.BytesIO()
            rgb.save(out, format="JPEG", quality=90)
            return out.getvalue(), "image/jpeg"
    except Exception as exc:  # any decode failure: not an image
        raise ValueError("not a readable image") from exc


def read_flyer(image, media_type, *, model, api_key, today=None, system=None):
    """Ask Claude what the flyer says. Returns (FlyerEvent or None, usage).

    None on any failure: a refusal, a cut-off answer, a timeout or another
    API error. *usage* is the response's token usage (None without one),
    which `flask eval-flyers` adds up. *system* is the prompt from
    system_prompt(), built here when not given; pass it to call this
    outside an app context (eval-flyers' worker threads).
    """
    today = today or date.today()
    client = anthropic.Anthropic(api_key=api_key, timeout=_TIMEOUT_S, max_retries=0)
    kwargs = {}
    if model.startswith("claude-opus"):
        # A declined request is re-run on another model instead of failing.
        kwargs = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
    try:
        response = client.beta.messages.parse(
            model=model,
            max_tokens=4000,
            output_config={"effort": "low"},
            system=[
                {
                    "type": "text",
                    "text": system or system_prompt(),
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": media_type,
                                "data": base64.standard_b64encode(image).decode(),
                            },
                        },
                        {
                            "type": "text",
                            "text": f"Today is {today.isoformat()}. Read this flyer.",
                        },
                    ],
                }
            ],
            output_format=FlyerEvent,
            **kwargs,
        )
    except (anthropic.APIError, ValidationError) as exc:
        log.warning("flyer extraction failed: %s", exc)
        return None, None
    if response.stop_reason in ("refusal", "max_tokens"):
        log.warning("flyer extraction stopped: %s", response.stop_reason)
        return None, response.usage
    return response.parsed_output, response.usage


def _iso_date(value):
    try:
        return date.fromisoformat((value or "").strip()).isoformat()
    except ValueError:
        return None


def _hh_mm(value):
    match = _TIME_RE.match((value or "").strip())
    if not match:
        return None
    return f"{int(match.group(1)):02d}:{match.group(2)}"


def _clean(value, limit):
    value = (value or "").strip()
    return value[:limit] or None


def to_form_fields(flyer):
    """The submit form's values for what was read: only the fields that
    were read and are valid. A venue that is already on the calendar comes
    back as ``venue_id``; any other as the new-venue fields.
    """
    fields = {
        "name": _clean(flyer.name, 100),
        "date": _iso_date(flyer.date),
        "end_date": _iso_date(flyer.end_date),
        "doors": _hh_mm(flyer.doors),
        "acts": ", ".join(a.strip() for a in flyer.acts if a and a.strip()) or None,
        "ticket_price": _clean(flyer.ticket_price, 50),
        "ticket_link": None,
    }
    link = _clean(flyer.ticket_link, 200)
    if link:
        fields["ticket_link"] = link if "://" in link else f"https://{link}"
    if fields["end_date"] and fields["end_date"] == fields["date"]:
        fields["end_date"] = None

    venue_name = _clean(flyer.venue_name, 100)
    if venue_name:
        venue, _candidates = resolve_existing_venue(venue_name, flyer.venue_city or "")
        if venue is not None:
            fields["venue_id"] = venue.id
        else:
            city = _clean(flyer.venue_city, 100)
            plz = _clean(flyer.venue_plz, 10) or ""
            fields["venue_new"] = {
                "name": venue_name,
                "city": city,
                "address": _clean(flyer.venue_address, 200),
                "plz": plz if _PLZ_RE.match(plz) else None,
                "canton": infer_canton_from_city(city or "") or None,
            }
    return {k: v for k, v in fields.items() if v}


def extraction_enabled():
    return bool(current_app.config.get("ANTHROPIC_API_KEY"))


def extract_event_from_flyer(data):
    """The submit form's values read off an uploaded flyer; {} if nothing
    could be read. ValueError if *data* isn't an image.
    """
    image, media_type = prepare_image(data)
    flyer, _usage = read_flyer(
        image,
        media_type,
        model=current_app.config["FLYER_MODEL"],
        api_key=current_app.config["ANTHROPIC_API_KEY"],
    )
    return to_form_fields(flyer) if flyer else {}


def _lock_dir():
    return Path(current_app.instance_path)


@contextlib.contextmanager
def extraction_slot():
    """Yields True while holding one of _SLOTS extraction slots, False when
    all are taken. File locks, because the gunicorn workers are separate
    processes; the OS drops a lock if its worker dies.
    """
    lock_dir = _lock_dir()
    for n in range(_SLOTS):
        f = (lock_dir / f"flyer-extract-{n}.lock").open("w")
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            f.close()
            continue
        try:
            yield True
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)
            f.close()
        return
    yield False
