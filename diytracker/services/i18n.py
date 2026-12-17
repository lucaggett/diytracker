from flask import abort, current_app, g, request, session
from flask_babel import gettext

SUPPORTED_LOCALES = ("de", "fr", "it", "en")
DEFAULT_LOCALE = "de"


def canton_in(name):
    """The localized "in <canton>" phrase for a canonical CANTONS name.

    The preposition varies per canton and per language ("im Aargau" but "in
    der Waadt"; "à Genève" but "dans le canton de Vaud"), so the landing-page
    strings interpolate this whole phrase as %(in_canton)s rather than putting
    a fixed preposition in front of a translated name.
    """
    from diytracker.utils import CANTON_CODE_BY_NAME, CANTON_LOCATIVE

    code = CANTON_CODE_BY_NAME.get(name)
    phrase = CANTON_LOCATIVE.get(code, {}).get(current_locale())
    # Unknown canton, or a locale the table doesn't cover: "in <translated>"
    # is wrong for a handful of cantons but never unintelligible.
    return phrase or f"in {gettext(name)}"


def city_label(name):
    """A city's name in the current language ("Basel" → "Bâle")."""
    from diytracker.utils import CITY_LOCAL_NAMES

    return CITY_LOCAL_NAMES.get(name, {}).get(current_locale(), name)


def city_in(name):
    """The localized "in <city>" phrase. Unlike the cantons' (canton_in), the
    preposition is the same for every city, except that French contracts it
    with a masculine article ("au Locle").
    """
    locale = current_locale()
    label = city_label(name)
    if locale == "fr":
        if label.startswith("Le "):
            return f"au {label.removeprefix('Le ')}"
        return f"à {label}"
    return f"a {label}" if locale == "it" else f"in {label}"


def current_locale():
    """The active locale; the default outside a request (CLI, tests)."""
    try:
        locale = g.get("locale")
    except RuntimeError:  # no application context
        return DEFAULT_LOCALE
    return locale if locale in SUPPORTED_LOCALES else DEFAULT_LOCALE


def is_localized_request():
    """True on a public page that exists once per locale: the URL alone says
    which language it is in (/fr/..., or the bare German URL).
    """
    rule = request.url_rule
    if rule is None:  # 404s and other errors before routing
        return False
    return rule.endpoint == "public.legal" or current_app.url_map.is_endpoint_expecting(
        rule.endpoint, "lang_prefix"
    )


def select_locale():
    """The one place the request's language is decided.

    Public pages with locale variants: the URL, nothing else. The bare URL is
    German whatever the browser or session says, so one URL is one page (for
    caches, crawlers and the canonical/hreflang tags alike). The public
    blueprint's url_value_preprocessor has set g.url_locale by now.

    Everything else (backstage, login, errors): the language of the last
    public page a logged-in user viewed (stored by the public blueprint),
    then the browser's preference.
    """
    if is_localized_request():
        url_locale = g.get("url_locale")
        return url_locale if url_locale in SUPPORTED_LOCALES else DEFAULT_LOCALE
    lang = session.get("lang")
    if lang in SUPPORTED_LOCALES:
        return lang
    best = request.accept_languages.best_match(list(SUPPORTED_LOCALES))
    return best or DEFAULT_LOCALE


def validate_lang(lang):
    if lang not in SUPPORTED_LOCALES:
        abort(404)
