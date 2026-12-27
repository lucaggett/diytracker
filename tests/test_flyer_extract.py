"""Reading an uploaded flyer into the submit form (services/flyer_extract.py,
POST /api/extract_flyer). The Claude API is never called: read_flyer's
client is replaced by a fake.
"""

import io
from datetime import date
from types import SimpleNamespace
from typing import ClassVar

import anthropic
import httpx2
import pytest
from PIL import ExifTags, Image

from diytracker.services import flyer_extract
from diytracker.services.flyer_extract import (
    FlyerEvent,
    prepare_image,
    read_flyer,
    to_form_fields,
)


def _image_bytes(fmt="PNG", size=(40, 60)):
    out = io.BytesIO()
    Image.new("RGB", size, "white").save(out, format=fmt)
    return out.getvalue()


def _flyer(**kw):
    values = {
        "name": None,
        "date": None,
        "end_date": None,
        "doors": None,
        "venue_name": None,
        "venue_city": None,
        "venue_address": None,
        "acts": [],
        "ticket_price": None,
        "ticket_link": None,
    }
    values.update(kw)
    return FlyerEvent(**values)


class FakeClient:
    """Stands in for anthropic.Anthropic; records each parse() call."""

    calls: ClassVar[list] = []
    response = None
    error = None

    def __init__(self, **kwargs):
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    def _parse(self, **kwargs):
        FakeClient.calls.append(kwargs)
        if FakeClient.error is not None:
            raise FakeClient.error
        return FakeClient.response


@pytest.fixture
def fake_claude(monkeypatch):
    FakeClient.calls = []
    FakeClient.error = None
    FakeClient.response = SimpleNamespace(
        stop_reason="end_turn",
        parsed_output=_flyer(),
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
    )
    monkeypatch.setattr(anthropic, "Anthropic", FakeClient)
    return FakeClient


