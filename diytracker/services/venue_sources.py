"""The registry of venue sources the scraper walks.

Adding a venue means adding one ``VenueSource`` here and one fetcher in
``venue_parsers.py``; ``scraper.py`` iterates this list and needs no change.
That replaces the two hardcoded list comprehensions that used to enumerate
metalgigs and petzi inline, which did not survive going from two sources to
dozens.

Each entry also records *why* it is shaped the way it is — which feed was used
or rejected, what robots.txt says, and where the contact address came from —
because that context is what you need when a parser breaks in six months, and
it is otherwise only in a commit message.

``VenueIdentity`` values are copied from the venue rows already in the
database, deliberately including their existing oddities (trailing spaces on
``"Alte Post "`` and ``"Kaschemme "``, the space in ``"Biel / Bienne"``). Ingest
matches venues by name and PLZ, so "improving" these strings here would create
a second venue next to the real one.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from diytracker.services import venue_parsers as vp

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass(frozen=True)
class VenueIdentity:
    """The venue as it already exists in the database."""

    name: str
    address: str
    city: str
    plz: str
    canton: str

    def as_fields(self) -> dict[str, str]:
        return {
            "venue_name": self.name,
            "street_address": self.address,
            "city": self.city,
            "postal_code": self.plz,
            "region": self.canton,
        }


@dataclass(frozen=True)
class VenueSource:
    """One venue's programme and how to read it.

    Exactly one of ``fetcher`` or ``discover``/``parser`` is set:

    * ``fetcher()`` returns every row from a single request. This is the
      common case — a feed or a listing page that carries the whole programme.
    * ``discover()`` returns event URLs and ``parser(url)`` turns one into a
      row. Only for venues whose listing withholds the date, where a second
      request per event is unavoidable.
    """

    key: str
    venue: VenueIdentity
    lang: str
    contact_email: str | None = None
    fetcher: Callable[[], list[dict]] | None = None
    discover: Callable[[], list[str]] | None = None
    parser: Callable[[str], dict | None] | None = None
    notes: str = ""

    @property
    def is_listing(self) -> bool:
        return self.fetcher is not None


# --- Venue identities, verbatim from the `venue` table ----------------------

_ALTEPOST = VenueIdentity(
    "Alte Post ", "Schaffhauserstrasse 510", "Zürich", "8000", "ZH"
)
_POSTSQUAT = VenueIdentity("Post Squat", "Wipkingerplatz 7", "Zürich", "8000", "ZH")
_HORSTKLUB = VenueIdentity("Horstklub", "Kirchstrasse 1", "Kreuzlingen", "8280", "TG")
_TREPPENHAUS = VenueIdentity(
    "Café Bar Treppenhaus", "Kirchstrasse 3", "Rorschach", "9400", "SG"
)
_ELDORADO = VenueIdentity(
    "Eldorado Biel", "Mattenstrasse 28", "Biel / Bienne", "2503", "BE"
)
_TAPTAB = VenueIdentity("TapTab", "Baumgartenstrasse 19", "Schaffhausen", "8200", "SH")
_PROVITREFF = VenueIdentity("Provitreff", "Sihlquai 240", "Zürich", "8005", "ZH")
_BADBONN = VenueIdentity("Bad Bonn", "Bonn 2", "Düdingen", "3186", "FR")
_WERKK = VenueIdentity("Werkk Kulturlokal", "Schmiedestrasse 1", "Baden", "5400", "AG")
_QUAIDUBAS = VenueIdentity(
    "QuaiDuBas30", "Unterer Quai 30", "Biel/Bienne", "2503", "BE"
)
_CAFETE = VenueIdentity("Die Cafete", "Neubrückstrasse 8", "Bern", "3012", "BE")
_KUZEB = VenueIdentity(
    "KUZEB - Kulturzentrum Bremgarten", "Zürcherstrasse 2", "Bremgarten", "5620", "AG"
)
_NOUVEAUMONDE = VenueIdentity(
    "Nouveau Monde", "Esplanade de l'Ancienne-Gare 3", "Fribourg", "1700", "FR"
)
_KASCHEMME = VenueIdentity("Kaschemme ", "Lehenmattstrasse 357", "Basel", "4052", "BS")
_GAREDELION = VenueIdentity("Gare De Lion", "Silostrasse 10 ", "Wil", "9500", "SG")
_RUEMPELTUM = VenueIdentity("Rümpeltum", "Bachstrasse 36", "St. Gallen", "9008", "SG")
_SAFARIBAR = VenueIdentity("Safari Bar", "Zähringerstrasse 29", "Zürich", "8001", "ZH")

# Added December 2026.
_SEDEL = VenueIdentity("Sedel", "Sedelhof 2", "Emmenbrücke", "6020", "LU")
_EBRIETAS = VenueIdentity("Ebrietas", "Zähringerstrasse 39", "Zürich", "8001", "ZH")
_SUDPOL = VenueIdentity("Südpol", "Arsenalstrasse 28", "Kriens", "6010", "LU")
_SUDHAUS = VenueIdentity("Sudhaus Basel", "Burgweg 7", "Basel", "4068", "BS")
_BOEROEM = VenueIdentity(
    "Börömpömpöm", "Köllikerstrasse 32", "Oberentfelden", "5036", "AG"
)
_ISC = VenueIdentity("ISC", "Neubrückstrasse 10", "Bern", "3012", "BE")
_ZAK = VenueIdentity("ZAK", "Werkstrasse 9", "Jona", "8645", "SG")
_SAS = VenueIdentity("SAS", "Rue du 23-Juin 23", "Delémont", "2800", "JU")
_FRISON = VenueIdentity(
    "Fri-Son", "Route de la Fonderie 13", "Fribourg/Freiburg", "1700", "FR"
)
_SAEGEGASSE = VenueIdentity(
    "Kulturhalle Sägegasse", "Sägegasse 17", "Burgdorf", "3400", "BE"
)
_HIRSCHENECK = VenueIdentity("Hirscheneck", "Lindenberg 23", "Basel", "4058", "BS")
_MANOIRPUB = VenueIdentity("Manoir Pub", "Grand Rue 84", "St-Maurice", "1890", "VS")
_FLOESSERPLATZ = VenueIdentity(
    "Flösserplatz", "Flösserstrasse 7", "Aarau", "5000", "AG"
)
_CAMALEON = VenueIdentity("Camäleon", "Fabrikweg 3", "Vaduz", "9490", "LI")
_DYNAMOSAAL = VenueIdentity(
    "Dynamo Saal", "Wasserwerkstrasse 21", "Zürich", "8006", "ZH"
)
_WERK21 = VenueIdentity("Dynamo Werk21", "Wasserwerkstrasse 21", "Zürich", "8006", "ZH")
_AKUT = VenueIdentity("AKuT Thun", "Seestrasse 20", "Thun", "3600", "BE")
_MUNDWERK = VenueIdentity("Mundwerk", "Dörflistrasse 76", "Zürich", "8050", "ZH")
_SATELLITE = VenueIdentity(
    "Satellite",
    "Avenue Piccard, Bâtiment Centre Midi (CM), EPFL",
    "Lausanne",
    "1015",
    "VD",
)
_ESTRICH = VenueIdentity(
    "Estri.ch", "Haltenstrasse", "Heinrichswil-Winistorf", "4558", "SO"
)
_KULTTURM = VenueIdentity("Kult-Turm", "Franzosenstrasse 72", "Seewen", "6423", "SZ")
_BOSCHBAR = VenueIdentity("Boschbar", "Sihlquai 240", "Zürich", "8005", "ZH")
_HELSINKI = VenueIdentity("Helsinki", "Geroldstrasse 35", "Zürich", "8005", "ZH")
_DISTRICT28 = VenueIdentity("District 28", "Fabrikstrasse 28", "Siebnen", "8854", "SZ")
_APA = VenueIdentity(
    "APA KultA - Aktion Platz Für Alle", "Römerstrasse 7", "Olten", "4600", "SO"
)
_HEAVYSOUND = VenueIdentity(
    "Heavy Sound Bar", "Hauptgasse 25, 4600 Olten, CH", "Olten", "4600", "SO"
)
_VALHALLA = VenueIdentity("Valhalla Basel", "Steinengraben 42", "Basel", "4051", "BS")


VENUE_SOURCES: tuple[VenueSource, ...] = (
    # --- feed-backed ------------------------------------------------------
    VenueSource(
        key="horstklub",
        venue=_HORSTKLUB,
        lang="de",
        contact_email=None,
        fetcher=vp.fetch_horstklub,
        notes=(
            "events.csv is what the site's own JS loads to render the "
            "programme, so one request replaces the whole page. No general "
            "contact address is published — only a merch-orders one — so the "
            "permission mail has no obvious recipient."
        ),
    ),
    VenueSource(
        key="treppenhaus",
        venue=_TREPPENHAUS,
        lang="de",
        contact_email="info@treppenhaus.ch",
        fetcher=vp.fetch_treppenhaus,
        notes="Custom WP REST 'events' post type with date/time/price already split out.",
    ),
    VenueSource(
        key="eldorado",
        venue=_ELDORADO,
        lang="de",
        contact_email="eldorado-bielbienne@gmx.ch",
        fetcher=vp.fetch_eldorado,
        notes=(
            "The Events Calendar REST API. Biel is bilingual but the site is "
            "German-only, so the mail goes in German."
        ),
    ),
    VenueSource(
        key="taptab",
        venue=_TAPTAB,
        lang="de",
        contact_email="sekretariat@taptab.ch",
        fetcher=vp.fetch_taptab,
        notes="Joomla RSS at ?format=feed&type=rss; the plain /feed path 404s.",
    ),
    VenueSource(
        key="provitreff",
        venue=_PROVITREFF,
        lang="de",
        contact_email="info@provitreff.ch",
        fetcher=vp.fetch_provitreff,
        notes=(
            "Often empty: since autumn 2026 the page mostly links to "
            "Boschbar, Heldenbar and Instagram. "
            "Next.js __NEXT_DATA__ payload. Dates are hand-typed without a "
            "year, so expect this one to need the most attention."
        ),
    ),
    # --- listing pages ----------------------------------------------------
    VenueSource(
        key="altepost",
        venue=_ALTEPOST,
        lang="de",
        contact_email="altepostseebach@proton.me",
        fetcher=vp.fetch_altepost,
        notes=(
            "Events Manager listing. Its ?ical=1 export returns the oldest 50 "
            "events and ignores scope/limit, so the feed is a stale archive "
            "and the HTML is the only current source. The address is decoded "
            "from the site's obfuscated contact link — treat as unverified."
        ),
    ),
    VenueSource(
        key="postsquat",
        venue=_POSTSQUAT,
        lang="de",
        contact_email="postevents@systemli.org",
        fetcher=vp.fetch_postsquat,
        notes="Same plugin and same stale-iCal problem as Alte Post, different theme.",
    ),
    VenueSource(
        key="badbonn",
        venue=_BADBONN,
        lang="de",
        contact_email="info@badbonn.ch",
        fetcher=vp.fetch_badbonn,
        notes=(
            "Listing anchors carry data-title/date/time/price, so no event "
            "page is ever fetched. Site is bilingual DE/FR."
        ),
    ),
    VenueSource(
        key="werkk",
        venue=_WERKK,
        lang="de",
        contact_email="love@werkk-baden.ch",
        fetcher=vp.fetch_werkk,
        notes="REDAXO agenda; each event renders twice (mobile+desktop), deduped on href.",
    ),
    VenueSource(
        key="quaidubas",
        venue=_QUAIDUBAS,
        lang="fr",
        contact_email="contact@quaidubas30.ch",
        fetcher=vp.fetch_quaidubas,
        notes=(
            "Hugo site, DE/FR/EN mirrored; the German locale is read since "
            "the events are identical. The collective writes primarily in "
            "French, so the mail goes in French."
        ),
    ),
    VenueSource(
        key="cafete",
        venue=_CAFETE,
        lang="de",
        contact_email="cafete@cafete.ch",
        fetcher=vp.fetch_cafete,
        notes="Hand-written static HTML, one div.event per show.",
    ),
    VenueSource(
        key="kuzeb",
        venue=_KUZEB,
        lang="de",
        contact_email="office@kuzeb.ch",
        fetcher=vp.fetch_kuzeb,
        notes=(
            "Bootstrap cards; the paired modal holds the date range and "
            "description. House meetings and the weekly bar are skipped. "
            "Returns nothing at the moment: the server leaves out its "
            "intermediate certificate, so every request fails."
        ),
    ),
    VenueSource(
        key="nouveaumonde",
        venue=_NOUVEAUMONDE,
        lang="fr",
        contact_email="info@nouveaumonde.ch",
        fetcher=vp.fetch_nouveaumonde,
        notes=(
            "ProcessWire agenda; data-toFilter separates concerts and parties "
            "from theatre and workshops, which are dropped."
        ),
    ),
    VenueSource(
        key="kaschemme",
        venue=_KASCHEMME,
        lang="de",
        contact_email="kontakt@kaschemme.ch",
        fetcher=vp.fetch_kaschemme,
        notes=(
            "Squarespace. Its ?format=json and ?format=ical endpoints work and "
            "would be easier, but robots.txt disallows exactly those query "
            "forms while leaving the page open, so the page is what we read."
        ),
    ),
    # --- discovery + per-event parse --------------------------------------
    VenueSource(
        key="garedelion",
        venue=_GAREDELION,
        lang="de",
        contact_email="promo@garedelion.ch",
        discover=vp.get_garedelion_event_urls,
        parser=vp.parse_garedelion_event,
        notes=(
            "WP REST lists slugs but carries no date (ACF comes back empty), "
            "so the date/doors/price grid on each event page has to be read."
        ),
    ),
    VenueSource(
        key="safaribar",
        venue=_SAFARIBAR,
        lang="de",
        contact_email="info@safaribar.ch",
        fetcher=vp.fetch_safaribar,
        notes=(
            "One page with the whole programme, found through the homepage's "
            "modal link because its slug is arbitrary. Two requests."
        ),
    ),
    VenueSource(
        key="ruempeltum",
        venue=_RUEMPELTUM,
        lang="de",
        contact_email="ruempeltum@mail.ch",
        fetcher=vp.fetch_ruempeltum,
        notes=(
            "Portfolio grid, newest first and without years; reading stops at "
            "the first show that is over. robots.txt asks for crawl-delay 10 "
            "and this makes one request."
        ),
    ),
    # --- added December 2026: busy venues with nothing announced ------------
    VenueSource(
        key="sedel",
        venue=_SEDEL,
        lang="de",
        contact_email=None,
        fetcher=vp.fetch_sedel,
        notes="Drupal grid; <time datetime> is UTC. petzi and metalgigs list part of the programme too.",
    ),
    VenueSource(
        key="ebrietas",
        venue=_EBRIETAS,
        lang="de",
        contact_email=None,
        fetcher=vp.fetch_ebrietas,
        notes="One free-text block. Fragile: relies on the weekday headings and the ♪ before each band.",
    ),
    VenueSource(
        key="sudpol",
        venue=_SUDPOL,
        lang="de",
        contact_email="info@sudpol.ch",
        fetcher=vp.fetch_sudpol,
        notes="Contao list with a category per entry; only 'Konzert' is read (no clubs, dance or theatre).",
    ),
    VenueSource(
        key="sudhaus",
        venue=_SUDHAUS,
        lang="de",
        contact_email=None,
        fetcher=vp.fetch_sudhaus,
        notes="Tiles without a category, so _not_a_show() sorts out the parties. Only a rentals address is published.",
    ),
    VenueSource(
        key="boeroem",
        venue=_BOEROEM,
        lang="de",
        contact_email=None,
        fetcher=vp.fetch_boeroem,
        notes="Elementor list on the homepage. The Events Calendar's REST API answers 404.",
    ),
    VenueSource(
        key="isc",
        venue=_ISC,
        lang="de",
        contact_email=None,
        fetcher=vp.fetch_isc,
        notes="Concerts and benefit nights only; most of the programme is parties.",
    ),
    VenueSource(
        key="zak",
        venue=_ZAK,
        lang="de",
        contact_email=None,
        fetcher=vp.fetch_zak,
        notes="WP REST 'zak_event' with date, doors, start, price and ticket link in meta. Categories 'Live' and 'Lokal' only.",
    ),
    VenueSource(
        key="sas",
        venue=_SAS,
        lang="fr",
        contact_email=None,
        fetcher=vp.fetch_sas,
        notes="Static programme page: the 'CONCERT' cards plus the next event, which has no category.",
    ),
    VenueSource(
        key="frison",
        venue=_FRISON,
        lang="fr",
        contact_email=None,
        fetcher=vp.fetch_frison,
        notes="Drupal programme with the site's own 'Concerts' filter; genres and countries included.",
    ),
    VenueSource(
        key="saegegasse",
        venue=_SAEGEGASSE,
        lang="de",
        contact_email=None,
        fetcher=vp.fetch_saegegasse,
        notes="Joomla RSEvents! list with schema.org dates. Mixed programme without categories, filtered by _not_a_show().",
    ),
    VenueSource(
        key="hirscheneck",
        venue=_HIRSCHENECK,
        lang="de",
        contact_email=None,
        fetcher=vp.fetch_hirscheneck,
        notes="Webflow page; only entries labelled 'Konzert'.",
    ),
    VenueSource(
        key="manoirpub",
        venue=_MANOIRPUB,
        lang="fr",
        contact_email=None,
        fetcher=vp.fetch_manoirpub,
        notes="iCal feed the site offers for subscribing; only 'Concert :' entries.",
    ),
    VenueSource(
        key="floesserplatz",
        venue=_FLOESSERPLATZ,
        lang="de",
        contact_email="info.floesserplatz@aarau.ch",
        fetcher=vp.fetch_floesserplatz,
        notes="Grav list; only categories containing 'Konzert'.",
    ),
    VenueSource(
        key="camaleon",
        venue=_CAMALEON,
        lang="de",
        contact_email="team@camaleon.li",
        fetcher=vp.fetch_camaleon,
        notes="Youth centre that announces a few weeks ahead at most, so often empty.",
    ),
    VenueSource(
        key="dynamosaal",
        venue=_DYNAMOSAAL,
        lang="de",
        contact_email=None,
        fetcher=vp.fetch_dynamo_saal,
        notes="Next.js payload of the events page, filtered by room and 'Konzert'. Same page as werk21.",
    ),
    VenueSource(
        key="werk21",
        venue=_WERK21,
        lang="de",
        contact_email=None,
        fetcher=vp.fetch_dynamo_werk21,
        notes="The smaller room; see dynamosaal.",
    ),
    VenueSource(
        key="akut",
        venue=_AKUT,
        lang="de",
        contact_email=None,
        fetcher=vp.fetch_akut,
        notes="EventON list on the homepage. The weekly bar and the open jam are skipped, so often empty.",
    ),
    VenueSource(
        key="mundwerk",
        venue=_MUNDWERK,
        lang="de",
        contact_email=None,
        fetcher=vp.fetch_mundwerk,
        notes="mw-club.ch is the current site. Its event RSS feed has no event date, hence the page.",
    ),
    VenueSource(
        key="satellite",
        venue=_SATELLITE,
        lang="fr",
        contact_email=None,
        fetcher=vp.fetch_satellite,
        notes="Student bar; concerts are often listed before the bands are known.",
    ),
    VenueSource(
        key="estrich",
        venue=_ESTRICH,
        lang="de",
        contact_email=None,
        fetcher=vp.fetch_estrich,
        notes="Homepage list. The venue exists twice in the database (#154 and #346); this is the older row.",
    ),
    VenueSource(
        key="kultturm",
        venue=_KULTTURM,
        lang="de",
        contact_email="info@kult-turm.ch",
        fetcher=vp.fetch_kultturm,
        notes="Only entries labelled 'Konzert'. The venue exists twice in the database (#307 and #364).",
    ),
    VenueSource(
        key="boschbar",
        venue=_BOSCHBAR,
        lang="de",
        contact_email=None,
        fetcher=vp.fetch_boschbar,
        notes="Mondays at Provitreff. Free-text articles, so expect odd titles.",
    ),
    VenueSource(
        key="helsinki",
        venue=_HELSINKI,
        lang="de",
        contact_email="ahoi@helsinkiklub.ch",
        fetcher=vp.fetch_helsinki,
        notes="Homepage list; club nights are recognised by 'DJ' in the times.",
    ),
    VenueSource(
        key="district28",
        venue=_DISTRICT28,
        lang="de",
        contact_email=None,
        fetcher=vp.fetch_district28,
        notes="Free text on the homepage.",
    ),
    VenueSource(
        key="apa",
        venue=_APA,
        lang="de",
        contact_email=None,
        fetcher=vp.fetch_apa,
        notes="Jimdo text block.",
    ),
    VenueSource(
        key="heavysound",
        venue=_HEAVYSOUND,
        lang="de",
        contact_email="booking@heavysound.ch",
        fetcher=vp.fetch_heavysound,
        notes="The bar's page shows the next concert only. Metal Nights at the Schützi are another venue and not read.",
    ),
    VenueSource(
        key="valhalla",
        venue=_VALHALLA,
        lang="de",
        contact_email=None,
        discover=vp.get_valhalla_event_urls,
        parser=vp.parse_valhalla_event,
        notes=(
            "The venue's page is posters linking to Eventfrog, whose event pages "
            "carry JSON-LD and are allowed by its robots.txt. Only links in "
            "Eventfrog's concert category are followed."
        ),
    ),
)


# Venues that were considered and deliberately have no scraper. Kept in code
# rather than only in a commit message so the next person does not spend an
# afternoon rediscovering why.
UNSCRAPED: dict[str, str] = {
    "Photobastei": (
        "robots.txt is 'User-agent: * / Disallow: /' for the whole site. "
        "fetch_url() refuses it, so any parser would be dead code. Written "
        "permission is the only thing that changes this."
    ),
    "Picadilly Brugg": "Programme is posted as flyer images only; the WP RSS feed is empty.",
    "Moshpit Club": "The /programm widgets are empty; shows are announced on Facebook.",
    "Grüntal": "No website — Facebook only.",
    "Bahnhöfli Biel": "No website — Instagram/Facebook only.",
    "Toms Beer Box": "No website (toms.ch, cited in listings, is the TOMS shoe shop).",
    "Château d'Erguël": (
        "No venue site; a municipal tourism page. Shows there are the "
        "Toxoplasmose festival, which is its own organiser."
    ),
    "Metbar": (
        "The site is an app that loads its programme from a private backend. "
        "metalgigs lists the shows."
    ),
    "Sunset Bar": (
        "The Wix page carries no dates in its HTML. metalgigs and the Instagram "
        "import cover part of the programme."
    ),
    "Komplex 457": "Answers automated requests with 403.",
    "BOX Davos": "The concert page masks the band names with asterisks.",
    "Gaswerk": "The site links its shows to petzi, which is already read.",
    "KAFF": "The events page could not be fetched by the scraper (December 2026).",
    "Röonda": "Could not be identified at all — the venue name needs checking first.",
}


def get_sources() -> tuple[VenueSource, ...]:
    return VENUE_SOURCES


def sources_by_key() -> dict[str, VenueSource]:
    return {source.key: source for source in VENUE_SOURCES}
