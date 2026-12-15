"""Band pages a band edits itself: who may edit, the theme, the blocks.

The public /bands/<slug>/ page has two zones. The top is the band's own: a
link-in-bio stack in its colors, fonts and button style. Below the torn
edge is diytracker's: the shows, the flyer wall and the calendar feed, in
the house style. Everything a band can set is validated here against fixed
choices, and colors are #rrggbb only, because they are written into an
inline style and nothing free-form may reach CSS.
"""

import json
import re
import time
from collections import Counter
from urllib.parse import parse_qs, quote, urlparse

from flask_babel import lazy_gettext as _l
from sqlalchemy.orm import joinedload, selectinload

from diytracker.models import (
    Act,
    BandBlock,
    BandMember,
    BandProfile,
    Event,
    EventGenre,
    db,
)
from diytracker.services.cache import cache
from diytracker.utils import is_safe_link

# --- Theme ------------------------------------------------------------------

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

# The allowed values; their labels are translated in the editor template,
# and the values end up in data-attributes the CSS keys on.
DISPLAY_FONTS = ("house", "mono", "serif", "sans", "heavy")
BODY_FONTS = ("mono", "serif", "sans")
TEXTURES = ("none", "grain", "halftone", "scanlines", "stripes")
BUTTON_STYLES = ("stamp", "outline", "solid", "pill", "misreg")
ALIGNS = ("center", "left")

# The default is the house hero: ink ground, paper type, bleed red.
DEFAULT_THEME = {
    "bg": "#0a0a0a",
    "text": "#ece7dc",
    "accent": "#c21a1a",
    "display_font": "house",
    "body_font": "mono",
    "texture": "grain",
    "buttons": "stamp",
    "align": "center",
    # Opt-in: the site's seasonal decoration (services/seasonal.py) on the
    # band's page. Off by default, since it would sit on the band's own look.
    "seasonal": False,
}

_CHOICES = {
    "display_font": DISPLAY_FONTS,
    "body_font": BODY_FONTS,
    "texture": TEXTURES,
    "buttons": BUTTON_STYLES,
    "align": ALIGNS,
}

# WCAG AA for body text. The band's text sits directly on its background,
# so that pair must pass; button text picks ink or white by itself.
MIN_CONTRAST = 4.5


def _luminance(hex_color):
    def channel(value):
        c = value / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a, b):
    """WCAG contrast ratio of two #rrggbb colors, 1.0–21.0."""
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def on_color(background):
    """Ink or white, whichever reads better on *background*."""
    return (
        "#0a0a0a"
        if contrast(background, "#0a0a0a") >= contrast(background, "#ffffff")
        else "#ffffff"
    )


def clean_theme(raw):
    """A complete, valid theme from *raw* (dict or JSON text): unknown keys
    dropped, bad values replaced by the default. Never raises.
    """
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = {}
    if not isinstance(raw, dict):
        raw = {}
    theme = dict(DEFAULT_THEME)
    for key in ("bg", "text", "accent"):
        value = raw.get(key)
        if isinstance(value, str) and _HEX.match(value):
            theme[key] = value.lower()
    for key, allowed in _CHOICES.items():
        if raw.get(key) in allowed:
            theme[key] = raw[key]
    theme["seasonal"] = raw.get("seasonal") is True
    if contrast(theme["bg"], theme["text"]) < MIN_CONTRAST:
        theme["bg"], theme["text"] = DEFAULT_THEME["bg"], DEFAULT_THEME["text"]
    return theme


def theme_problems(raw):
    """Why *raw* (a dict from the editor form) can't be saved as it is, as
    translated messages. Empty when it is fine.
    """
    for key in ("bg", "text", "accent"):
        if not (isinstance(raw.get(key), str) and _HEX.match(raw[key])):
            return [_l("Colors must be written as #rrggbb.")]
    ratio = contrast(raw["bg"], raw["text"])
    if ratio < MIN_CONTRAST:
        shown = round(ratio, 1)
        return [
            _l(
                "The text color is too close to the background "
                "(contrast %(ratio)s:1, needs at least %(min)s:1).",
                ratio=shown,
                min=MIN_CONTRAST,
            )
        ]
    return []


def theme_style(theme):
    """The inline style that carries *theme* (already clean) as CSS custom
    properties. Every value is a validated hex color.
    """
    return (
        f"--band-bg:{theme['bg']};--band-text:{theme['text']};"
        f"--band-accent:{theme['accent']};--band-on-accent:{on_color(theme['accent'])};"
    )


