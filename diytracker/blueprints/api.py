import hmac
import json

from flask import Blueprint, current_app, jsonify, request

from diytracker.models import Venue
from diytracker.services.acts import known_band_names, lineup_preview
from diytracker.services.auth import login_required
from diytracker.services.cache import cache
from diytracker.services.genre_catalog import listed_genre_names
from diytracker.services.ingest import ingest_event
from diytracker.services.limits import limiter
from diytracker.services.tags import tag_names
from diytracker.services.transaction import unit_of_work

bp = Blueprint("api", __name__)


@bp.route("/get_genres")
@cache.cached()
def get_genres():
    # The picker's choices: listed genres only. Unlisted ones (from scrapes
    # and free entry) stay on their events until an admin files them.
    return jsonify({"genres": listed_genre_names()})


@bp.route("/get_tags")
@cache.cached()
def get_tags():
    # The tag picker's choices: every tag (tags have no unlisted state).
    return jsonify({"tags": tag_names()})


@bp.route("/status")
def status():
    return jsonify({"status": 200})


@bp.route("/get_venues")
@cache.cached()
def get_venues():
    venues = Venue.query.order_by(Venue.name.asc()).all()
    venue_list = [
        {
            "id": venue.id,
            "name": venue.name,
            "address": venue.address,
            "city": venue.city,
            "plz": venue.plz,
            "canton": venue.canton,
            "coords": venue.coords or "N/A",
        }
        for venue in venues
    ]
    return jsonify({"venues": venue_list})


@bp.route("/api/lineup_match")
@login_required
@limiter.limit("600 per hour")
def lineup_match():
    """The submit page's band picker: what each act of a typed line-up
    matches (services/acts.match_lineup). Logged in only: it lists bands
    nobody has reviewed yet.
    """
    raw = (request.args.get("acts") or "")[:2000]
    name = (request.args.get("name") or "")[:200] or None
    return jsonify({"acts": lineup_preview(raw, name)})


@bp.route("/api/band_names")
@login_required
def band_names():
    """The event form's acts autocomplete: every band name in the directory.
    Logged in only, like lineup_match: it lists bands nobody has reviewed.
    """
    return jsonify({"bands": known_band_names()})


@bp.route("/api/ingest", methods=["POST"])
@limiter.limit("120 per hour")
def ingest():
    """Push one event into the staging queue (ScrapedEvent).

    The external ingest contract: any source (the Signal eventbot, future
    bots, other machines' scrapers) POSTs here instead of touching the DB.
    Auth is a shared token: `Authorization: Bearer <INGEST_TOKEN>`.

    Two body shapes:
      * application/json — the payload documented in services/ingest.py
      * multipart/form-data — field 'event' (that JSON as a string) plus
        an optional 'flyer' image file (png/jpg/gif, validated + resized)

    Responses: 201 created, 200 duplicate (safe to mark as delivered),
    422 invalid payload, 401 bad token, 503 ingest not configured.
    CSRF-exempt (token-authenticated, no session) — see app.py.
    """
    expected = current_app.config.get("INGEST_TOKEN")
    if not expected:
        return jsonify({"error": "ingest disabled: INGEST_TOKEN not configured"}), 503
    auth = request.headers.get("Authorization", "")
    token = auth[len("Bearer ") :] if auth.startswith("Bearer ") else ""
    if not hmac.compare_digest(token, expected):
        return jsonify({"error": "unauthorized"}), 401

    flyer = None
    if request.content_type and request.content_type.startswith("multipart/"):
        try:
            payload = json.loads(request.form.get("event") or "")
        except json.JSONDecodeError:
            return jsonify(
                {"error": "missing or malformed 'event' JSON form field"}
            ), 400
        flyer = request.files.get("flyer")
    else:
        payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "expected a JSON object payload"}), 400

    with unit_of_work():
        result = ingest_event(
            payload, flyer=flyer, upload_folder=current_app.config.get("UPLOAD_FOLDER")
        )
    if result.status == "created":
        return jsonify({"status": "created", "id": result.record.id}), 201
    if result.status == "duplicate":
        return jsonify({"status": "duplicate", "reason": result.reason}), 200
    return jsonify({"status": "invalid", "error": result.reason}), 422
