"""Flyer upload pipeline — validation, magic-byte checks, and resizing.

These run the real Pillow code path against generated images rather than
mocking it, since the resize/format handling is the point of the module.
"""

import io
from pathlib import Path

import pytest
from PIL import ExifTags, Image
from PIL.PngImagePlugin import PngInfo
from werkzeug.datastructures import FileStorage

from diytracker.services.uploads import save_flyer_file


def _png(size=(100, 100), color=(255, 0, 0)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    buf.seek(0)
    return buf


def _filestorage(buf, filename):
    return FileStorage(stream=buf, filename=filename, content_type="image/png")


class TestSaveFlyer:
    def test_saves_valid_png(self, tmp_path):
        fs = _filestorage(_png(), "flyer.png")
        path = save_flyer_file(fs, str(tmp_path))
        assert path is not None
        # Filenames are randomised server-side; only the extension survives.
        # (Not counting the WebP copies written next to it.)
        saved = [p for p in tmp_path.iterdir() if p.suffix != ".webp"]
        assert len(saved) == 1
        assert saved[0].suffix == ".png"

    def test_same_filename_does_not_overwrite(self, tmp_path):
        path_a = save_flyer_file(_filestorage(_png(), "flyer.png"), str(tmp_path))
        path_b = save_flyer_file(
            _filestorage(_png(color=(0, 255, 0)), "flyer.png"), str(tmp_path)
        )
        assert path_a != path_b
        assert len([p for p in tmp_path.iterdir() if p.suffix != ".webp"]) == 2

    def test_rejects_disallowed_extension(self, tmp_path):
        fs = _filestorage(_png(), "flyer.txt")
        assert save_flyer_file(fs, str(tmp_path)) is None

    def test_rejects_extension_content_mismatch(self, tmp_path):
        """A .png whose bytes aren't an image must fail the magic-byte check."""
        fake = io.BytesIO(b"this is not an image")
        fs = _filestorage(fake, "evil.png")
        assert save_flyer_file(fs, str(tmp_path)) is None

    def test_no_file_returns_none(self, tmp_path):
        assert save_flyer_file(None, str(tmp_path)) is None
        empty = _filestorage(io.BytesIO(b""), "")
        assert save_flyer_file(empty, str(tmp_path)) is None

    def test_large_image_is_downscaled(self, tmp_path):
        fs = _filestorage(_png(size=(2000, 1500)), "big.png")
        path = save_flyer_file(fs, str(tmp_path))
        with Image.open(path) as img:
            assert max(img.size) <= 800

    def test_small_image_left_untouched(self, tmp_path):
        fs = _filestorage(_png(size=(200, 200)), "small.png")
        path = save_flyer_file(fs, str(tmp_path))
        with Image.open(path) as img:
            assert img.size == (200, 200)

    def test_filename_is_sanitised(self, tmp_path):
        fs = _filestorage(_png(), "../../etc/passwd.png")
        path = save_flyer_file(fs, str(tmp_path))
        # The stored name is generated server-side; traversal input is inert.
        assert path is not None
        assert str(tmp_path) in path
        assert ".." not in path.split(str(tmp_path), 1)[1]


def _truncated(magic, ext):
    """A file that passes the magic-byte check and then isn't an image.

    validate_image_content() only inspects the first 8 bytes, so everything
    past the magic number reaches Pillow unverified. These used to raise
    UnidentifiedImageError / "image file is truncated" straight out of the
    view — a 500 on /submit and on POST /api/ingest, whose documented contract
    is 422 and whose pusher aborts its whole run on an unexpected status.
    """
    return _filestorage(io.BytesIO(magic + b"\x00garbage" * 20), f"evil.{ext}")


class TestRejectsUndecodableFiles:
    def test_truncated_png_is_rejected(self, tmp_path):
        assert (
            save_flyer_file(_truncated(b"\x89PNG\r\n\x1a\n", "png"), str(tmp_path))
            is None
        )

    def test_truncated_jpeg_is_rejected(self, tmp_path):
        assert (
            save_flyer_file(_truncated(b"\xff\xd8\xff", "jpg"), str(tmp_path)) is None
        )

    def test_truncated_gif_is_rejected(self, tmp_path):
        # GIFs are never resized, so before the explicit load() they were
        # never decoded at all and any GIF-prefixed bytes were accepted.
        assert save_flyer_file(_truncated(b"GIF89a", "gif"), str(tmp_path)) is None

    def test_rejected_upload_leaves_nothing_on_disk(self, tmp_path):
        save_flyer_file(_truncated(b"\x89PNG\r\n\x1a\n", "png"), str(tmp_path))
        assert list(tmp_path.iterdir()) == []

    def test_a_real_image_still_round_trips(self, tmp_path):
        path = save_flyer_file(_filestorage(_png(), "ok.png"), str(tmp_path))
        assert path is not None
        assert (tmp_path / path.rsplit("/", 1)[-1]).exists()


def _png_header(width, height):
    """Just a PNG signature and IHDR declaring *width* x *height*: enough for
    Image.open(), which reads only the header, without allocating a canvas."""
    import struct
    import zlib

    def chunk(kind, data):
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data))
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(b"\x00"))
        + chunk(b"IEND", b"")
    )