# --- Blocks -----------------------------------------------------------------

BLOCK_KINDS = ("link", "heading", "divider", "embed")
MAX_BLOCKS = 40

# Host suffix → the platform name shown as a small tag on the link button.
PLATFORMS = (
    ("bandcamp.com", "Bandcamp"),
    ("instagram.com", "Instagram"),
    ("spotify.com", "Spotify"),
    ("youtube.com", "YouTube"),
    ("youtu.be", "YouTube"),
    ("soundcloud.com", "SoundCloud"),
    ("music.apple.com", "Apple Music"),
    ("tiktok.com", "TikTok"),
    ("facebook.com", "Facebook"),
    ("deezer.com", "Deezer"),
    ("tidal.com", "Tidal"),
    ("linktr.ee", "Linktree"),
    ("discogs.com", "Discogs"),
    ("patreon.com", "Patreon"),
    ("ko-fi.com", "Ko-fi"),
    ("bigcartel.com", "Big Cartel"),
)


def platform_of(url):
    """The platform name for a link, or None for a plain website."""
    host = (urlparse(url).hostname or "").lower()
    for suffix, name in PLATFORMS:
        if host == suffix or host.endswith("." + suffix):
            return name
    return None


_IFRAME_SRC = re.compile(r"""<iframe[^>]*\ssrc=["']([^"']+)["']""", re.IGNORECASE)
_YOUTUBE_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_SPOTIFY_KINDS = ("track", "album", "playlist", "artist", "episode", "show")
_SPOTIFY_ID = re.compile(r"^[A-Za-z0-9]{10,40}$")
_BANDCAMP_PATH = re.compile(r"^[A-Za-z0-9=/_.-]{1,300}$")

# The hosts a click-to-load player may frame; services/security.py lists
# them in frame-src.
EMBED_HOSTS = (
    "https://bandcamp.com",
    "https://open.spotify.com",
    "https://www.youtube-nocookie.com",
    "https://w.soundcloud.com",
)


def embed_src(raw):
    """(provider, player URL) for what a band pasted: a page URL or the
    whole <iframe> embed code from Bandcamp, Spotify, YouTube or
    SoundCloud. The player URL is rebuilt from the parts we recognise, never
    passed through. None when nothing is recognised.
    """
    raw = (raw or "").strip()
    match = _IFRAME_SRC.search(raw)
    if match:
        raw = match.group(1).replace("&amp;", "&")
    if raw.startswith("//"):
        raw = "https:" + raw
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower()
    parts = [p for p in parsed.path.split("/") if p]

    if host == "youtu.be" and parts:
        video = parts[0]
    elif host.endswith(("youtube.com", "youtube-nocookie.com")):
        query = parse_qs(parsed.query)
        if parts[:1] == ["watch"]:
            video = (query.get("v") or [""])[0]
        elif len(parts) >= 2 and parts[0] in ("embed", "shorts", "live"):
            video = parts[1]
        else:
            video = ""
    else:
        video = None
    if video is not None:
        if not _YOUTUBE_ID.match(video):
            return None
        return "youtube", f"https://www.youtube-nocookie.com/embed/{video}"

    if host == "open.spotify.com":
        if parts and parts[0].startswith("intl-"):
            parts = parts[1:]
        if parts[:1] == ["embed"]:
            parts = parts[1:]
        if (
            len(parts) >= 2
            and parts[0] in _SPOTIFY_KINDS
            and _SPOTIFY_ID.match(parts[1])
        ):
            return "spotify", f"https://open.spotify.com/embed/{parts[0]}/{parts[1]}"
        return None

    if host == "bandcamp.com" and parts[:1] == ["EmbeddedPlayer"]:
        path = "/".join(parts[1:])
        if _BANDCAMP_PATH.match(path):
            return "bandcamp", f"https://bandcamp.com/EmbeddedPlayer/{path}/"
        return None

    if host == "w.soundcloud.com" and parts[:1] == ["player"]:
        track = (parse_qs(parsed.query).get("url") or [""])[0]
        if is_safe_link(track) and (urlparse(track).hostname or "").endswith(
            "soundcloud.com"
        ):
            return (
                "soundcloud",
                "https://w.soundcloud.com/player/?url=" + quote(track, safe=""),
            )
        return None
    return None


