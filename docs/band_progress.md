# Band pages: progress

Working notes on classifying acts (local or not) and pre-filling band pages
from their Linktrees. Last updated 2026-12-15.

## Where things stand

Counts are from the local DB before the import above.

| | Count |
|---|---|
| Acts with a band page (local, meets the show threshold) | 239 |
| Pages pre-filled from a Linktree, in the JSON | 20 (10 before, 10 new) |
| Unknown acts that meet the threshold, at the start of this round | 67 |
| Classified in this round (25 local, 11 foreign) | 36 |
| Unknown acts still waiting for a human decision | 31 |

After the import, the 25 new local acts get pages (about 264 in all).

## Finished Linktree replacements

Each of these entries is in `band_linktrees.json` and passes the editor's
block validation (`parse_blocks`). Each slug has a band page.

Added on 2026-12-09:
xoxo, hoarah, insanity61, ivy, the-midlandfuckers, expellow, simontrytocry,
nofnog, god-in-therapy, path-of-wrath.

Added on 2026-12-10:

| Slug | Source | Notes |
|---|---|---|
| malewicz | linktr.ee/malewiczpunk | No bio: their Linktree text is a generic "all our links" line. |
| excelsis | linktr.ee/excelsisfolkmetal | The Spotify URL could not be read, so it is left out. |
| must-be-wrong | linktr.ee/mustbewrong | |
| coldcell | linktr.ee/coldcell | Bio cut to its first sentence. |
| anger-mgmt | linktr.ee/angermgmt | Their bio says Zürich; our origins CSV says Winterthur (ZH). |
| excoriated | linktr.ee/excoriated | |
| ophelia-s-eye | linktr.ee/opheliaseye | Thin: website, merch and PayPal only. The social icon URLs could not be read, and the dated ticket links were left out. |
| comaniac | linktr.ee/comaniac | Has dated links (pre-save, the 13.3.27 release show). Prune them after March 2027. |
| glaascats | linktr.ee/glaascats | Their Linktree points to Monthey (VS); our CSV says Fribourg (FR). Check the place. |
| the-attycs | linktr.ee/theattycs | Links only, no bio. |

Conventions used: no `mailto:` links (the editor takes http(s) only),
tracking parameters (`si=`, `igshid`, `utm_*`) removed, and stale ticket links
left out.

