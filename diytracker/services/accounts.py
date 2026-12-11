"""Non-admin accounts, managed by admins on /admin/accounts.

Admins can create band-only, regular and promoter accounts, switch an
account between those three types and resend its invite. Anything about
admin rights, passwords or deleting accounts stays in the diytracker-admin
tool, behind SSH: no function here reads or writes ``is_admin``, and the
ones that change an account refuse admin accounts outright.

The invite link is only ever emailed to the account's own address, never
returned to the page, so an admin can't use it to take over an account.
"""

from flask import url_for
from flask_babel import lazy_gettext as _
from sqlalchemy import func

from diytracker.models import Submitter, db
from diytracker.services.audit import record
from diytracker.services.mail import send_mail
from diytracker.services.search import like_patterns, normalise_query

# type -> (can_submit, is_promoter). A band-only account can log in and edit
# the band pages granted to it on /admin/bands, but can't put events on the
# calendar or add genres and tags. Promoters can always submit and own labels.
ACCOUNT_TYPES = {
    "band": (False, False),
    "regular": (True, False),
    "promoter": (True, True),
}

# Invite emails are sent, not rendered in a request, so they are not
# localized through flask-babel (there is no 'gsw' catalog either). The
# admin picks the language per send.
INVITE_LANGS = ("gsw", "en", "fr")
DEFAULT_INVITE_LANG = "gsw"
INVITE_LANG_LABELS = {"gsw": "Schwiizerdütsch", "en": "English", "fr": "Français"}

INVITE_MESSAGES = {
    "gsw": {
        "subject": "Willkomme bim diytracker!",
        "body": (
            "Sali!\n\n"
            "Du chasch jetzt im diytracker dis konto aalege."
            "Unter em folgende link chasch dis passwort setze (de Link isch 7 Täg gültig):\n"
            "{link}\n\n"
            "Wenn öppis nöd klappt oder du Frage hesch, "
            "antworte eifach uf das mail.\n\n"
            "Grüessli vom diytracker applikations-server"
        ),
    },
    "en": {
        "subject": "Set your diytracker.ch password",
        "body": (
            "You've been invited to diytracker.ch\n\n"
            "Set your password using this link (valid for 7 days):\n"
            "{link}\n\n"
            "If you have any questions, contact us at info@diytracker.ch or reply to this email\n\n"
            "See you at a show!"
        ),
    },
    "fr": {
        "subject": "Définis ton mot de passe diytracker.ch",
        "body": (
            "Salut !\n\n"
            "Tu as été invité·e sur diytracker.ch – le calendrier des "
            "concerts et événements DIY en Suisse.\n\n"
            "Définis ton mot de passe via ce lien (valable 7 jours) :\n"
            "{link}\n\n"
            "Pour toute question, écris-nous : info@diytracker.ch\n\n"
            "À bientôt aux concerts !"
        ),
    },
}


class AccountError(ValueError):
    """A rejected account change; the message is shown to the admin."""


def account_type(user):
    """'admin', 'promoter', 'regular' or 'band'."""
    if user.is_admin:
        return "admin"
    if user.is_promoter:
        return "promoter"
    return "regular" if user.can_submit else "band"


def list_accounts(search=None):
    """All accounts by email; *search* ANDs its terms across the address."""
    query = Submitter.query
    for pattern in like_patterns(normalise_query(search)):
        query = query.filter(Submitter.email.ilike(pattern, escape="\\"))
    return query.order_by(Submitter.email).all()


def _apply_type(user, kind):
    if kind not in ACCOUNT_TYPES:
        raise AccountError(_("Unknown account type."))
    user.can_submit, user.is_promoter = ACCOUNT_TYPES[kind]


def _check_lang(lang):
    if lang not in INVITE_MESSAGES:
        raise AccountError(_("Unknown invite language."))


def create_account(email, kind, lang, actor):
    """Stage a new account of *kind* with a fresh invite token. Returns the
    user; send_invite() after the commit.
    """
    email = (email or "").strip()
    _check_lang(lang)
    if Submitter.query.filter(func.lower(Submitter.email) == email.lower()).first():
        raise AccountError(_("There is already an account for %(email)s.", email=email))
    user = Submitter(email=email)
    _apply_type(user, kind)
    user.generate_invite_token()
    db.session.add(user)
    db.session.flush()
    record(
        "account.create",
        "submitter",
        user.id,
        actor=actor,
        detail=f"email={email} type={kind}",
    )
    return user


def _refuse_admin(user):
    if user.is_admin:
        raise AccountError(
            _("Admin accounts are managed in diytracker-admin, not here.")
        )


def set_account_type(user, kind, actor):
    """Switch a non-admin account between band, regular and promoter.
    Returns False when it already had that type.
    """
    _refuse_admin(user)
    old = account_type(user)
    if old == kind:
        return False
    _apply_type(user, kind)
    record(
        "account.type",
        "submitter",
        user.id,
        actor=actor,
        detail=f"email={user.email} {old} -> {kind}",
    )
    return True


def reissue_invite(user, lang, actor):
    """Stage a fresh invite token (the old link stops working) for an account
    that hasn't set a password yet. Refused once the invite was accepted: a
    new link would let whoever receives it replace the owner's password.
    """
    _refuse_admin(user)
    _check_lang(lang)
    if user.password_hash:
        raise AccountError(
            _(
                "%(email)s has already set a password. Password resets are done "
                "in diytracker-admin.",
                email=user.email,
            )
        )
    user.generate_invite_token()
    record(
        "account.invite",
        "submitter",
        user.id,
        actor=actor,
        detail=f"email={user.email} lang={lang}",
    )


def send_invite(user, lang):
    """Email the invite link to the account's own address. Raises on mail
    failure (the account and token stay; the admin can resend).
    """
    _check_lang(lang)
    text = INVITE_MESSAGES[lang]
    link = url_for("auth.set_password", token=user.invite_token, _external=True)
    send_mail(user.email, text["subject"], text["body"].format(link=link))