@pytest.fixture
def reader_on(app, tmp_path, monkeypatch):
    monkeypatch.setitem(app.config, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(flyer_extract, "_lock_dir", lambda: tmp_path)
    return app


class TestPrepareImage:
    def test_small_png_is_sent_as_is(self):
        data = _image_bytes("PNG")
        assert prepare_image(data) == (data, "image/png")

    def test_large_image_is_scaled_down_to_jpeg(self):
        image, media_type = prepare_image(_image_bytes("PNG", size=(3000, 2000)))
        assert media_type == "image/jpeg"
        with Image.open(io.BytesIO(image)) as img:
            assert max(img.size) == 1568

    def test_gif_is_sent_as_jpeg(self):
        _image, media_type = prepare_image(_image_bytes("GIF"))
        assert media_type == "image/jpeg"

    def test_sideways_photo_is_turned_upright(self):
        exif = Image.Exif()
        exif[ExifTags.Base.Orientation] = 6
        buf = io.BytesIO()
        Image.new("RGB", (60, 40)).save(buf, format="JPEG", exif=exif)
        image, _media_type = prepare_image(buf.getvalue())
        with Image.open(io.BytesIO(image)) as img:
            assert img.size == (40, 60)

    def test_garbage_is_not_an_image(self):
        with pytest.raises(ValueError, match="not a readable image"):
            prepare_image(b"\x89PNG\r\n\x1a\nnot really")


class TestToFormFields:
    def test_known_venue_becomes_its_id(self, make_venue):
        venue = make_venue(name="Kasheme", city="Zürich")
        fields = to_form_fields(_flyer(venue_name="kasheme", venue_city="Zürich"))
        assert fields["venue_id"] == venue.id
        assert "venue_new" not in fields

    def test_unknown_venue_fills_the_new_venue_fields(self, app):
        fields = to_form_fields(
            _flyer(venue_name="Neuer Keller", venue_city="Bern", venue_address="X 1")
        )
        assert fields["venue_new"] == {
            "name": "Neuer Keller",
            "city": "Bern",
            "address": "X 1",
            "plz": None,
            "canton": "BE",
        }

    def test_new_venue_postcode_is_kept_only_if_swiss(self, app):
        def plz(value):
            return to_form_fields(
                _flyer(venue_name="Neuer Keller", venue_city="Bern", venue_plz=value)
            )["venue_new"]["plz"]

        assert plz("3011") == "3011"
        assert plz(" 3011 ") == "3011"
        assert plz("D-79539") is None

    def test_values_are_normalised_and_bad_ones_dropped(self, app):
        fields = to_form_fields(
            _flyer(
                name="  Winter Fest ",
                date="2026-12-24",
                end_date="2026-12-24",
                doors="20.30",
                acts=["Zodiak (ZH)", " ", "The Piss"],
                ticket_price="15.-",
                ticket_link="tickets.example.ch/x",
            )
        )
        assert fields == {
            "name": "Winter Fest",
            "date": "2026-12-24",
            "doors": "20:30",
            "acts": "Zodiak (ZH), The Piss",
            "ticket_price": "15.-",
            "ticket_link": "https://tickets.example.ch/x",
        }

    def test_unparseable_date_and_time_are_left_out(self, app):
        fields = to_form_fields(_flyer(date="24. Dez", doors="late"))
        assert fields == {}


class TestReadFlyer:
    def _read(self, model="claude-opus-5-5"):
        return read_flyer(
            b"img",
            "image/png",
            model=model,
            api_key="k",
            today=date(2026, 12, 10),
            system="prompt",
        )

    def test_returns_the_parsed_answer(self, fake_claude):
        fake_claude.response.parsed_output = _flyer(name="Show")
        flyer, usage = self._read()
        assert flyer.name == "Show"
        assert usage.input_tokens == 10
        call = fake_claude.calls[0]
        assert call["output_format"] is FlyerEvent
        assert "Today is 2026-12-10" in call["messages"][0]["content"][1]["text"]

    def test_opus_gets_a_refusal_fallback_haiku_does_not(self, fake_claude):
        self._read("claude-opus-5-5")
        self._read("claude-haiku-5-5")
        assert fake_claude.calls[0]["fallbacks"] == "default"
        assert "fallbacks" not in fake_claude.calls[1]

    def test_refusal_reads_nothing(self, fake_claude):
        fake_claude.response.stop_reason = "refusal"
        assert self._read()[0] is None

    def test_api_error_reads_nothing(self, fake_claude):
        fake_claude.error = anthropic.APITimeoutError(
            request=httpx2.Request("POST", "https://api.anthropic.com")
        )
        assert self._read() == (None, None)


class TestExtractFlyerEndpoint:
    def _post(self, client, data=None):
        files = {} if data is None else {"flyer": (io.BytesIO(data), "f.png")}
        return client.post(
            "/api/extract_flyer", data=files, content_type="multipart/form-data"
        )

    def test_needs_a_login(self, client, reader_on):
        resp = self._post(client, _image_bytes())
        assert resp.status_code in (302, 401, 403)

    def test_off_without_an_api_key(self, client, login, make_user, monkeypatch, app):
        monkeypatch.setitem(app.config, "ANTHROPIC_API_KEY", "")
        login(make_user())
        assert self._post(client, _image_bytes()).status_code == 404

    def test_rejects_a_missing_or_broken_image(
        self, client, login, make_user, reader_on
    ):
        login(make_user())
        assert self._post(client).status_code == 400
        assert self._post(client, b"GIF89a-garbage").status_code == 400

    def test_returns_the_fields_read(
        self, client, login, make_user, reader_on, fake_claude
    ):
        login(make_user())
        fake_claude.response.parsed_output = _flyer(date="2026-12-24", acts=["Zodiak"])
        resp = self._post(client, _image_bytes())
        assert resp.status_code == 200
        assert resp.get_json() == {"fields": {"date": "2026-12-24", "acts": "Zodiak"}}

    def test_nothing_read_is_an_empty_answer(
        self, client, login, make_user, reader_on, fake_claude
    ):
        login(make_user())
        fake_claude.response.stop_reason = "refusal"
        resp = self._post(client, _image_bytes())
        assert resp.status_code == 200
        assert resp.get_json() == {"fields": {}}

    def test_busy_when_every_slot_is_taken(
        self, client, login, make_user, reader_on, fake_claude
    ):
        login(make_user())
        with flyer_extract.extraction_slot() as a, flyer_extract.extraction_slot() as b:
            assert a and b
            assert self._post(client, _image_bytes()).status_code == 503
        assert self._post(client, _image_bytes()).status_code == 200


class TestSubmitPage:
    def test_offers_the_reader_when_configured(
        self, client, login, make_user, reader_on
    ):
        login(make_user())
        html = client.get("/submit").get_data(as_text=True)
        assert "flyerReader" in html
        assert "/api/extract_flyer" in html

    def test_no_reader_without_a_key(self, client, login, make_user, app, monkeypatch):
        monkeypatch.setitem(app.config, "ANTHROPIC_API_KEY", "")
        login(make_user())
        html = client.get("/submit").get_data(as_text=True)
        assert "flyerReader" not in html


def test_api_timeout_fits_inside_the_gunicorn_worker_timeout():
    """One SDK retry on a 30s timeout outlived gunicorn's (implicit) 30s
    worker timeout: the worker was killed and the paid call wasted."""
    import runpy

    from diytracker.paths import ROOT
    from diytracker.services import flyer_extract

    worker_timeout = runpy.run_path(str(ROOT / "gunicorn_conf.py"))["timeout"]
    assert worker_timeout > flyer_extract._TIMEOUT_S * 1.5