def embed_height(provider, src):
    """Pixel height for a provider's player: what its own embed code uses."""
    if provider == "spotify":
        return 152 if "/embed/track/" in src or "/embed/episode/" in src else 352
    if provider == "bandcamp":
        return 470 if "size=large" in src else 120
    if provider == "soundcloud":
        return 166
    return None  # YouTube: 16:9, sized by CSS


def parse_blocks(form):
    """([(kind, label, url)], [message]) from the editor's parallel
    block_kind / block_label / block_url lists, in the order posted. Empty
    rows are dropped; bad rows are reported, never silently mangled.
    """
    kinds = form.getlist("block_kind")
    labels = form.getlist("block_label")
    urls = form.getlist("block_url")
    blocks, problems = [], []
    for i, kind in enumerate(kinds):
        label = (labels[i] if i < len(labels) else "").strip()[:120]
        url = (urls[i] if i < len(urls) else "").strip()
        if kind not in BLOCK_KINDS:
            continue
        if kind == "divider":
            blocks.append(("divider", None, None))
        elif kind == "heading":
            if label:
                blocks.append(("heading", label, None))
        elif kind == "link":
            if not url and not label:
                continue
            if not is_safe_link(url) or len(url) > 500:
                problems.append(
                    _l(
                        "“%(label)s”: links must start with http:// or https://.",
                        label=label or url,
                    )
                )
                continue
            blocks.append(("link", label or None, url))
        elif kind == "embed":
            if not url:
                continue
            found = embed_src(url)
            if found is None:
                problems.append(
                    _l(
                        "Couldn't make a player from “%(url)s”. Paste a "
                        "Bandcamp, Spotify, YouTube or SoundCloud link or "
                        "embed code.",
                        url=url[:80],
                    )
                )
                continue
            blocks.append(("embed", label or None, found[1]))
    if len(blocks) > MAX_BLOCKS:
        problems.append(_l("A page can hold at most %(num)d blocks.", num=MAX_BLOCKS))
    return blocks, problems


def replace_blocks(profile, blocks):
    """Stage *profile*'s blocks as exactly *blocks*, in order."""
    profile.blocks.clear()
    db.session.flush()
    for position, (kind, label, url) in enumerate(blocks):
        profile.blocks.append(
            BandBlock(position=position, kind=kind, label=label, url=url)
        )


def block_view(block):
    """What the template needs for one block (a BandBlock or a dict)."""
    kind = block.kind
    url = block.url
    view = {"kind": kind, "label": block.label, "url": url}
    if kind == "link":
        view["platform"] = platform_of(url)
        view["text"] = block.label or view["platform"] or _bare(url)
    elif kind == "embed":
        found = embed_src(url)
        if found is None:
            return None
        view["provider"], view["src"] = found
        view["height"] = embed_height(*found)
    return view


def _bare(url):
    return url.split("://", 1)[-1].rstrip("/")


# --- Who may edit -----------------------------------------------------------


def act_for(slug):
    return Act.query.filter_by(slug=slug).first()


def can_edit(user, act):
    if user is None or act is None:
        return False
    if user.is_admin:
        return True
    return (
        BandMember.query.filter_by(act_id=act.id, submitter_id=user.id).first()
        is not None
    )


def bands_of(user):
    """The Act rows *user* may edit through membership, by name."""
    if user is None:
        return []
    return (
        Act.query.join(BandMember, BandMember.act_id == Act.id)
        .filter(BandMember.submitter_id == user.id)
        .order_by(Act.name.asc())
        .all()
    )


def members_by_act():
    """{act_id: [BandMember]} for the admin list."""
    grouped = {}
    for member in BandMember.query.join(BandMember.submitter).all():
        grouped.setdefault(member.act_id, []).append(member)
    return grouped


def profile_for(act, create=False):
    if act is None:
        return None
    profile = BandProfile.query.filter_by(act_id=act.id).first()
    if profile is None and create:
        profile = BandProfile(act_id=act.id, theme=json.dumps(DEFAULT_THEME))
        db.session.add(profile)
        db.session.flush()
    return profile


# --- What the page shows from the line-ups ----------------------------------

FLYER_WALL_LIMIT = 24


