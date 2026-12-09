"""Bands editing their own page: /band/ lists the bands an account may
edit, /band/<slug>/ is the editor with its live preview. Access comes from
BandMember rows that an admin grants on /admin/bands (services/bands.py).
"""

import json
from types import SimpleNamespace

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_babel import gettext as _
from sqlalchemy.orm import joinedload

from diytracker.forms import BandProfileForm
from diytracker.models import Event
from diytracker.services import bands as band_service
from diytracker.services.acts import band_pages
from diytracker.services.audit import record
from diytracker.services.auth import current_user, login_required
from diytracker.services.cache import bust_cache
from diytracker.services.transaction import after_commit, unit_of_work
from diytracker.services.uploads import UPLOAD_FOLDER, save_flyer_file

bp = Blueprint("band", __name__, url_prefix="/band")


def _editable_act_or_403(slug):
    act = band_service.act_for(slug)
    if act is None:
        abort(404)
    if not band_service.can_edit(current_user(), act):
        abort(403)
    return act


@bp.route("/")
@login_required
def dashboard():
    acts = band_service.bands_of(current_user())
    if len(acts) == 1:
        return redirect(url_for("band.edit", slug=acts[0].slug))
    return render_template("band_dashboard.html", acts=acts, pages=band_pages())


def _form_theme(form):
    return {
        "bg": (form.bg.data or "").strip().lower(),
        "text": (form.text.data or "").strip().lower(),
        "accent": (form.accent.data or "").strip().lower(),
        "display_font": form.display_font.data,
        "body_font": form.body_font.data,
        "texture": form.texture.data,
        "buttons": form.buttons.data,
        "align": form.align.data,
        "seasonal": bool(form.seasonal.data),
    }


def _next_show(info):
    if not info or not info["upcoming_ids"]:
        return None
    return (
        Event.query.options(joinedload(Event.venue))
        .filter(Event.id.in_(info["upcoming_ids"]))
        .order_by(Event.date.asc())
        .first()
    )


def _render_editor(act, profile, form, blocks, theme):
    info = band_pages().get(act.slug)
    zone = band_service.zone_context(
        act.name,
        info["place"] if info else act.place,
        profile,
        theme=theme,
        blocks=blocks,
    )
    return render_template(
        "band_edit.html",
        act=act,
        form=form,
        zone=zone,
        has_page=info is not None,
        next_show=_next_show(info),
        editor_blocks=[
            {"kind": b.kind, "label": b.label or "", "url": b.url or ""} for b in blocks
        ],
        min_contrast=band_service.MIN_CONTRAST,
        max_blocks=band_service.MAX_BLOCKS,
        platforms=band_service.PLATFORMS,
    )


@bp.route("/<slug>/", methods=["GET", "POST"])
@login_required
def edit(slug):
    act = _editable_act_or_403(slug)
    profile = band_service.profile_for(act)
    theme = band_service.clean_theme(profile.theme if profile else None)

    if request.method == "GET":
        form = BandProfileForm(
            obj=profile,
            data=None
            if profile
            else {"show_flyer_wall": True, "show_calendar_feed": True},
        )
        for key, value in theme.items():
            getattr(form, key).data = value
        blocks = list(profile.blocks) if profile else []
        return _render_editor(act, profile, form, blocks, theme)

    form = BandProfileForm()
    posted_theme = _form_theme(form)
    parsed, problems = band_service.parse_blocks(request.form)
    if not form.validate_on_submit():
        problems = [
            f"{getattr(form, name).label.text}: {error}"
            for name, errors in form.errors.items()
            for error in errors
        ] + problems
    problems = band_service.theme_problems(posted_theme) + problems
    if problems:
        for problem in problems:
            flash(str(problem), "error")
        posted_blocks = [
            SimpleNamespace(kind=k, label=lbl, url=u)
            for k, lbl, u in zip(
                request.form.getlist("block_kind"),
                request.form.getlist("block_label"),
                request.form.getlist("block_url"),
                strict=False,
            )
        ]
        return _render_editor(
            act,
            profile,
            form,
            posted_blocks,
            band_service.clean_theme(posted_theme),
        ), 422

    folder = current_app.config.get("UPLOAD_FOLDER", UPLOAD_FOLDER)
    with unit_of_work():
        profile = band_service.profile_for(act, create=True)
        profile.bio = (form.bio.data or "").strip() or None
        for field, remove in (
            ("logo", form.remove_logo.data),
            ("header_image", form.remove_header_image.data),
        ):
            saved = save_flyer_file(getattr(form, field).data, folder)
            if saved:
                setattr(profile, field, saved)
            elif remove:
                # Clears the reference only; the file stays on disk, as for
                # label logos and flyers.
                setattr(profile, field, None)
        profile.theme = json.dumps(band_service.clean_theme(posted_theme))
        profile.show_flyer_wall = bool(form.show_flyer_wall.data)
        profile.show_calendar_feed = bool(form.show_calendar_feed.data)
        band_service.replace_blocks(profile, parsed)
        record(
            "band.edit",
            "act",
            act.id,
            actor=current_user(),
            detail=f"slug={act.slug} blocks={len(parsed)}",
        )
        after_commit(bust_cache)
    flash(_("Saved. The band page is updated."))
    return redirect(url_for("band.edit", slug=act.slug))