Added on 2026-12-15 (linked from the bands' own Bandcamp pages):
reforge, catalyst, the-kate-effect, save-your-last-breath, schammasch, taoist,
annie-taylor.

Added on 2026-12-16: vague-visions (linktr.ee/vaguevisionsband).

## Pages filled from Bandcamp (2026-12-15)

114 bands without a usable Linktree are in `band_bandcamps.json`, loaded with
the same `bands seed` command. `<name>.bandcamp.com` was tried for every local
page still empty (226), and a page was used only if it states a Swiss location
(exception: klaw, see below). Every entry has at least a player and the
Bandcamp link.

Left out:

- **sauvageoness**: the page gives no location and its listed shows are in
  Brussels and Lille. Check whether the band is Swiss at all.
- **plutopower-2000, market-saturee, plastic-bags-for-helmets**: the Bandcamp
  page in our CSV is their label's, not the band's.

Bandcamp's robots.txt allows plain clients on band pages. Linktree's does not
(`User-agent: *` is disallowed), so don't script requests to it.

Places to check, where Bandcamp disagrees with our CSV (CSV left unchanged):

| Slug | Our CSV | Bandcamp |
|---|---|---|
| klaw | Zürich (ZH) | Binzen, Germany (next to Lörrach) |
| ruido-ruiz | Zürich (ZH) | Basel |
| let-them-eat-money | Basel (BS) | Bremgarten |

whoresnation: `whoresnation.bandcamp.com` says Besançon, France. Check whether
it should count as local.

## Pictures from mx3 and Bandcamp (2026-12-15)

77 of the bands then still without a picture are in `band_pictures.json`:
66 from mx3.ch, 11 from Bandcamp. Left out because the page found is, or may
be, another band: d-or (mx3 has a Geneva prog band), painkiller (mx3 has an
Obwalden rock band). mx3's robots.txt asks for 2 seconds between requests, and
Bandcamp answers with errors when asked faster than about every 3 seconds.

## Linktrees that need a human

- **tyrmfar** (linktr.ee/tyrmfar): "Blackened Death Metal from Switzerland".
  Only the merch link (tyrmfar.bandcamp.com/merch) could be read; Spotify,
  tour dates and socials could not. Copy them by hand from the page, or skip
  the band.
- **ain-t-ur-enn** (linktr.ee/aintuRenn): has only two live YouTube videos;
  the social icons could not be read. Probably too thin to be worth seeding.
- **back-east** (linktr.ee/backeast): the Linktree exists but is empty.
- **ophelia-s-eye**: seeded thin (see above). Add the socials by hand if
  wanted.

Checked with no usable Linktree: the handle returned 404 or belongs to someone
else (shown as "unrelated").
the-kate-effect, ruemex, akudama (unrelated personal page), sexuelle-abstinenz,
vorax, holiday-wasteland, heathen-heretic, gurd, vale-tudo (unrelated),
pertness, klaw, cancel, wolfbite (unrelated), whoresnation, vomitheist,
oroboros (unrelated), king-sable, homewards, desert-lily (unrelated),
decay-remains, concrete-84, boltbreak, speggfalde, mnemocide,
let-them-eat-money, deconvolution, still-untitled, the-goodbye-johnnys,
brutal-brutal. Not checked: requiem (the name is too common to guess a handle).

These bands may still have a link page under another handle, or on
Bandcamp or their own site. Next candidates: the rest of the top-listed local
pages, such as total-annihilation, drill, sxokondo, s-g-a-t-v and
hunted-like-thieves.

## Origins classified on 2026-12-10

These 36 rows were added to `act_origins.csv`, each with evidence: an mx3.ch,
Bandcamp or Instagram page, or the event text.

- **Local (25):** old-kids-noise, youth, no-less-violent, primate-anthem,
  plastic-bags-for-helmets, sleep-on-wednesday, mistio, huckleberry-kings,
  ziper, declass, twenty-two-toads, longsleeve-and-the-weirdboys,
  zertruemmerte-kniescheiben, suff, mud-slick, reat, klaus-egger-trio,
  rock-out, deleterolf, cardiac, stone-hail, septacore, the-peacocks,
  jochen-k-johnny-w, sonic-juice-box.
- **Foreign (11):** bl-mey (Bozen), reality-shift (Linz), ruen (Lisbon),
  grandmas-house (Bristol), iron-deficiency (Lyon), stopstop (UK),
  g-town-justice (Graz), holy-motors (Tallinn), arottenbit (Milan),
  servant (Göttingen), spere (DE).

Weaker calls worth a second look:

- **youth**: a common name. It matches an mx3.ch alt-rock act from Zürich, and
  it plays Zürich DIY bills.
- **plastic-bags-for-helmets**: local only through its label (rural trauma
  records, St. Gallen) and its split tour with Emes. Place left empty.
- **huckleberry-kings / ziper**: based only on the event text ("7 Sedel-Bands").
- **bl-mey**: Bozen (South Tyrol) is not on the border list. Flip it to local
  if you count South Tyrol as border region.
- **holy-motors**: the Estonian band is assumed. The Emmenbrücke show with
  deleterolf fits a touring act, but the name is not unique.

## Unknowns that need a human decision (31)

Nothing conclusive was found online. The "lean" is a guess from the venues
and the other bands on the bill.

| Slug | Context | Lean |
|---|---|---|
| chi-q-aq | Provitreff, Post Squat, Ebrietas, KiFF | local |
| viral-pain | with FRANST; Ebrietas, Gewerbehalle Luzern, Offy Bern | local |
| gwalt-buffet | Ungerembode Belp, Ebrietas, Sommercasino | local |
| fievel | AKuT Thun, Sedel, BOX Davos; only foreign Fievels online | local |
| polar-shift | Swiss festivals (Greenfield, Summerside), Solothurn metalcore day | local |
| linksorthrin | support on Absturtz's (DE) Swiss farewell tour | ? |
| blood-stained | Picadilly Brugg hardcore bills | ? |
| forgotten-faces | Picadilly Brugg, Sunset Bar Martigny; IG forgottenfaces.official gives no place | ? |
| flirt | Ebrietas with Ain't ur Enn | ? |
| no-escape | Dynamo hardcore bills; a "No Escape" hardcore band from Mannheim (DE) exists | foreign? |
| steal | Dynamo with Death Before Dishonor; Dättwil skatepark | ? |
| brag | Bad Bonn, AKuT Thun; a Toronto BRAG exists | ? |
| umriss | Krachhort, OFF Bar with Emes and plastic bags; online matches are a Queens act or a DE project | ? |
| esa, linksvortritt, m-tch-please | KuZeB Bremgarten punk night | ? |
| teenage-kings, los-malditos-basureros | Erismannhof neighbourhood fest, Zürich | local |
| intense | LaKuZ Langenthal, Le Qwertz Lausanne | ? |
| dani-muriel | MILES Kriens, Offy Bern | ? |
| cry-o-state-cannibalism, liz, reyan, bange, xprmtl-beatmonstr | Offy the Off Space (Bern) experimental bills | ? |
| world-at-war | Dynamo with Soulprison, Deadweight, Cancel | ? |
| morla-canem | Ebrietas with Aloha Jones | ? |
| narthos-elite | "Metal-Gottesdienst" at Soho, Wangen a.A. May be a church service act, not a band | not_a_band? |
| benji-bonus, mr-garlic, semtex | rap acts on a KiFF party night | decide whether rap acts get pages |

## Other notes

- **Duplicate events inflate show counts.** Several acts reach the
  two-show threshold from a single real show entered twice: Bl!mey and
  Reality Shift (Post Squat, 11.07), the KuZeB night (04.09), Servant and
  Spere (KiFF, 02.10), Flirt (Ebrietas, 15.06) and Primate Anthem (Stellwerk,
  09.10). Worth a pass with `scripts/scan_queue_duplicates.py`, or a
  same-venue, same-day check in the threshold.
- **Line-up typos:** "Flirtan" and "Firtan" (KiFF, 02.10) are the German black
  metal band Firtan. "Chi'qaq" and "Chi'q'aq" already fold into one act.
- **g-town-justice:** a track page on their Bandcamp has lyrics hostile to a
  religious group. The band is foreign, so it gets no page, but the venue
  listing is in the DB.
- **Research method:** general web search finds little for small DIY acts.
  Searches limited to mx3.ch, Bandcamp and Instagram work much better. Guessing
  `linktr.ee/<name>` hits about one handle in three, and every hit still needs
  an identity check (4 of 15 hits belonged to someone else).