def flyer_wall(event_ids):
    """Flyers of the band's shows, newest first, one per image."""
    if not event_ids:
        return []
    events = (
        Event.query.filter(Event.id.in_(event_ids), Event.flyer.isnot(None))
        .order_by(Event.date.desc())
        .all()
    )
    seen, wall = set(), []
    for event in events:
        if event.flyer and event.flyer not in seen:
            seen.add(event.flyer)
            wall.append(event)
        if len(wall) >= FLYER_WALL_LIMIT:
            break
    return wall


# --- The /bands/ directory --------------------------------------------------

DIRECTORY_GENRES = 3


@cache.memoize()
def band_directory():
    """One entry per band page, for /bands/, in display order: bands with
    shows coming up first (soonest first), then the rest by shows listed.

    Keys: slug, name, place, upcoming, shows, next_date, cantons (slugs of
    the cantons the band has played or will play in), genres ([(slug, name)],
    its most frequent parent genres with a page), logo. Cached; bust_cache()
    on any event, venue or band-profile write invalidates it.
    """
    # Lazy imports: acts and genres pull in the event services.
    from diytracker.services.acts import band_pages
    from diytracker.services.genres import known_genre_directory
    from diytracker.services.seo import slugify
    from diytracker.utils import CANTONS, resolve_canton

    pages = band_pages()
    event_ids = {eid for info in pages.values() for eid in info["event_ids"]}
    events = {
        event.id: event
        for event in Event.query.options(
            joinedload(Event.venue),
            selectinload(Event.genre_links).joinedload(EventGenre.genre),
        ).filter(Event.id.in_(event_ids))
    }
    known_genres = known_genre_directory()
    logos = {
        act.slug: profile.logo
        for profile, act in db.session.query(BandProfile, Act)
        .join(Act, BandProfile.act_id == Act.id)
        .filter(BandProfile.logo.isnot(None))
    }

    def canton_of(venue):
        name = CANTONS.get(resolve_canton(venue.canton, venue.city))
        return slugify(name) if name else None

    entries = []
    for slug, info in pages.items():
        shows = [events[eid] for eid in info["event_ids"] if eid in events]
        upcoming = sorted(
            (events[eid] for eid in info["upcoming_ids"] if eid in events),
            key=lambda event: event.date,
        )
        genre_counts = Counter(
            name for event in shows for name in event.parent_genre_names
        )
        genres = [
            (slugify(name), name)
            for name, _count in genre_counts.most_common()
            if slugify(name) in known_genres
        ][:DIRECTORY_GENRES]
        entries.append(
            {
                "slug": slug,
                "name": info["name"],
                "place": info["place"],
                "upcoming": len(upcoming),
                "shows": len(shows),
                "next_date": upcoming[0].date if upcoming else None,
                "cantons": sorted(
                    {c for event in shows if (c := canton_of(event.venue))}
                ),
                "genres": genres,
                "logo": logos.get(slug),
            }
        )

    def order(entry):
        if entry["next_date"]:
            return (0, entry["next_date"].timestamp(), entry["name"].casefold())
        return (1, -entry["shows"], entry["name"].casefold())

    return sorted(entries, key=order)


# --- The band's zone of the page --------------------------------------------


def zone_context(name, place, profile, theme=None, blocks=None):
    """Everything the band zone (_partials/band_zone.html) renders, for the
    public page and the editor's preview alike. *theme* and *blocks* override
    the stored ones (the editor re-renders unsaved input).
    """
    if theme is None:
        theme = clean_theme(profile.theme if profile else None)
    if blocks is None:
        blocks = list(profile.blocks) if profile else []
    # Claimed means a band member can edit the page. A profile an admin
    # pre-filled (flask bands seed) still pitches the page to the band.
    claimed = (
        profile is not None
        and BandMember.query.filter_by(act_id=profile.act_id).first() is not None
    )
    return {
        "name": name,
        "place": place,
        "claimed": claimed,
        "prefilled": profile is not None and not claimed,
        "bio": profile.bio if profile else None,
        "logo": profile.logo if profile else None,
        "header_image": profile.header_image if profile else None,
        "theme": theme,
        "style": theme_style(theme),
        "blocks": [view for view in map(block_view, blocks) if view],
    }


# --- Pre-filled pages -------------------------------------------------------

