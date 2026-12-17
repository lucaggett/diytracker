"""The calendars on /calendars/: projects like this one in other places.

The list is picked by hand. What belongs on it: calendars (or directories of
them) for DIY, punk and self-organised culture that are run by people from the
scene and not for profit, and whose own pages say what they stand for. A
ticket shop, a site with ads, or one that says nothing about itself doesn't.

Names are proper nouns and stay untranslated. Country names come from Babel,
in the page's language.
"""

from typing import NamedTuple

from babel import Locale

from diytracker.services.i18n import current_locale
from diytracker.services.seo import slugify
from diytracker.utils import N_


class Calendar(NamedTuple):
    name: str
    url: str
    # ISO country code, or None for the ones that cover the whole world.
    country: str | None
    # City or region, shown next to the name; "" when it is the whole country.
    place: str
    # One translatable sentence.
    about: str


CALENDARS = (
    Calendar(
        "Sottosuolo",
        "https://sottosuolo.ch",
        "CH",
        "Ticino",
        N_(
            "Shared agenda for the self-organised underground south of the Alps: concerts, workshops, assemblies and demos."
        ),
    ),
    Calendar(
        "Geisterstadt",
        "https://geisterstadt.eu",
        "DE",
        "",
        N_(
            "Open collection of Oi!, punk and hardcore shows, made so you don't need Facebook or Instagram to find them."
        ),
    ),
    Calendar(
        "Ask A Punk Berlin",
        "https://berlin.askapunk.de",
        "DE",
        "Berlin",
        N_("Collective calendar for DIY shows and more. Anyone can add one."),
    ),
    Calendar(
        "Ask A Punk Rheinland",
        "https://rhine.askapunk.de",
        "DE",
        "Köln, Bonn, Düsseldorf",
        N_("DIY and underground metal and punk shows, added by the scene."),
    ),
    Calendar(
        "Keep Karlsruhe Boring",
        "https://keepkarlsruheboring.org",
        "DE",
        "Karlsruhe",
        N_(
            "Autonomous agenda for culture and politics organised by alternative collectives."
        ),
    ),
    Calendar(
        "Ville Morte",
        "https://villemorte.fr",
        "FR",
        "Lyon",
        N_("Concert calendar, webzine and forum, with a printable monthly edition."),
    ),
    Calendar(
        "Distorama",
        "https://distorama.neocities.org",
        "FR",
        "Toulouse",
        N_("Monthly concert agenda made by volunteers, online and on paper."),
    ),
    Calendar(
        "Puntello",
        "https://puntello.org",
        "IT",
        "Milano",
        N_("Shared agenda of rebel Milan, run by an open assembly on its own server."),
    ),
    Calendar(
        "Ask A Punk Netherlands",
        "https://calendar.askapunk.nl",
        "NL",
        "",
        N_("DIY punk and hardcore shows. No tracking, no ads."),
    ),
    Calendar(
        "Ainriail",
        "https://ainriail.org",
        "IE",
        "Dublin",
        N_("Noticeboard for punk, DIY, anarchist and queer events."),
    ),
    Calendar(
        "Eroding Empire",
        "https://eroding.org.uk",
        "GB",
        "London",
        N_("DIY punk and anarchist events, started in 2000 in an infoshop."),
    ),
    Calendar(
        "Duk Op",
        "https://dukop.dk/en/",
        "DK",
        "",
        N_(
            "Calendar for activist and self-organised events. No profit-driven ones, and no big tech."
        ),
    ),
    Calendar(
        "SthlmPunk.party",
        "https://sthlmpunk.party",
        "SE",
        "Stockholm",
        N_("Punk, hardcore and garage shows, as an alternative to Facebook events."),
    ),
    Calendar(
        "Ask A Punk Warszawa",
        "https://warszawa.askapunk.net",
        "PL",
        "Warszawa",
        N_("Collective calendar for DIY and punk events. Anyone can add one."),
    ),
    Calendar(
        "The Counterforce",
        "https://the-counterforce.org/directory/calendars/",
        None,
        "",
        N_(
            "Directory of punk, hardcore and DIY calendars around the world, and a guide to starting your own."
        ),
    ),
    Calendar(
        "DoDIY",
        "https://dodiy.org",
        None,
        "",
        N_(
            "Catalogue of DIY spaces and organisers by country, with reading for anyone starting out."
        ),
    ),
    Calendar(
        "Ask A Punk Worldwide",
        "https://all.askapunk.net",
        None,
        "",
        N_("The shows of many Ask A Punk calendars on one page."),
    ),
)


def calendars_by_country():
    """[(country name, [Calendar])] in the page's language: Switzerland first,
    then alphabetical. The worldwide ones come last, under None.
    """
    territories = Locale.parse(current_locale()).territories
    groups = {}
    for calendar in CALENDARS:
        groups.setdefault(calendar.country, []).append(calendar)
    codes = sorted(
        (code for code in groups if code),
        # The slug, so that "Dänemark" sorts as "daenemark".
        key=lambda code: (code != "CH", slugify(territories[code])),
    )
    ranked = [(territories[code], groups[code]) for code in codes]
    if None in groups:
        ranked.append((None, groups[None]))
    return ranked