class TestDecompressionBomb:
    """Pillow only errors above 2x MAX_IMAGE_PIXELS (~179M) and just warns
    below it, so a 13000x13000 canvas (~169M pixels, a few hundred KB as a
    single-colour PNG) used to be decoded in full: ~0.7 GB per upload."""

    def test_oversized_canvas_refused_before_decoding(self):
        import pytest

        from diytracker.services.uploads import ImageTooLargeError, open_image

        with pytest.raises(ImageTooLargeError):
            open_image(io.BytesIO(_png_header(13000, 13000)))

    def test_save_rejects_and_removes_oversized_upload(self, tmp_path, monkeypatch):
        from diytracker.services import uploads

        monkeypatch.setattr(uploads, "MAX_IMAGE_PIXELS", 99 * 99)
        assert save_flyer_file(_filestorage(_png(), "flyer.png"), str(tmp_path)) is None
        assert list(tmp_path.iterdir()) == []

    def test_prepare_image_refuses_oversized_canvas(self):
        import pytest

        from diytracker.services.flyer_extract import prepare_image

        with pytest.raises(ValueError, match="not a readable image"):
            prepare_image(_png_header(13000, 13000))


class TestFlyerVariants:
    def _jpeg(self, size):
        buf = io.BytesIO()
        Image.new("RGB", size, (10, 200, 30)).save(buf, format="JPEG")
        buf.seek(0)
        return buf

    def test_upload_writes_webp_copies(self, tmp_path):
        from diytracker.services.uploads import variant_path

        path = save_flyer_file(
            _filestorage(self._jpeg((725, 800)), "f.jpg"), str(tmp_path)
        )
        small, large = variant_path(path, 400), variant_path(path, 800)
        with Image.open(small) as img:
            assert img.format == "WEBP"
            assert img.width == 400
        with Image.open(large) as img:
            assert img.width == 725  # never upscaled

    def test_small_flyer_gets_one_copy(self, tmp_path):
        from diytracker.services.uploads import variant_path

        path = save_flyer_file(
            _filestorage(self._jpeg((300, 400)), "f.jpg"), str(tmp_path)
        )
        assert variant_path(path, 400).exists()
        assert not variant_path(path, 800).exists()

    def test_gif_gets_no_copies(self, tmp_path):
        from diytracker.services.uploads import variant_path

        buf = io.BytesIO()
        Image.new("P", (500, 500)).save(buf, format="GIF")
        buf.seek(0)
        path = save_flyer_file(_filestorage(buf, "f.gif"), str(tmp_path))
        assert path
        assert not variant_path(path, 400).exists()

    def test_flyer_image_lists_size_and_srcset(self, app, tmp_path):
        from diytracker.services.uploads import flyer_image

        path = save_flyer_file(
            _filestorage(self._jpeg((725, 800)), "f.jpg"), str(tmp_path)
        )
        info = flyer_image(path)
        assert (info["width"], info["height"]) == (725, 800)
        stem = "/" + path.lstrip("/").rsplit(".", 1)[0]
        assert info["srcset"] == f"{stem}-400.webp 400w, {stem}-800.webp 725w"

    def test_remote_flyer_passes_through(self, app):
        from diytracker.services.uploads import flyer_image

        info = flyer_image("https://example.org/f.jpg")
        assert info == {
            "src": "https://example.org/f.jpg",
            "width": None,
            "height": None,
            "srcset": "",
        }
        assert flyer_image(None) is None

    def test_backfill_command(self, app, tmp_path):
        from diytracker.services.uploads import variant_path

        app.config["UPLOAD_FOLDER"] = str(tmp_path)
        (tmp_path / "old.jpg").write_bytes(self._jpeg((725, 800)).getvalue())
        runner = app.test_cli_runner()
        result = runner.invoke(args=["flyers", "backfill"])
        assert result.exit_code == 0, result.output
        assert "2 WebP cop(ies) written" in result.output
        assert variant_path(tmp_path / "old.jpg", 400).exists()
        # Rerunning writes nothing new.
        result = runner.invoke(args=["flyers", "backfill"])
        assert "0 WebP cop(ies) written" in result.output


class TestPhoneMetadata:
    @pytest.mark.parametrize("fmt", ["JPEG", "PNG"])
    @pytest.mark.parametrize("size", [(600, 400), (1600, 1200)])
    def test_photo_is_upright_and_has_no_metadata(self, tmp_path, fmt, size):
        exif = Image.Exif()
        exif[ExifTags.Base.Orientation] = 6
        exif.get_ifd(ExifTags.IFD.GPSInfo)[ExifTags.GPS.GPSLatitudeRef] = "N"
        # Left half red: after the quarter turn it is the top half.
        photo = Image.new("RGB", size, "blue")
        photo.paste("red", (0, 0, size[0] // 2, size[1]))
        buf = io.BytesIO()
        if fmt == "JPEG":
            extra = {"xmp": b"<x>secret-place</x>"}
        else:
            extra = {"pnginfo": PngInfo()}
            extra["pnginfo"].add_text("Comment", "secret-place")
        photo.save(buf, format=fmt, exif=exif, **extra)
        assert b"secret-place" in buf.getvalue()
        buf.seek(0)

        name = "p.jpg" if fmt == "JPEG" else "p.png"
        path = save_flyer_file(_filestorage(buf, name), str(tmp_path))

        assert b"secret-place" not in Path(path).read_bytes()
        with Image.open(path) as img:
            assert not img.getexif()
            assert img.height > img.width
            red, _green, blue = img.convert("RGB").getpixel((img.width // 2, 20))
            assert red > 200
            assert blue < 50