# Avatars are fetched from Linktree, Bandcamp and mx3 only, never a free URL.
# mx3.ch redirects to its storage host.
SEED_IMAGE_HOSTS = ("ugc.production.linktr.ee", "f4.bcbits.com", "mx3.ch")
SEED_IMAGE_MAX_BYTES = 5 * 1024 * 1024
_IMAGE_EXT = ((b"\xff\xd8\xff", "jpg"), (b"\x89PNG\r\n\x1a\n", "png"), (b"GIF8", "gif"))


def _fetch_seed_image(url):
    """The bytes at *url* when it is an https image on an allowed host,
    else None. Network errors are None too: a page without its avatar is
    still worth seeding.
    """
    import urllib.request

    parsed = urlparse(url or "")
    if parsed.scheme != "https" or parsed.hostname not in SEED_IMAGE_HOSTS:
        return None
    if parsed.hostname == "mx3.ch":
        time.sleep(2)  # its robots.txt asks for this Crawl-delay
    # https on an allowlisted host only, checked just above.
    request = urllib.request.Request(url, headers={"User-Agent": "diytracker"})  # noqa: S310 - scheme and host checked above
    try:
        with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 - scheme and host checked above
            data = response.read(SEED_IMAGE_MAX_BYTES + 1)
    except OSError:
        return None
    return data if len(data) <= SEED_IMAGE_MAX_BYTES else None


def _save_avatar(entry, upload_folder, fetch_image=None):
    """Download the entry's avatar into *upload_folder*. Returns its path, or
    None when there is none or it couldn't be loaded.
    """
    from io import BytesIO

    from werkzeug.datastructures import FileStorage

    from diytracker.services.uploads import save_flyer_file

    data = (fetch_image or _fetch_seed_image)(entry.get("avatar"))
    if not data:
        return None
    ext = next((e for magic, e in _IMAGE_EXT if data.startswith(magic)), None)
    if ext is None:
        return None
    return save_flyer_file(
        FileStorage(stream=BytesIO(data), filename=f"avatar.{ext}"), upload_folder
    )


def fill_logo(act, entry, upload_folder, fetch_image=None):
    """Stage the entry's avatar as logo on a pre-filled page that has none,
    and change nothing else on it. Returns (written, problems). A page a band
    member can edit is left alone.
    """
    profile = profile_for(act)
    if profile is None:
        return False, ["no profile"]
    if profile.logo:
        return False, ["already has a logo"]
    if BandMember.query.filter_by(act_id=act.id).first() is not None:
        return False, ["claimed by the band, never overwritten"]
    if not entry.get("avatar"):
        return False, ["no avatar in the file"]
    logo = _save_avatar(entry, upload_folder, fetch_image)
    if logo is None:
        return False, ["avatar not loaded"]
    profile.logo = logo
    return True, []


def seed_profile(act, entry, upload_folder, fetch_image=None, overwrite=False):
    """Stage a pre-filled profile for *act* from one entry of a research file
    (data/band_linktrees.json and the like): bio, blocks and the avatar as
    logo. Returns (written, problems). Runs the blocks through the editor's
    own validation; any bad block skips the band.

    A band that already has a profile is left alone, unless *overwrite*: then
    a pre-filled profile gets the entry's bio, blocks and logo (theme, header
    image and the show_* switches stay as they are). A page a band member can
    edit is never overwritten: that is the band's own work, with no history.
    """
    from werkzeug.datastructures import MultiDict

    existing = profile_for(act)
    if existing is not None:
        if not overwrite:
            return False, ["already has a profile"]
        if BandMember.query.filter_by(act_id=act.id).first() is not None:
            return False, ["claimed by the band, never overwritten"]
    form = MultiDict()
    for kind, label, url in entry.get("blocks", []):
        form.add("block_kind", kind)
        form.add("block_label", label or "")
        form.add("block_url", url or "")
    blocks, problems = parse_blocks(form)
    if problems:
        # Lazy messages; the locale selector reads the request, and the CLI
        # has none, so render them in English.
        from flask_babel import force_locale

        with force_locale("en"):
            return False, [str(p) for p in problems]

    logo = _save_avatar(entry, upload_folder, fetch_image)
    if entry.get("avatar") and logo is None:
        problems.append("avatar not loaded")
        if existing is not None and existing.logo:
            # A failed download must not wipe the logo an earlier run got.
            logo = existing.logo
            problems.append("kept the previous logo")

    profile = existing or profile_for(act, create=True)
    profile.bio = (entry.get("bio") or "").strip()[:1500] or None
    profile.logo = logo
    replace_blocks(profile, blocks)
    return True, problems
