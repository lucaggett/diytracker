import secrets
from pathlib import Path

from PIL import Image, ImageOps
from werkzeug.datastructures import FileStorage

from diytracker.paths import ROOT

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif"}
# Deliberately a ROOT-relative string: save_flyer_file() returns it joined with
# the filename, and that value is stored in the DB and rendered as the flyer
# URL (templates/calendar.html). Only the filesystem write resolves against
# ROOT below.
UPLOAD_FOLDER = "static/uploads"
MAGIC_BYTES = [b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF87a", b"GIF89a"]


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def validate_image_content(file_storage):
    header = file_storage.read(8)
    file_storage.seek(0)
    return any(header.startswith(m) for m in MAGIC_BYTES)


_MAX_FLYER_SIDE = 800

# Decoded size cap, checked from the header before any pixel is read. Pillow's
# own guard only *errors* above 2x Image.MAX_IMAGE_PIXELS (~179M pixels) and
# merely warns below that, so a single-colour 13000x13000 PNG of a few hundred
# KB used to decode to ~0.7 GB, and RGB conversion doubled it: a handful of
# parallel uploads could OOM the sync workers. 60M still admits a 48 MP phone
# photo of a flyer.
MAX_IMAGE_PIXELS = 60_000_000


class ImageTooLargeError(ValueError):
    """The image's declared canvas is over MAX_IMAGE_PIXELS."""


def open_image(src):
    """Image.open(*src*) that refuses an oversized canvas before decoding.

    Use it as a context manager in place of Image.open; Image.open only reads
    the header, so the check costs nothing.
    """
    img = Image.open(src)
    if img.width * img.height > MAX_IMAGE_PIXELS:
        img.close()
        raise ImageTooLargeError(f"image is {img.width}x{img.height} pixels")
    return img


def _verify_and_resize_flyer(path):
    """Fully decode the file to prove it is an image, then rewrite it upright,
    downscaled and without metadata (a phone photo carries its GPS position).

    The decode is half the point: validate_image_content() only inspects the
    first 8 bytes, so everything past the magic number is unverified until
    Pillow actually reads it. img.load() is what forces that — without it a
    GIF (which is never resized) was never decoded at all. Raises on anything
    undecodable; save_flyer_file turns that into a rejection.
    """
    with open_image(path) as img:
        # Raises on truncated or corrupt data; open_image() has already
        # refused an oversized canvas before anything was decoded.
        img.load()
        fmt = img.format
        # GIFs are stored as uploaded — thumbnail() would flatten an animation
        # to its first frame. The load() above is what validates them.
        if fmt == "GIF":
            return
        # MPO is a JPEG with extra frames, as some phones write it.
        if fmt == "MPO":
            fmt = "JPEG"
        out = ImageOps.exif_transpose(img)
        out.thumbnail((_MAX_FLYER_SIDE, _MAX_FLYER_SIDE), Image.LANCZOS)
        # Pillow copies some of info (XMP, comments) into the new file. Only
        # what the pixels need to look right stays.
        out.info = {
            key: value
            for key, value in out.info.items()
            if key in ("icc_profile", "transparency")
        }
        save_kw = {
            "format": fmt,
            "optimize": True,
            "icc_profile": out.info.get("icc_profile"),
        }
        if fmt == "JPEG":
            save_kw.update({"quality": 85, "progressive": True})
        out.save(path, **save_kw)


def save_flyer_file(file_storage, upload_folder):
    """Validate, save, and resize a flyer upload. Returns the saved path or None.

    Guards on FileStorage because a form built with obj=... can leak the
    stored path *string* into the field's data when the POST carries no
    file part at all (clients that omit the input entirely).

    Returning None is the only failure mode: every caller treats it as "no
    flyer". The magic-byte check only looks at the first 8 bytes, so a file
    that starts like a PNG and continues as garbage gets this far and then
    blows up inside Pillow — which used to surface as a 500 on /submit and
    on POST /api/ingest (whose documented contract is 422 for bad input, and
    whose pusher aborts its whole run on an unexpected status). A file we
    could not decode is not a flyer, so it is deleted and rejected here.
    """
    if not isinstance(file_storage, FileStorage):
        return None
    if not file_storage.filename:
        return None
    if allowed_file(file_storage.filename) and validate_image_content(file_storage):
        # Random server-side name: avoids collisions between uploads and any
        # filename-derived path issues; only the validated extension is kept.
        ext = file_storage.filename.rsplit(".", 1)[1].lower()
        filename = f"{secrets.token_hex(8)}.{ext}"
        path = str(Path(upload_folder) / filename)
        fs_path = path if Path(path).is_absolute() else str(ROOT / path)
        file_storage.save(fs_path)
        try:
            _verify_and_resize_flyer(fs_path)
        except Exception:  # noqa: BLE001 - any decode failure means "not a flyer"
            # Truncated data, a decompression bomb, an unreadable file: don't
            # leave the rejected bytes sitting in static/uploads/.
            Path(fs_path).unlink(missing_ok=True)
            return None
        # Smaller WebP copies for srcset; the original stays the fallback, so
        # a failure here costs bandwidth, not the upload.
        try:
            write_flyer_variants(fs_path)
        except Exception:  # noqa: BLE001
            for width in VARIANT_WIDTHS:
                variant_path(fs_path, width).unlink(missing_ok=True)
        return path
    return None


# --- Responsive variants ----------------------------------------------------

# Widths of the WebP copies written next to each flyer: 400 for phones and
# the card list, 800 (= _MAX_FLYER_SIDE) for wide and high-density screens.
VARIANT_WIDTHS = (400, 800)
_WEBP_QUALITY = 80


def variant_path(path, width):
    """Where the *width* WebP copy of the flyer at *path* lives:
    x.jpg → x-400.webp. Accepts str or Path; returns a Path.
    """
    path = Path(path)
    return path.with_name(f"{path.stem}-{width}.webp")


def _fs_path(path):
    path = Path(path)
    return path if path.is_absolute() else ROOT / path


def write_flyer_variants(path):
    """Write the WebP copies of the flyer at *path* that don't exist yet.
    Returns the number written. GIFs are skipped (animation), and so is a
    copy that would be no smaller than the one below it.
    """
    fs_path = _fs_path(path)
    written = 0
    with open_image(fs_path) as opened:
        if opened.format == "GIF":
            return 0
        opened.load()
        img = opened
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
        previous = 0
        for width in VARIANT_WIDTHS:
            target = min(width, img.width)
            if target <= previous:
                break
            previous = target
            out = variant_path(fs_path, width)
            if out.exists():
                continue
            copy = img.copy()
            if copy.width > target:
                copy.thumbnail((target, img.height), Image.LANCZOS)
            copy.save(out, format="WEBP", quality=_WEBP_QUALITY, method=6)
            written += 1
    return written


def flyer_image(flyer):
    """What a template needs to render a stored flyer, or None without one:
    {"src", "width", "height", "srcset"}. *src* is root-relative (stored
    paths have no leading slash, so they'd break under /genre/<slug>/);
    width/height (None if unreadable) reserve the space so the page doesn't
    jump; srcset lists the WebP copies that exist ("" if none). Remote URLs
    pass through with no size and no srcset.
    """
    if not flyer:
        return None
    if "://" in flyer:
        return {"src": flyer, "width": None, "height": None, "srcset": ""}
    return _local_flyer_image(flyer)


def _local_flyer_image(flyer):
    # Lazy: keeps this module importable without the cache extension set up.
    from diytracker.services.cache import cache

    key = f"flyer_image:{flyer}"
    info = cache.get(key)
    if info is None:
        info = _read_flyer_image(flyer)
        # Upload names are random and files are never rewritten, so the
        # answer only changes when variants are added: an hour is plenty.
        cache.set(key, info)
    return info


def _read_flyer_image(flyer):
    rel = flyer.lstrip("/")
    info = {"src": "/" + rel, "width": None, "height": None, "srcset": ""}
    # Stored paths are ROOT-relative; an absolute one (tests, or a custom
    # UPLOAD_FOLDER) is used as is.
    fs_path = _fs_path(flyer)
    try:
        with open_image(fs_path) as img:
            info["width"], info["height"] = img.width, img.height
    except Exception:  # noqa: BLE001 - a missing/broken file renders without size
        return info
    parts = []
    for width in VARIANT_WIDTHS:
        out = variant_path(fs_path, width)
        if out.exists():
            shown = min(width, info["width"])
            parts.append(f"/{variant_path(rel, width).as_posix()} {shown}w")
    info["srcset"] = ", ".join(parts)
    return info
