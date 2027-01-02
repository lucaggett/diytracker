# Changelog

All notable changes to this project are documented in this file. The project
had no formal releases or tags before this changelog was written, so the
versions below were reconstructed from the git history and applied
retroactively. Versioning follows [Semantic Versioning](https://semver.org/):
`MAJOR.MINOR.PATCH`, with the project still in its `0.x` initial-development
phase (breaking changes can happen in a minor bump).

Releases before 0.70.0 are condensed to their headlines; the full entries are
in git history (`git log -p -- CHANGELOG.md`).

## [Unreleased]

- **Scrapers can be managed and built at `/admin/scrapers`** (migration `0019_scrapers`; backstage nav, under "More"). The page lists every source with an on/off switch, its last run, the last error, and how many of its shows were queued and published so far.
  - **Builder:** open a venue's programme page, click an event, its title and its date, check the preview, save. It uses iCal, RSS or schema.org data where the site has it, can read details from events' own pages, and has a blocklist per field. Ported from BaseTracker; its own texts are English only.
  - **Blocklists for the coded scrapers too,** metalgigs and petzi included: drop shows by title, performers, genre, description, venue, city or organizer.
  - New dependency: `html5lib`, which reads pages the way browsers do.
  - **Server-side:** run the migration. diytracker-admin merges and deletes venues itself: until it knows the `scraper` table, a scraper built for a merged venue is deleted with it. Catalogs updated (de/fr/it).

- **Less scraper traffic, and unused features removed** (migration `0018_drop_unused_tables`). In December 2026 under 1% of requests were people viewing pages; the same logs and the database showed which features nobody used.
  - **Refused with a 429:** five SEO crawlers (Ahrefs, SE Ranking, Barkrowler, serpstat, MJ12) and clients that claim to be Chrome but send neither `Accept-Language` nor `sec-ch-ua`. Crawlers are also told to stay out of the canton and genre filters on `/bands/` and `/venues/`; the filters still work for visitors. Search engines, link previews, AI crawlers and calendar subscriptions are unaffected.
  - **Scrape detector removed,** with its suspects page, weekly mail and honeypot link. It only recorded what is now refused.
  - **Pages removed:** `/contribute/` and its admin inbox, the intro texts for canton and genre pages (neither held any data), the weekly calendar image, the Excel export (and with it `openpyxl`) and `/admin/statistics`. The Traffic panel on `/admin` stays, and views per event are still counted for diytracker-admin.
  - **Scripts removed:** `merge_duplicate_venues`, `import_eventbot`, `scan_queue_duplicates` and `flask eval-flyers`. Use `/admin/dedup/venues` for duplicate venues.
  - **Server-side:** before deploying, run `sudo systemctl disable --now diytracker-job@suspect-report.timer`, or it fails every hour. Afterwards install the new `deploy/sudoers-diytracker`. The migration deletes the detector's records; only the pre-deploy backup still has them. diytracker-admin reads `scrape_suspect` and needs updating too. Catalogs updated (de/fr/it).

- **Promoter accounts and labels are gone** (migration `0017_remove_promoters`). That covers the dashboard, claiming shows, label pages, `/admin/labels`, the label field on the event form and the edit notifications. Former promoters are regular accounts and can still submit. Shows stay on the calendar.
  - `/label/...` links redirect to the calendar. Calendar subscriptions to a label (`/calendar.ics?label=...`) answer 410 instead of silently turning into the full calendar.
  - **Server-side:** the migration deletes the labels, who owned them and which shows carried them; only the pre-deploy backup still has that. `flask db downgrade` restores the tables, but empty. Update diytracker-admin at the same time: its copy of the models still expects the old columns. Catalogs updated (de/fr/it).

- **A mistyped end date can no longer take down the calendar.** The calendar lists a festival under each of its days, and nothing checked the end date, so an end year of 2206 made the homepage 334 MB and 9999 made it an error page. The event form now refuses an end date before the start or more than 60 days after it. Approving a scraped show drops an end date that far off, and the calendar stops at 60 days for events already stored. Catalogs updated (de/fr/it).

- **Uploaded photos are turned upright and lose their metadata.** Phones often save a photo unrotated with a note saying which way is up. Resizing dropped the note, so those flyers ended up sideways, and the flyer reader saw them sideways too. Smaller photos were stored exactly as uploaded, including the GPS position a phone writes into them. Every JPEG and PNG upload is now rotated and saved again without its metadata. GIFs are still stored as uploaded, and so are the images already on the server.

- **Event cards say who plays first.** Opening a card on the calendar (and on the canton, genre and label pages) used to list doors and address before the line-up, and the bands shared one line with the genres. The details now start with the bands, on their own line with their own icon, followed by doors and address; genres and tags stay where they were, below the address.

- **The review queue keeps your place.** Approving, deleting or bulk-removing an entry reloads `/queue`, and the page used to start at the top again, so working through a long queue meant scrolling back down after every row. The scroll position is now remembered across that reload, on `/queue` and on `/queue/duplicates` (`static/js/keep_scroll.js`). It is kept per browser tab, used once, and dropped after ten minutes, so opening the queue later still starts at the top. The confirmation message for the action is at the top of the page as before, so it is out of view when you are far down.

- **27 more venue scrapers**, for venues that are usually busy but had nothing announced: Sedel, Ebrietas, Südpol, Sudhaus, Böröm pöm pöm, ISC, ZAK, SAS, Fri-Son, Sägegasse, Hirscheneck, Manoir Pub, Flösserplatz, Camäleon, Dynamo (Saal and Werk21), AKuT, Mundwerk, Satellite, Estri.ch, Kult-Turm, Boschbar, Helsinki, District 28, APA, Heavysound Bar and Valhalla. They read concerts only, not party nights.
  - Rümpeltum and Safari Bar work again after their sites changed. KuZeB still returns nothing: its server leaves out a certificate.

- **Auto-approval, as a trial run** (migration `0016_auto_approval`). The queue marks the shows that could be published without a person looking, and says why the others couldn't. Shows that fit but have unchecked bands are flagged with the names. Nothing is published until `AUTO_APPROVE=on` is set.
  - It wants small, local shows: every band checked by a person, at least one local band, and a genre and venue that usually get approved. Large houses and promoters need at least half local bands.
  - `/admin/auto-approval` (backstage nav, under "More") has the blocklist for bands, venues and organizers, the list of large houses and promoters, the bands waiting for a check, and how the trial compares with the admins' decisions. Blocked names also get a warning in the queue.
  - **Server-side:** run the migration. Catalogs updated (de/fr/it).

- **The queue asks "which venue?" less often.** If every earlier approval of the same venue name went to the same venue, that answer is used again.

- **More venue data.** `data/venue_profiles.json` now covers 116 venues (was 74): every venue with two or more shows where something could be found. New are 39 capacities, 30 age limits, 14 payment answers, 39 websites, and accessibility info for 55.
  - `flask venues seed` now **fills blanks** in existing profiles instead of skipping them. Stored values are never changed; where the file says something else, it prints "kept".
  - **Researched accessibility info** (migration `0015_accessibility_source`) comes only from a venue's own website or an accessibility organisation. The page names the source and the date, and says the venue hasn't filled it in itself. It is never added to a venue that has answered, and saving the venue's form clears the source. When venues are merged, a venue's own answers beat researched ones.
  - New `flask venues geocode`: coordinates for venues with an address but no place on the map, from the federal address register (swisstopo, no key). Only exact matches are stored; the rest are listed.
  - **Server-side:** run the migration, then `venues seed data/venue_profiles.json` and `venues geocode`, each with `--dry-run` first. Catalogs updated (de/fr/it).

- **A page for helping without code** at `/contribute/` (`/fr/contribute/`, `/it/…`, `/en/…`), so people can help without a GitHub account. Linked from the footer, `/about`, the sitemap and `llms.txt`.
  - Three tasks have lists built from the data that shrink as answers go in: venues with shows that lack an age limit, payment or capacity; bands with enough shows whose origin is unknown; cantons with no venue that has ever had a show. The other tasks are fixed texts: missing crews, asking venues for accessibility info, testing calendar subscriptions, a phone test and proofreading.
  - Each answer is stored (migration `0014_help_answers`) and mailed to info@diytracker.ch with the subject `Mithelfen: <task>`, with Reply-To set when the sender left an address. If the mail fails, the answer is still stored. Honeypot and 10 posts an hour, as on `/about`.
  - `/admin/help` (backstage nav: "Help answers") lists open answers, oldest first, and marks them done or open again; both are in the audit log.
  - **Server-side:** run the migration. Catalogs updated (de/fr/it). The privacy page doesn't mention this form yet: answers can include a name and an email address.

- **Venue profiles** (migration `0013_venue_profiles`): a venue page can now show a website and social links, a description, a picture, the type of place, the capacity, and a "Good to know" block (payment, age limit, awareness team, food, getting home at night). All of it is optional and edited on the venue's page under `/admin/venues`. The options are translated; the description is shown as written in every language.
  - **Closed and moved venues:** the page stays up with a notice, but the venue leaves the map and the "more venues" lists and goes to the end of `/venues/`. If a show is still announced there, the show wins and the venue stays listed and on the map.
  - `/admin/venues` shows each venue's status and can list the ones missing a website, coordinates or a status. Merging venues fills the kept venue's blank profile fields from the deleted one; profile edits are in the audit log (`venue.profile`).
  - `data/venue_profiles.json` has researched profiles for 74 of the 82 venues with three or more shows, each with its sources.
  - **Server-side:** after deploying, check the result of `flask --app diytracker.app:create_app venues seed data/venue_profiles.json --dry-run`, then run it without `--dry-run`. Venues that already have a profile are skipped. Catalogs updated (de/fr/it).

- **A public list of venues** at `/venues/`, in all four languages, like `/bands/`: every venue with a show, the ones with shows coming up first, filterable by canton and genre. Linked from the header, the map, venue pages, the sitemap and `llms.txt`.
  - Venue pages get a calendar feed (`/calendar.ics?venue=<id>`; a merged venue's old ID keeps working), the genres the venue mostly hosts, all past shows grouped by year (was the latest 100), how often each local band played there, and a link to report mistakes.
  - **Server-side:** no migration. Catalogs updated (de/fr/it). Merge duplicate venues on `/admin/dedup/venues` first, as they now show up next to each other.

- **The repo is set up for contributors.** `CONTRIBUTING.md`, `SECURITY.md`, a pull request template and a bug report form. The new `flask seed-dev` fills a fresh development database with invented venues, bands, shows, a label, a review queue and three logins; it refuses a database that has accounts or events, and any server with `CANONICAL_HOST` set. `docs/development.md` has a quick start that works again (it still pointed at `.env.example` in the repo root). The public footer links to the source code.
- **License: AGPL-3.0 or later** (`LICENSE`). Until now the repo had none.

- **A page of similar calendars elsewhere** at `/calendars/`, in all four languages: 17 non-commercial calendars and directories, grouped by country, linked from the footer, the sitemap and `llms.txt`. The list and the rule for what belongs on it are in `services/calendars.py`. Catalogs updated (de/fr/it).

- **City pages** at `/winterthur/`, `/biel-bienne/`, `/lausanne/` and so on, next to the canton pages: upcoming shows, venues, the latest past shows and a calendar feed (`/calendar.ics?city=winterthur`).
  - A city gets a page once it has at least two venues with shows and five shows, past ones included, so pages don't come and go with the calendar. That is 14 cities today. Cities named like their canton (Zürich, Bern, Luzern, ...) keep the canton page only. The rule is in `services/cities.py`.
  - Canton pages, venue pages and past event pages link to them, and they are in the sitemap and `llms.txt`. City names and prepositions follow the page's language ("in Biel", "à Bienne").
- **Venue pages show more than the next shows:** past shows, a flyer wall, the local bands that have played there, other venues in the same city (or the canton), and links to the city and canton pages. A venue with nothing coming up no longer describes itself to search engines as "0 upcoming events". Cancelled and postponed shows are left out of the past shows.
  - The upcoming shows are also in the page's `MusicVenue` JSON-LD, as on the band pages, and both now say when a show is cancelled or postponed.
  - **Server-side:** no migration. Catalogs updated (de/fr/it). After deploying, resubmit the sitemap in Search Console.

- **Vague Visions has a band page**, filled from their Linktree, with three past shows. The new `scripts/import_band_events.py` adds past shows and flyers from `data/band_events.json`, which the queue would reject as over. **Server-side:** after deploying, run `python scripts/import_band_events.py data/band_events.json --apply`, then `flask --app diytracker.app:create_app acts import data/act_origins.csv`, then `flask --app diytracker.app:create_app bands seed data/band_linktrees.json`.
- **Fix: today's shows no longer count as past.** Event dates are stored at midnight, so from 00:00 on the day itself the event page said "This event has already taken place", and the show was missing from the venue, canton, genre, band and label pages, search, the map counts and the calendar feed. An event is now past once its last day is over, everywhere.
- **Pictures for 77 more band pages**, from the bands' own mx3 and Bandcamp pages, in the new `data/band_pictures.json`. Each also gets a link to that page. **Server-side:** after `acts import`, run `flask --app diytracker.app:create_app bands seed data/band_pictures.json`.
- **Pictures for the 114 band pages pre-filled from Bandcamp.** `data/band_bandcamps.json` now has each band's own picture from its Bandcamp page (for four bands, a release cover), and `bands seed` can download from Bandcamp's image host. The new `--fill-logos` option also adds the picture to pages seeded before that have no logo, without touching their bio, links or design. **Server-side:** after deploying, run `flask --app diytracker.app:create_app bands seed data/band_bandcamps.json --fill-logos`.
- **"I, Delusionist" and "Different, Separate Band" are read as one band each** on the submit page and everywhere else a line-up is split, even when they are not stored yet. The names are listed in `WHOLE_NAMES` in `services/acts.py`; add a band there if its name contains a comma or another separator.
- **More bands classified** in `data/act_origins.csv`: the upcoming and most-listed unknown acts, each with a source. Whoresnation (Besançon) was tagged local by mistake and is now foreign. **Server-side:** run `flask --app diytracker.app:create_app acts import data/act_origins.csv` after deploying, before `bands seed`.

- **Labels, duplicate venues and events, and accounts are now managed on the web admin**, so other admins can do this work without SSH access to the server. All four used to need the diytracker-admin TUI.
  - **`/admin/labels`:** create a label for a promoter, rename it, change its description, hand it to another promoter, or delete it. Its events stay on the calendar without the label. Renaming changes the label page's address. Promoters still manage their own labels on `/promoter/`, and the promoter's delete now uses the same code.
  - **`/admin/dedup/venues` and `/admin/dedup/events`:** the duplicate scans, with a confirm page before every merge. The confirm page shows what moves, what gets filled in and what gets dropped. Merges can't be undone. The merged-away pages redirect to the one kept (new for events), and the audit log (`venue.merge`, `event.merge`) keeps their details so a wrong merge can be rebuilt by hand. A merge whose rows are already gone is refused with a fresh scan.
  - **`/admin/accounts`:** create band-only, regular and promoter accounts with the invite email (Schwiizerdütsch, English or French, the same texts as before), switch an account between those three types, resend an invite that hasn't been accepted, and see every account with its type and invite state. Creating and resending are rate-limited to 20 an hour per admin. Everything is audited (`account.create`, `account.type`, `account.invite`). Account creation was never audited before.
  - **Kept behind SSH on purpose:** admin rights, passwords, deleting accounts and the database tools all stay in diytracker-admin. No web form or service can set `is_admin`, and the account pages refuse to change or re-invite an admin account. The invite link is only ever emailed to the account's own address and never shown on the page. A new link can't be sent once the account has a password, so an admin can't use the page to take over an account.
  - **Fix:** the venue dedup scan proposed merging the "Unknown venue" placeholders, which exist once per city on purpose. Merging them would have put unrelated events on one placeholder. They are now left out of the scan, which also covers `scripts/merge_duplicate_venues.py`.
  - `queue_review.discard`/`unflag` no longer default to `actor="tui"`; callers pass the actor. Catalogs updated (de/fr/it).
  - **Server-side:** deploy the app first, then update diytracker-admin. Its labels, dedup and account-creation screens are removed in the matching change there.

- **121 more band pages pre-filled, most of them from Bandcamp.** Seven come from the band's Linktree, among them Reforge, Taoist, Schammasch and Annie Taylor. The other 114 come from the band's own Bandcamp page: a release as a click-to-load player and the Bandcamp link, plus the bio, website and socials where the band lists them, but no avatar. These are in the new `data/band_bandcamps.json`, in the same format. Every Bandcamp page used states a Swiss location, except KLAW's, which says Binzen near Lörrach. 13 bands without a place now have one, and four that only said "Switzerland" got their town. **Server-side:** after deploying, run `flask --app diytracker.app:create_app acts import data/act_origins.csv`, then `bands seed` with `data/band_linktrees.json` and with `data/band_bandcamps.json`. Pages that already have a profile are skipped.
- **Ten more band pages pre-filled from Linktree**, this time bands without a website of their own: Decay Remains, Old Kids Noise, Total Annihilation, Cancel, Ain't ur Enn, Tyrmfar, Hunted like thieves, Raw Reflections, Sin Imperio and Primate Anthem. They were picked from the most-listed local bands without a page, and each was checked to be the Swiss band in the same way as the first batch. **Server-side:** after deploying, run `flask --app diytracker.app:create_app bands seed data/band_linktrees.json` once. Pages that already have a profile are skipped.

- **The acts field is plain text again.** The one-item-per-act picker on the submit and edit forms is gone: line-ups can be pasted, copied to and from the title, and tweaked like any text. Write them however you like; the server reads newlines, commas, " + ", "|", "//" and ";". The picker also caused broken line-ups: it kept "Decay Remains + I" as one act and saved the comma in "I, Delusionist" as a line break.
- **The submit page's band picker is collapsed** into one line ("Bands: 2 new · check (optional)"). Sorting new names is optional and can be left to admins on `/admin/bands`; it opens by itself only when the page comes back with picks.
- **Stored bands stay whole in line-ups** even when a separator runs through the name: "I, Delusionist" is no longer "I" and "Delusionist", and "OG LU" keeps its "LU" instead of losing it as a canton code.

- **Fixes from the 2026-12-10 bug hunt** (migrations `0011_submitter_can_submit`, `0012_merge_aliases`).
  - **Band-only accounts can no longer submit.** Until now every logged-in account could publish events, add genres and tags, use the flyer reader, and create a public band page by picking "New band · local". `submitter.can_submit` separates the two: every existing account keeps it, new accounts start without it, and admins and promoters always have it. Accounts without it get a 403 on `/submit`, `/genres`, `/tags` and the band and flyer APIs; their nav shows "My band" instead of "Submit", and setting a password sends them to their band.
  - **A submitter's "New band · local" is only a proposal now.** It is stored with the new, weakest source `submitter` and gives no band page until an admin confirms it under the new "Needs review" filter on `/admin/bands`. Line-up tags like "(CH)" still count as before.
  - **Scrapes no longer fail every run over one bad row.** Rows from venue listings aren't filtered by known URLs, so an invalid one came back every run, broke the unique constraint on `skipped_url`, and with no rollback failed the rest of the import and its final commit.
  - **Image uploads are capped at 60M pixels before decoding.** A few-hundred-KB 13000×13000 PNG used to decode to ~0.7 GB (more in the flyer reader); parallel uploads could OOM the workers.
  - **The flyer reader fits inside the worker timeout:** one 25 s attempt, and `gunicorn_conf.py` sets `timeout = 60` explicitly (was gunicorn's implicit 30 s, with 30 s × 2 attempts on the API).
  - **A venue error on `/submit` keeps the form** instead of redirecting to an empty one, and the flyer reader now reads a new venue's postcode, whose absence was the usual cause.
  - **Migrations are all-or-nothing on SQLite.** DDL used to commit statement by statement and the foreign-key check ran after the commit, so a failure left a half-migrated database behind the old code.
  - **Merged genres and tags stay merged.** A merge now leaves an alias, so the next scrape or submission with the old spelling resolves to the target instead of re-creating it.
  - **Descriptive words stay tags.** A genre name that matches no genre but does match a tag ("Spoken Word", "80s", the 0010 conversions) is filed as that tag on approval and submission.
  - **ALL-CAPS line-ups keep their last word:** "LET IT BE" was the foreign band "LET IT".
  - **`deploy.sh` backs up only when a migration is pending and keeps 20** (was every deploy, keeping 5, which CI's per-push deploys rotated away within hours), named after the commit the schema belonged to; `UV_NO_DEV=1` keeps the dev tools out of the production venv.
  - **`recover_db.sh` pauses the job timers and stops running jobs** around the database swap.
  - **CI's autofix job no longer keeps a write token on disk** while `npm ci`/`uv sync` run install scripts; the token is given to the push command alone.
  - **eventbot forwarder:** `scripts/eventbot_forwarder.py` runs under the eventbot machine's system Python, and the 3.14 reformat had made it a syntax error there. Restored, and ruff now targets py39 for that file.
  - **Server-side:** `deploy.sh` runs both migrations. Re-install `deploy/sudoers-diytracker` (new rules for the job timers). Copy the forwarder to the eventbot machine. The diytracker-admin tool must set `can_submit` on new accounts that should be able to submit.

- **The Other/Concept genres are tags now** (migration `0010_concept_genres_to_tags`).
  - "Other/Concept" was a parent genre for things that describe an event rather than its music: Spoken Word, Exhibition, 80s, Horror, vinyl DJ and the like. That's what tags are for. All 16 genres under it become tags of the same name, along with four unlisted genres of the same kind (live music, Live music festival, Name your price, synth DJ afterparty). Every event that had one gets the matching tag, after any tags it already had. The genres are then removed from the events and the catalog, and the Other/Concept parent is deleted along with its old slugs.
  - On the production copy that is 20 genres becoming 20 tags on 47 events (58 links). Four past events had only these genres, so they are now listed without a genre but keep their tags.
  - The calendar loses the Other/Concept genre filter; the same events are under the filter's "Tags" category. `/genre/other-concept/` and its four pre-rename slugs (`RETIRED_SLUGS` in `services/genre_catalog.py`) 301 to the calendar.
  - **Server-side:** `deploy.sh` runs the migration. It can't be undone with `flask db downgrade`; take the usual backup first.

- **A directory of local bands: `/bands/`.**
  - Every band with a page now shows up in one list, with bands that have shows coming up first (soonest first), then the rest by number of shows. Before this, a band page could only be reached from a line-up or the sitemap, so the pre-filled Linktree pages had no way in at all. Each row shows the band's name, place, next show or past show count, its top genres, and its logo if the band has a profile.
  - Two filters, by canton (where the band plays) and by genre, are plain links, so they work without JS and can be shared (`/bands/?canton=bern&genre=punk`). An unknown canton or genre is a 404, as on the `.ics` feed. Filtered views have `/bands/` as their canonical URL.
  - The site nav has a new "Bands" link after Calendar. Every band page has an "All bands" link under "Back to calendar". `/bands/` is in the sitemap and `llms.txt`. The list is built from the band pages that already exist and is cached; event, venue and band-profile writes clear it as before. Catalogs updated (de/fr/it). No migration.

- **CI builds the CSS itself; forgetting the local Tailwind rebuild no longer fails the pipeline.**
  - `static/css/output.css` is committed and served as-is, and the `tailwind` job failed whenever the committed file differed from a fresh build. That happened all the time: on every template change pushed without a rebuild, and also after a rebuild, because a local `node_modules` older than `package-lock.json` (4.3.3 locally against 4.3.5 in the lock) produces slightly different CSS from what CI's `npm ci` installs.
  - The auto-format job on `main` is now an `autofix` job that also rebuilds the CSS with the locked Tailwind. When either step changes something, it makes one `chore:` commit on top of the tested commit, and the deploy job ships that commit, so rebuilt CSS goes live with the change that needed it, not with the next deploy. It checks out the tested commit, not the branch tip, so nothing untested can slip in; if `main` moved on in the meantime, the push is rejected and the newer run deploys instead. On pull requests a stale `output.css` is now a warning; a CSS build that fails outright still fails the job.
  - After the bot commits, `git pull` before your next commit on `main`, the same as after an auto-format commit.

- **Ten band pages pre-filled from the bands' own Linktrees, to show bands what their page can look like.**
  - Until a band asked for edit rights, its page showed only the house look with the shows below. To have something to show bands when we pitch the feature, the pages of ten of the most-listed local bands are now pre-filled from their public Linktree: XOXO, HoaraH, Insanity61, IVY, The Midlandfuckers, Expellow, SimonTRYtoCRY, NOFNOG, God in Therapy and Path of Wrath. Each one was checked to be the Swiss band (Linktree text, mx3.ch, label or Bandcamp location); same-named accounts belonging to someone else were left out. The research is in `data/band_linktrees.json`: the band's own Linktree tagline as the bio (none where it isn't one), a trimmed link list with the latest release as a click-to-load player, and the Linktree avatar as logo.
  - The new `flask bands seed FILE` loads that file. It never touches a band that already has a profile, so it is safe to run again; it runs every link through the same checks as the editor, fetches avatars only over https from Linktree's image host and puts them through the normal upload validation, and logs each page as `band.seed`.
  - A page used to count as claimed as soon as it had a profile, which would have hidden the "Is this your band?" note on exactly the pages meant to advertise the feature. Claimed now means a band member has edit rights. A pre-filled page says "We put this page together from your public links" and invites the band to take it over; once someone from the band has access, the note goes away.
  - `flask bands seed FILE --overwrite` re-applies the file to pages that were seeded before, for when the research in `data/band_linktrees.json` is corrected: the bio, links and logo are replaced, and the theme, header image and section switches are kept. If an avatar fails to download, the page keeps the logo it already had. Pages a band member can edit are still never touched, because they hold the band's own work and there is no history to restore it from. Overwrites are logged as `band.seed` with `overwrite=1`.
  - **Server-side:** after deploying, run `flask --app diytracker.app:create_app bands seed data/band_linktrees.json` once. `deploy.sh` does not run it. Catalogs updated (de/fr/it).

- **Band pages lose the site nav and stay out of the seasonal theme unless the band opts in.**
  - A band page is the band's own link-in-bio page, but it still carried diytracker's header nav (Calendar, Map, Login, About) between the band's zone and the show listings. The nav is gone there. The torn edge still divides the two zones and the footer is unchanged. The "Back to calendar" link that sat at the top of the band zone is gone too; the page's only way back is the "Back to calendar" link at the bottom, as on every other public page. Every other public page keeps the nav.
  - The seasonal decoration (the green misprint, snow and fairy lights from 1 December to 6 January) used to land on band pages too, on top of the colors the band picked. Band pages are now plain by default. The editor's "From diytracker" box has a new checkbox, "Join in the site's seasonal decorations", for bands that want it. The choice is stored with the band's theme, so no migration is needed.

- **Bands can design their own page: `/bands/<slug>/` becomes a link-in-bio page** (migration `0009_band_profiles`).
  - The band page now has two zones. Above the torn edge is the band's own: name, place, logo, header image and a short bio, then a stack of buttons in the band's colors. Below it is diytracker's, in the house style as before: upcoming shows, past shows, venues and genres. A page nobody has claimed yet gets the house look (ink, paper, bleed red, stamp buttons). It also gets a short note at the bottom pointing the band to the contact form.
  - An admin gives an existing account edit rights on a band from the new "Page editors" column on `/admin/bands`. Accounts are still created in diytracker-admin; granting and revoking are audit-logged (`band.grant`, `band.revoke`). The account then finds its band under "My band" in the backstage bar. Admins can edit every band from the same column.
  - The editor at `/band/<slug>/` has the form on the left and a live preview on the right. The preview is the real page partial, so what the band sees is what gets published. The band picks free background, text and accent colors, a font for the name (the house stamp, typewriter, newspaper, plain, heavy) and for the text, a background texture (photocopy grain, halftone, scanlines, stripes), a button style (stamp, outline, solid, rounded, misprint) and the alignment. Six presets give a starting point. A contrast meter shows whether the text is readable, and the server refuses a text/background pair under 4.5:1. Button text picks ink or white by itself. There is no free CSS: every value is checked against a fixed list or a `#rrggbb` pattern before it reaches the page.
  - The band's list holds links, headings, dividers and players, reordered by dragging or with the arrow buttons. Links to Bandcamp, Instagram, Spotify, YouTube and a dozen other platforms get a small platform tag. Players take a Bandcamp, Spotify, YouTube or SoundCloud link or the provider's embed code. The server rebuilds the player URL from the parts it recognises, so nothing pasted is passed through. YouTube runs through youtube-nocookie.com.
  - Players are click-to-load: the page shows a button, and nothing is requested from the provider until a visitor clicks it. The CSP gains a `frame-src` listing exactly those four player hosts. The privacy policy (all four languages) now describes the players and lists band-page content among the stored data.
  - The next show is always at the top of the band's list as a large card, filled in from the calendar. A flyer wall shows the flyers from the band's shows, newest first. A calendar subscription box offers a per-band feed, `/calendar.ics?band=<slug>`. A band can turn the flyer wall and the calendar box off; the next-show card stays. A bio, when set, becomes the page's meta description, and the header image or logo becomes its share image.
  - **Server-side:** `deploy.sh` runs `flask db upgrade`, which applies `0009_band_profiles` (three new, empty tables). The diytracker-admin tool needs its vendored `models.py` re-copied, or it refuses to start against the new schema.

- **Fixed: the Bands pages crashed on the server with "no such column: act.alias_of"** (migration `0008_act_alias_of`).
  - The `alias_of` column was added by editing migration `0007_acts` after that migration had already run on the server. Alembic had recorded `0007_acts` as applied, so the next `flask db upgrade` did nothing, and every query on the `act` table asked for a column the table didn't have. `0007_acts` is back to the version the server ran, and the new migration `0008_act_alias_of` adds the column. A database that ran the edited `0007_acts` already has the column, and the migration leaves it alone there.
  - **Server-side:** `deploy.sh` runs `flask db upgrade`, which applies `0008_act_alias_of`. If `flask acts import data/act_origins.csv` and `flask acts classify` failed after the last deploy (they hit the same missing column), run them again.

- **Band pages for local acts: `/bands/<slug>/`** (migration `0007_acts`).
  - Bands are parsed out of the free-text line-ups by the new `services/acts.py`. The parser handles what the data really contains: country tags in brackets (kept as tags), "/ genre" and "@ venue" descriptions, `+ Guests`, `x` collaborations, "FRI:" headers, bullets, DJ and afterparty slots, and series names repeated as acts. Spelling variants share one page under the most common spelling.
  - Only local acts get a page: bands from Switzerland, Liechtenstein or the border region (Konstanz, Lörrach, Annemasse, Bregenz, Como…). They also need an upcoming show or two shows in all. Touring bands from further away are linked nowhere.
  - A new `act` table stores each band's origin (`local`, `foreign`, `unknown` or `not_a_band`) with a place, a source and evidence. Sources rank `admin` > `research` > `tag`, and a weaker source never overwrites a stronger one. A band nobody has decided on has no page.
  - The page shows upcoming shows as calendar cards, past shows, venues played and the main genres, with `MusicGroup` JSON-LD. The event page links each local band in its line-up, and the event JSON-LD's performers get a `url`. Band pages are in the sitemap.
  - `/admin/bands` (linked from the admin page) lists the bands with enough shows, undecided ones first, with the tags, shows and venues to decide from. Each row can be set to local, foreign, unknown or not a band, with a display name and place; changes are audit-logged. The backstage top bar links it as "Bands"; Page Texts, Analytics and Statistics moved behind a collapsed "More ▾" there to keep the bar short.
  - `flask acts import data/act_origins.csv` loads researched origins, `flask acts classify` stores what line-up tags like "(CH)" or "(DE)" decide, and `flask acts export FILE` writes the table out. `data/act_origins.csv` holds the research: 245 bands, each with an evidence link, plus `alias_of` rows for misspellings.
  - Spelling variants share one band: names that differ only in hyphens or spaces ("Cry-O-State Cannibalism" / "Cryostate Cannibalism") fold together under the slug that has a decision, so a decided band's URL never moves. A misspelling needs an `alias_of` row (CSV) or the "same as…" field on `/admin/bands`; its URL 301s to the band. "A & B" counts as two bands when either half also plays alone, and a tag right before "&" ("Ektomorf (HUN) & Fear Lab (CH)") always splits.
  - The queue shows each row's line-up act by act. A known band (any spelling the directory already folds) is ticked and the show joins it on approval. A new name gets a picker: "New band" (the default; a "(CH)"/"(DE)" tag in the line-up decides its origin), "New band · local/foreign", "Same as …" for up to three close spellings of known bands, or a typed "or same as…" with autocomplete. Approving stores the choice (`admin` source, logged in the `queue.approve` entry), and a tag now also decides a known band nobody has decided on yet.
  - `/submit` has the same picker, live: it updates as the acts are typed (`/api/lineup_match`, logged-in only), and offers every known band in the "or same as…" field. An admin's pick is an admin decision; anyone else's counts like a line-up tag, so research and admin decisions always win over it.
  - Alias rows catch their own hyphen variants too, like decided bands do.
  - The line-up parser also splits "X" and "vs." collaborations, drops whole party credits ("by Sternsnoops x KIFF Allstars") and date leftovers from day headers ("Mittwoch, 01. Juli 2026"), and keeps brackets glued inside a name ("In'litnm(e)nt").
  - **Server-side:** one migration, `0007_acts`. After deploying, run `flask acts import data/act_origins.csv` and then `flask acts classify`. Catalogs updated (de/fr/it). Resubmit the sitemap in Search Console.

- **Fewer 404s for Google: quiet canton and genre pages stay up, and merged or deleted pages redirect** (migration `0006_url_redirects`).
  - Canton and genre landing pages used to exist only while something was coming up there, so in a quiet month `/basel-stadt/` or `/genre/reggae-ska/` went 404 and dropped out of the sitemap, then had to rank again from scratch. Now every canton with a venue, and every genre with a show in the last two years, keeps its page. With nothing coming up, the page says so, still lists the venues (and for a genre, the cantons where it plays), links to the archive, and gets its own meta description instead of "0 upcoming shows". They stay in the sitemap, and their `calendar.ics` feeds return an empty calendar instead of a 404 that would break subscriptions. The footer, the filters and `llms.txt` still list only cantons and genres with something coming up (`canton_directory()` / `genre_directory()`); pages, the sitemap and the feeds use the new `known_canton_directory()` / `known_genre_directory()`.
  - New `url_redirect` table and `services/redirects.py`. When a venue is merged into another (`merge_group`, used by `scripts/merge_duplicate_venues.py`), its `/venues/<id>/` URL now 301s to the venue it was merged into instead of 404ing, in every language. In the admin list, deleting an event takes an optional "dup of #" ID; with one, the deleted event's URL 301s to that event. Chains collapse when written (A→B then B→C leaves A→C), so a redirect is always one hop. The hard-coded redirect from event 397 to 557 is now a row the migration seeds.
  - Merges before this change weren't recorded anywhere, so their URLs still 404. `flask add-redirect venue|event OLD_ID NEW_ID` adds one by hand, for example for the venue URLs Search Console lists as "Not found (404)".
  - robots.txt also disallows `/fr/search`, `/it/search` and `/en/search` (they already carried `noindex`). `og:image` on every page, and an event's flyer image, now use `CANONICAL_HOST` like the canonical link, instead of whatever host the request came in on.
  - **Server-side:** one migration, `0006_url_redirects`; `deploy/deploy.sh` runs `db upgrade`. Catalogs updated (de/fr/it). After deploying, resubmit the sitemap in Search Console.

- **Legal pages finished: the Terms of Use (AGB) are live, and the privacy policy matches what the site does.**
  - `/<lang>/agb` serves the Terms in all four languages instead of "WIP", and it's in the sitemap. The draft banner is gone, the place of jurisdiction is the Canton of Aargau, and the takedown address is `info@diytracker.ch`.
  - Privacy policy, all four languages: added the contact form (name, email and message, forwarded by email, with a copy in the log for 90 days), the email provider as a recipient, anonymous visit counts from the server logs, and the session cookie's language setting for logged-in contributors (visitors who aren't logged in get no cookie). Removed "accounts are deleted after prolonged inactivity", which nothing implemented.
  - `kontakt@diytracker.ch` is replaced by `info@diytracker.ch` everywhere, including the contact form's error message (catalogs updated).
  - New `deploy/logrotate-diytracker`: the logs in `logs/` (gunicorn access log with IPs, contact-form log) were never rotated, so the policy's "logs kept at most 90 days" wasn't true. They now rotate daily and are deleted after 90 days.
- **Event and queue logic moved out of the routes into services, with one rule for commits.**
  - New `services/transaction.py`. Services only stage changes; routes, CLI commands and jobs commit through `unit_of_work()`, which rolls everything back if any step fails. A service schedules what its change invalidates (the cache, the genre taxonomy) with `after_commit()`, which runs only after a successful commit.
  - New `services/queue_approval.py`. `ApprovalValues.from_staged()` holds the override and fallback rules, and `approve()` returns `Approved` or `NeedsConfirmation` (venue candidates, duplicates, the same night, a missing canton), or raises `QueueActionRefusedError`. Also `reject()`/`reject_many()`. The `/queue` route went from about 280 lines to two short functions, and a POST no longer runs the page's listing query first.
  - `services/events.py`: `EventData`, one `event_data_from_form()`, and `create_event()`/`update_event()`/`delete_event()`. The hand-written copies of the event form in `/submit` and the admin edit are gone; the edit page's prefill is `EventForm.fill_from(event)`.
  - `services/venue.py`: `update_venue()`, `delete_venue()` (raises `VenueInUseError`) and `rotate_accessibility_link()`.
  - Stopped committing: `queue_review` (`purge_past`, `discard`, `unflag`, `discard_many`, `unflag_many`), every `genre_catalog` write (including `seed_taxonomy`; the `commit=` parameters are gone) and `ingest_event` (its `commit=` parameter is gone).
  - Still committing on their own, to move later: the label and promoter-claim routes, auth, page texts, clearing scrape suspects, and the view/suspect counters.
- **Event genres are links to catalog genres, not text** (migration `0004_event_genres`).
  - A new `event_genre` table links each event to its genres, in order. `event.genre` (the text) and `event.parent_genres` (the `,Metal,Punk,` string an ORM listener kept in sync, recomputed for every event after each taxonomy edit) are dropped. An event's parent genres now follow the taxonomy as soon as it changes.
  - The migration splits each event's genre text on `,` `·` `/` `|` `;`, drops noise words such as "concert", applies the spelling aliases and matches the catalog loosely. Tokens the catalog doesn't know become new genres without a parent ("Other") that are **unlisted**: events keep them, but the submit form's picker doesn't offer them.
  - One path from text to genres, `genre_catalog.resolve_genres()`, used by `/submit`, the admin edit and queue approval. A genre typed that isn't in the catalog becomes an unlisted genre too. The four separate normalizers and `services/ingest_genres.py` are gone.
  - `/genres`: unlisted genres show under "Other" with their event count, and filing one under a parent lists it. Admins can **merge** one genre into another, for typos like "Harcore Punk"; its events move over. A genre that events still use can no longer be deleted; merge it instead.
  - `/get_genres` (the picker's list) offers listed genres only.
- **Genre picker fixed, and autofill in the queue's edit rows.**
  - Typing a genre that isn't in the list and pressing Enter threw a JavaScript error and added nothing, since Choices.js 11 (the unpinned CDN link had already been serving it). Now Enter picks the highlighted suggestion when it contains what was typed ("black me" → Black Metal), and otherwise adds the text as typed. Both forms share one picker, `static/js/genre_picker.js`.
  - `/submit` sent back with an error keeps the genres picked.
  - Queue, "Approve with changes": the genre field is the same picker, starting from the scraped genres already split up. The venue name suggests known venues, and picking one fills city, postal code, canton and street, so approval files the event under that venue instead of creating a new one.
  - Removed `scripts/archive/migrate_genre_taxonomy.py`, which no longer ran.
- **Event tags** (migration `0005_event_tags`). Next to their genres, events can now carry tags that describe the event rather than its music, such as "all ages", "benefit" or "free entry".
  - New `tag` and `event_tag` tables, the same shape as the genre links: each event's tags are kept in the order they were given. Both tables start empty. `db upgrade` creates them, and `deploy/deploy.sh` runs it.
  - The submit form and the admin edit form have a tag picker that works like the genre picker. Typing a tag that doesn't exist yet and pressing Enter creates it when the form is saved. Matching is case-insensitive, so "Benefit" and "benefit" are one tag. `,` and `;` separate tags, so they can't be part of a tag's name.
  - `/genres` has a new tags section. Anyone logged in can add a tag and delete one they added while no event uses it. Admins can rename and merge tags, and can delete any tag, which takes it off its events.
  - Tags show on the calendar's event cards and on the event page, and they fill the calendar filter's "Tags" category. That category had been empty since the old `event.other_tags` field was dropped, because the card template still read the missing field. The filter now also splits category and value on the first colon only, so a tag like "Kids: free" survives.
  - New `/get_tags` endpoint for the picker. `/tags` is added to the slugs reserved from canton landing pages.
- **Background jobs moved out of the web server.** The scraper, the admin traffic stats and the suspicious-traffic report used to run as threads inside one gunicorn worker. That needed an `ENABLE_SCRAPER` flag, a `post_fork` hook and per-process locks, and the jobs died for good whenever that worker was recycled. They are now one-shot `flask` commands (`scrape`, `stats`, `suspect-report` in `diytracker/cli.py`) run by systemd timers through a single template unit, `deploy/diytracker-job@.service`.
  - The admin dashboard's scrape progress now works from any worker. It is read from `instance/scrape_progress.json` instead of one process's memory.
  - "Next scrape" comes from the systemd timer.
  - `/admin/analytics/stats` no longer starts a thread when the stats are stale.
  - `ENABLE_SCRAPER` is gone.
- **Fixes:**
  - Subscribed calendars (`/calendar.ics`), the venue map and the admin dashboard now keep a festival that is still running, instead of dropping it once its first day has passed.
  - The admin "Link" button for venue accessibility forms is now a POST. As a GET, any page loaded in an admin's browser could rotate a venue's token and break its link.
  - `/submit` no longer leaves the flyer file behind when the submission is refused (unknown venue, duplicate event).
  - Bulk-assigning genres is all-or-nothing and commits once. Before, a bad entry left half the form applied, and a name over 100 characters caused a 500.
  - Deleting a genre commits the delete and the events' new genres together.
  - `ScrapedEvent.approved_at` is now written in UTC, like the row's `created_at`.
  - `scripts/deploy_remote.sh` no longer reads `DIYTRACKER_DEPLOY_HOST`. It deploys to production unless you pass a host.
- **Duplicate detection no longer relies on `event_hash`.** The hash covered nine fields with no separators and went stale whenever an event was edited or its venue merged (442 of 909 production events). It only ever caught byte-identical copies. Every duplicate check now uses the fuzzy matcher the queue already had: same day plus a matching title, or the same venue and city. Against the production data it flags all 31 same-venue, same-night pairs currently on the calendar, none of which the hash caught.
  - `/submit` now shows the matching shows and asks for confirmation before listing a second copy. Before, a renamed copy ("Kanonenfieber" / "Kanonenfieber, Mental Cruelty") went straight through.
  - Queue approval: an admin's "this is a different show" confirmation is now final. The hash used to overrule it.
  - The admin edit page always saves and then warns when the edited event looks like another one. Before, an exact match was refused and a near-match passed silently.
  - The `event_hash` column is dropped (migration 0002).
- **Translations: the `.po` files are the source, compiled at deploy.** CI checked the `.po` files, but the site serves the compiled `.mo` files, which only `scripts/i18n_populate.py` produced and which were committed. So CI could pass while production showed English.
  - `scripts/i18n_populate.py` and its 2,000-line dict of translations are gone. Translations are edited in the `.po` files directly (see "Translations" in `docs/development.md`).
  - `.mo` files are no longer committed. `deploy/deploy.sh` compiles them, CI compiles them, and the tests compile their own from the `.po` files.
  - The app logs a warning at startup when a locale's compiled catalog is missing or older than its `.po`.
  - `translations/en` is gone: the English text is the source, and gettext shows it when there is no catalog.
  - `deploy/deploy.sh` now runs inside a function, so a `git pull` that changes the script can't change it halfway through a run.
- **Schema migrations with Alembic (Flask-Migrate).** The schema used to come from `db.create_all()` at worker startup plus one-shot `ALTER` scripts, and production had drifted from the models. It now belongs to the revisions in `migrations/versions/`. `deploy/deploy.sh` runs `flask db upgrade` before every restart, `flask init-db` sets up a new database, and `tests/test_migrations.py` fails when the models and the migrations disagree. See "Schema changes" in `docs/development.md`.
  - `0001_baseline` is production's schema as it stood, copied from its `sqlite_master`.
  - `0002_reconcile_schema`:
    - drops `event.event_hash` and the dead `scraped_event.approved` (it contradicted `status` on about 500 rows);
    - makes the `created_at`/`updated_at` columns NOT NULL;
    - adds the missing `event.label_id` index and the missing UNIQUE on `submitter.invite_token`;
    - gives `genre.parent_id` its `ON DELETE SET NULL`.
  - Workers no longer create tables or seed genres at startup.
- **Venues outside Switzerland and Liechtenstein are removed and kept out** (migration `0003_switzerland_only`).
  - **Removed:** 8 Austrian venues (scraped from metalgigs, which sends Austrian state codes as the region) and 2 German ones (submitted without a canton), with their 11 past events.
  - **Rejected:** 58 scraped rows from abroad. They keep their URL, so they are never fetched again.
  - **Data fixes needed for the new constraint:** blank cantons become NULL, and the typos `Lu`, `WS` and `ZU` become `LU`, `VS` and `ZG`.
  - **Three safeguards from now on:**
    - ingest refuses a row whose region isn't a Swiss canton code or `LI`;
    - a new venue must have a canton, or one that can be worked out from its city. `/submit` keeps the form and asks for it, and queue approval asks for the canton on its confirmation page. The queue form has a new Canton field;
    - a CHECK constraint on `venue.canton` refuses anything else at the database level.
  - The admin venue editor now offers Liechtenstein, so the Vaduz venue can be edited again.
- **Choices.js 11.2.4 and flatpickr 4.6.13 are served from `static/vendor/`** instead of jsDelivr. Unpinned CDN URLs meant any new upstream release went live on the event forms unreviewed. The CSP no longer allows the CDN.
- **Static files are cache-busted per file.** The new `static_url()` template helper appends that file's own modification time. A single version number taken from `output.css` left changed JavaScript files cached in browsers.
- **Error pages:** the 500 page no longer extends the public layout, whose footer queries the database, so it renders even when the database is what failed. If the template itself fails, a plain-text response is returned. 403 and 429 now get styled, translated pages instead of Werkzeug's English defaults.
- **The calendar's canton filter shows canton names in the page's language.** They were hard-coded in German.
- **Clean-ups:**
  - `is_logged_in()` replaces four copies of `"user_id" in session`.
  - The genre pages' "back" redirect goes through `safe_redirect_target`.
  - `package.json` no longer carries a version, so `pyproject.toml` is the only version source and `bump_version.sh` no longer calls npm.
  - Removed dead code: the Babel import fallback, the `seed_genres` alias, the unused `venue_selection` form field, and 15 `data-*` attributes on event cards that no script read.
  - Imports inside admin and submission views moved to module level.
- **The URL alone decides a public page's language.**
  - The bare URLs (`/`, `/zuerich/`, `/help`, ...) are always German, matching their canonical and `x-default` tags. Before, they served whatever language the session or the browser asked for, so one URL could come back in four languages.
  - The language switcher links straight to `/fr/...`, `/it/...`, `/en/...` and the bare German URL. `/set-language/` is gone: it answers `410 Gone` to everyone, so harvested switcher URLs get no page. That also retires the same-origin check, the route's rate limit and the `Vary: Accept-Language` it all needed.
  - Backstage pages (admin, queue, submit, promoter) keep following the language of the last public page a logged-in user viewed. Anonymous visitors no longer get a session cookie for their language.
  - The weekly traffic report counts fetches of the old `/set-language/` URLs, now 410s, the same way it counted the refusals.
- **No more whole-page caching of HTML.** The calendar, help, label and archive pages are rendered per request (under 15 ms on the production data). The cached copies carried stale CSP nonces, kept yesterday's events until they expired, and needed the seasonal theme in their keys. The sitemap, `.ics` feeds and JSON endpoints stay cached, now keyed by date as well, so none of them shows past events after midnight.
- **The Content-Security-Policy is enforced.** It was Report-Only.
  - The 17 inline `onclick=`/`onsubmit=` handlers are gone. Delete confirmations and the venue link's copy button use `data-*` attributes handled by the new `static/js/site.js`; the event cards, the calendar's filter dialog and the queue's edit and reject buttons bind their listeners in the page's own script.
  - Browsers report violations to the new `/csp-report`, which writes them to the app log. `tests/test_csp.py` renders the public and backstage pages and fails on any inline handler or inline script without the nonce.
  - `CSP_ENFORCE = False` in `diytracker/services/security.py` switches back to Report-Only if a page breaks.
- **Fixed: a calendar page showing a flash message could be cached by a shared HTTP cache.** Rendering takes the message out of the session before the response headers are set, so the check never saw it and the page went out as `public, max-age=300`.
- **The README explains the project; the developer documentation moved to `docs/`.** The README is now for visitors: what diytracker is and why, what's on the site, how bands, crews and venues take part, and a short "How it works" with a diagram of how shows get in. Setup, migrations, translations, ingest, scrapers, genres and tags, architecture and operations moved unchanged into `docs/development.md`, `docs/ingest.md`, `docs/scrapers.md`, `docs/genres-and-tags.md`, `docs/architecture.md` and `docs/operations.md`, indexed in `docs/README.md`. New badges: site online/offline (via `/status`), production deploy status, the Python version read from `pyproject.toml` (replaces a hand-typed one) and the site's languages.
- **CI: Codecov replaced, Python 3.10 tested, automatic deploys.**
  - Coverage no longer goes to Codecov. [python-coverage-comment-action](https://github.com/py-cov-action/python-coverage-comment-action) posts a coverage comment on each PR (with coverage of the changed lines) and keeps the data and the README badge in a `python-coverage-comment-action-data` branch of this repository. No account or token needed. Fork PRs get their comment from the new `coverage-comment.yml` workflow. Coverage now measures branches too (`branch = true`), and `relative_files = true` is required by the action.
  - Tests run on Python 3.10, the oldest version `requires-python` allows, and on 3.14. Until now they ran on one version, whichever uv picked. On 3.10 one test module failed to import straight away: `tests/test_human_traffic.py` used `datetime.UTC`, which is new in 3.11. It now uses `timezone.utc`. The app code was already 3.10-compatible.
  - New `deploy` job: once test, lint, i18n and tailwind pass on `main`, it deploys that exact commit over SSH. The key only works with the forced command `deploy/ci_deploy.sh`, which accepts a commit SHA and nothing else. It stays off until the repository variable `AUTO_DEPLOY` is `true`; for setup, see "Automatic deploy from CI" in `deploy/README.md`.
  - `deploy/deploy.sh` takes an optional commit SHA. It fast-forwards to that commit, refuses one that isn't on `main`, and treats an older commit as a no-op instead of a rollback. Before migrating, it now always backs the database up to `instance/backups/` and keeps the 5 newest backups.
  - Hardening: all actions are pinned to commit SHAs (Dependabot keeps them current); permissions are granted per job and default to none; only the formatting job keeps the checkout's push credentials; every job has a timeout; and a new job runs actionlint and zizmor on the workflows. The repeated uv setup is now a local composite action (`.github/actions/setup-python-env`). Dependabot waits 7 days before proposing a new release and also groups action updates. Runs on `main` are no longer cancelled by a newer push, so a deploy can't be stopped part-way.
- **Server-side (required):**
  - Install log rotation once: `sudo install -m 644 deploy/logrotate-diytracker /etc/logrotate.d/diytracker`, and check that `/etc/logrotate.d/nginx` keeps nginx's access logs between 30 and 90 days (see "Log rotation" in `deploy/README.md`).
  - The services change needs nothing on the server, and nothing in diytracker-admin: the admin tool vendors the models and doesn't import these services. Its vendor sync check passes against this change.
  - **Back up the database before the deploy with migration 0004.** `deploy/deploy.sh` runs it (`flask db upgrade`). It rewrites how genres are stored, and like every migration here it can't be undone; the backup is the way back.
  - After deploying the CSP change, click through the site once with the browser's developer tools open, then check `journalctl -u diytracker --since today | grep csp-report` is empty (see "Security headers" in `deploy/README.md`).
  - **For the deploy with the translation change, pull by hand first.** The running `deploy.sh` is the old, unwrapped one, and its own `git pull` would rewrite it mid-run. Then the new script compiles the catalogs itself:
    ```bash
    cd /home/diytrackeruser/diytracker && git pull --ff-only && deploy/deploy.sh
    ```
  - Install and enable the job timers once, or nothing gets scraped. See "Background jobs" in `deploy/README.md`:
    ```bash
    sudo cp deploy/diytracker-job@.service deploy/diytracker-job@*.timer /etc/systemd/system/
    sudo systemctl daemon-reload
    sudo systemctl enable --now diytracker-job@scrape.timer diytracker-job@stats.timer diytracker-job@suspect-report.timer
    ```
  - Reinstall the sudoers rule. It now also allows `stop`/`start` (which `scripts/recover_db.sh` needs) and starting a job by hand. `deploy/security_audit.sh` no longer reports these rules:
    ```bash
    sudo install -m 440 deploy/sudoers-diytracker /etc/sudoers.d/diytracker && sudo visudo -c
    ```
  - **The database changes (migrations 0001–0003).** This time the migrated file was prepared from a copy and is put in place by hand. Follow "Replacing the database file" in `deploy/README.md`; afterwards `flask db current` prints `0003_switzerland_only`. Two flyer files of the removed events can be deleted from `static/uploads/`. From now on, `deploy/deploy.sh` applies migrations itself.

## [0.72.1] - 2026-12-07

- **Genre management now lives on a single page, `/genres` (the "Genres" link).** The separate "Genre Tree", per-parent and unassigned pages from 0.72.0 are folded into it. The page shows every parent genre in calendar order, and each one opens to list the genres filed under it, with their upcoming-event counts. "Other" comes last and holds the genres without a parent.
  - **Everyone logged in** can still add a genre and delete the ones they added, as before. Genres they add arrive unassigned.
  - **Admins** get the tree controls inline: reorder, rename and delete parents, move genres between parents, and add a parent genre. When adding a genre, admins can pick its parent straight away. The "Other" section is the temporary bulk-assign form for unassigned genres and for genres on upcoming events that aren't in the catalog.
  - **Old addresses redirect.** `/admin/genres`, `/admin/genres/<slug>` and `/admin/genres/unassigned` redirect to the matching section of `/genres`, and the "Genre Tree" nav link is gone.
- **Deleting a genre that had a parent now reclassifies its events straight away.**
- **Server-side:** no schema change and no new configuration; a normal git pull and restart.

## [0.72.0] - 2026-12-07

- **Genres are managed from the admin now.** A new "Genre Tree" page at `/admin/genres` lists the parent genres, which are the calendar filter tags and the `/genre/<slug>/` landing pages, in their display order. From that page an admin can:
  - add, rename and delete parent genres, and move them up or down
  - open a parent to see the catalog genres filed under it
  - move a catalog genre to another parent, or add a new one under it

  Every change applies to existing events straight away: each event's parent genres are recomputed, so the calendar filter, landing pages, footer, ICS feeds and weekly image follow at once. Events' "last updated" time doesn't change.
  - **Renaming** a parent moves its landing-page texts to the new address, and the old address returns a 301 to the new one.
  - **Deleting** a parent leaves its genres without a parent. They count as "Other" until they are reassigned.
- **A temporary page at `/admin/genres/unassigned` handles the backlog.** It lists the catalog genres that have no parent yet, which includes everything added by hand before this release. It also lists the genres on upcoming events that aren't in the catalog. Pick a parent for each and save once. Genres that users add on `/genres` also land on this page. It will be removed once production has no unassigned genres left.
- **The taxonomy lives in the database instead of the code.** Parent genres are a new `parent_genre` table, and `genre.parent_id` files each catalog genre under one of them. The specific subgenres the old hardcoded map knew about (Black Metal, Death Metal, Grunge, Soul, Djent, …) are now catalog rows, so they also appear in the event form's picker.
  - Matching ignores case and punctuation, so "hip-hop", "Hip Hop" and "HipHop" all count as the same genre.
  - The startup seed now runs only on an empty parent table, so genres deleted in the admin no longer reappear on the next restart.
- **Scraped genres are normalized for every source.** Before this release only konzibot's were. A short list of true spelling variants (`dnb` → Drum & Bass, `crust` → Crustpunk, …) now lives in `services/ingest_genres.py`. Every token that matches a catalog genre takes the catalog's spelling.
- **Server-side: schema change, run the one-shot script before restarting.** Stop the app, take a database backup, and preview the result with `uv run python scripts/migrate_genre_taxonomy.py --dry-run`, which works on a copy. Then run the script without `--dry-run`, start the app, and assign the listed orphans on `/admin/genres/unassigned`. Delete the script afterwards. Starting this release without running the script fails, because the app reads `genre.parent_id` at startup.

## [0.71.0] - 2026-12-03

- **The public pages get a Christmas look from 1 December to 6 January.** Paper-white flecks of snow fall over the dark header (the banner, or the hero on canton, genre, label and search pages), a string of red, green and white fairy lights hangs from the torn edge under it, and the blue second ink of the mis-registered headings turns fir green, so they print red and green. The theme switches on and off by itself each year, going by the Swiss local date, so nothing has to be deployed or reverted in January. The admin and promoter pages are never decorated. With reduced motion turned on, the snow stays still and the lights don't twinkle. The nav sits exactly where it does the rest of the year. The theme is part of the page-cache key, so a cached decorated page can't outlive the season by up to an hour.
- **Server-side:** no schema change and no new configuration; a normal git pull and restart.

## [0.70.1] - 2026-11-05

- **The admin pages carry less text.** The long note under the Traffic panel explaining how people are told apart from bots is gone, along with the "refreshes every 15 min" suffix next to "Last updated", the panel's "Traffic" heading and the "Drop us a line" remark in the scrape footer. The small label above each page title, which only repeated what the title and navigation already said ("Admin console", "Scraped event approval", "Possible duplicate", "Help us grow"), is gone too, as is the paragraph at the top of `/admin/scrape-suspects`. Nothing about how the numbers are counted has changed: the panel still leaves out bots, hits still means page views, and someone who opens a single page with no referrer still isn't counted. The explanation of those rules is now only in the 0.70.0 entry below.
- **Server-side:** no schema change and no new configuration; a normal git pull and restart.

## [0.70.0] - 2026-11-05

- **The Traffic panel on `/admin` now counts people instead of mostly bots.** Its numbers came from GoAccess's `--ignore-crawlers`, which only removes clients that admit to being crawlers. Since July most automated traffic has presented an ordinary browser user agent from a rotating proxy pool, so every request it made counted as a hit, and each new IP as a visitor. Visitors and hits are now counted in Python from the same nginx logs, and a client (one IP and browser per Swiss calendar day) must show evidence of being a person: a recent browser version, HTTP/2, a real public page, and either a referrer from another site or actual browsing across two or more pages. Clients that look like crawlers or scanners, and anyone who has used the admin or queue pages, are left out.
- **Hits now means page views.** They used to include every request in the log, such as feeds, redirects and scanner 404s. They now count only public pages viewed by those visitors. The panel says so in a short note, and the note also explains the known undercount: someone who opens a single page with no referrer can't be told from a bot, so the real numbers are somewhat higher. Days are now Swiss calendar days instead of the UTC days stamped in the log.
- **Expect a sharp drop on the panel.** This is the bots leaving rather than visitors leaving, and comparisons with the previous 30 days are recalculated under the new rules, so they stay like for like. The recount covers the 60 days the panel always read. The GoAccess report at `/admin/analytics` and the view counts on `/admin/statistics` are unchanged and still use their older, looser bot filtering, so their numbers will run higher than the panel's.
- **Server-side:** no schema change and no new configuration; a normal git pull and restart. The panel fills with the new numbers on the scheduler's first pass after the restart. GoAccess is now only needed for the `/admin/analytics` report.

## [0.69.0] - 2026-11-04
- **A duplicate now flags both copies, not just the one that arrived second.**
- **Shows that are over now leave the queue whether or not they were flagged.**

## [0.68.0] - 2026-10-21
- **A weekly report of suspicious traffic now goes to info@diytracker.ch.**

## [0.67.0] - 2026-10-21
- **The language switcher no longer serves pages to a scraper that fetches its links cold.**

## [0.66.0] - 2026-10-21
- **The duplicate review queue now clears out shows that have already happened.**

## [0.65.0] - 2026-09-24
- **The statistics page now shows which pages people actually visit.**

## [0.64.0] - 2026-09-07
- **A repeated `/submit` was a 500.**
- **Editing an event left its dedup hash describing the event it used to be.**
- **Approving a scraped festival threw its span away.**
- **Two more staged fields were being dropped at the same point.**
- …and smaller fixes.

## [0.63.0] - 2026-09-05
- **Approving a queue entry no longer mints a venue that already exists.**
- **The duplicate check now runs on every source, not just konzibot.**
- **A collision with something already published now stops the approval.**
- **The matcher is not the last word any more: the approval now shows the whole night.**

## [0.62.0] - 2026-09-03
- **The admin tool has moved to its own repository, [diytracker-admin](https://github.com/lucaggett/diytracker-admin).**

## [0.61.0] - 2026-08-31
- **The queue's duplicate page asked admins to judge a collision they could not see.**

## [0.60.0] - 2026-08-30
- **Venue edits were the one write path that never invalidated the page cache.**
- **A festival that had started but not finished was upcoming on some pages and past on others.**

## [0.59.0] - 2026-08-05
- The scraper reads seventeen venues directly now, not just metalgigs and petzi.
- Sources are declared rather than hardcoded.
- Where a venue publishes something machine-readable, that is what gets read.
- Reading a feed is not the same as reading it correctly, and two bugs here would have been invisible.
- …and smaller fixes.

## [0.58.0] - 2026-07-29
- The site explains itself now.
- A public `/help` page carries the long version, split into sections with stable anchors.
- The help text follows the legal documents' pattern rather than the translation catalogs.

## [0.57.1] - 2026-07-29
- `/set-language/` stopped being a crawl trap.
- The route also has a limit now.
- New `diytracker/services/abuse.py` rejects clients that have no business browsing the site at all.

## [0.57.0] - 2026-07-26
- Every list screen in the admin TUI can be filtered.
- Venues are no longer reachable only through dedup.
- New **Ops** screen for the two things that otherwise need a second terminal.
- Traffic auditing answers three questions it couldn't before.
- …and smaller fixes.

## [0.56.0] - 2026-07-26
- The promoter dashboard shows a per-event trend, not just totals.
- A new **"In review — likely yours"** panel on the dashboard lists pending scrape-queue entries whose title, line-up or organizer fuzzily matches one of the…
- Promoters get an email when an admin edits an event carrying their label.

## [0.55.0] - 2026-07-26
- The scrape queue has a real rejection state.
- Queue moderation got the bulk of its missing ergonomics.
- Duplicate triage no longer requires the terminal.

## [0.54.0] - 2026-07-26
- Labels have a public profile beyond name, logo and plain-text description.
- The label description is linkified on the public page.
- Logos can be removed, not just replaced.
- Under the hood, flyer/logo upload handling now guards on `FileStorage`.

## [0.53.0] - 2026-07-26
- The promoter claim page is no longer a flat dump of every unlabelled event.
- Claimed events can be released again.

## [0.52.0] - 2026-07-26
- Moderation and promoter actions are now recorded in an audit trail.
- The approve log entry also fixes a quiet attribution loss.
- The admin TUI gained an **Audit log** screen.

## [0.51.1] - 2026-07-26
- The submit form no longer offers other promoters' labels.

## [0.51.0] - 2026-07-24
- Possible-duplicate queue entries are now kept out of the web approval queue entirely and reviewed in their own admin-TUI screen.
- A one-shot `scripts/scan_queue_duplicates.py` backfills the flag across the existing queue.

## [0.50.1] - 2026-07-23
- Festivals now appear on every day they run.

## [0.50.0] - 2026-07-23
- The admin TUI has a Labels screen.

## [0.49.0] - 2026-07-23
- Admins no longer share one promoter view.

## [0.48.0] - 2026-07-23
- Events pushed by konzibot now get a much stricter duplicate check before they reach the queue.
- The same konzibot path also stops trusting konzibot's spelling of things.

## [0.47.1] - 2026-07-22
- The shared event-cards partial no longer walks the calendar.
- Canton, genre and label pages had their `<title>` and `<meta name="description">` written out by hand in the template and then written out a second time in…
- The admin event list measured "upcoming" against the wrong clock.

## [0.47.0] - 2026-07-22
- The search box moved out of the public nav and into the calendar's filter modal, where it sits above the tag filters.

## [0.46.0] - 2026-07-22
- Events can now be put into a calendar app.
- The site has a search box.
- `scripts/i18n_populate.py` now compiles each catalog to its `.mo`.

## [0.45.0] - 2026-07-22
- **fail2ban was not running on the production box, and the diytracker jail had never been installed at all.**

## [0.44.0] - 2026-07-21
- SQLite now enforces foreign keys.
- The admin TUI gained a Traffic screen.
- The Traffic screen gained a third view.
- Rows in the Traffic screen's Events view are now selectable, like IPs in the Users view already were.
- …and smaller fixes.

## [0.43.0] - 2026-07-21
- Translation pass across all four catalogs, with German treated as the base language.
- Canton landing pages no longer glue a hardcoded preposition onto a translated canton name.
- German source-copy fixes that had propagated into French and Italian.
- French now addresses the reader as *tu* throughout.
- …and smaller fixes.

## [0.42.1] - 2026-07-21
- Analytics no longer count `/admin` traffic.

## [0.42.0] - 2026-07-16
- `manage.py` and `manage_interactive.py` merged into one admin tool.
- The scripted CLI surface was deliberately reduced to what's documented and cron-able.
- Invite emails are trilingual.

## [0.41.0] - 2026-07-16
- New `/llms.txt`.
- Canton, genre and label landing pages now emit `CollectionPage`/`ItemList` JSON-LD.

## [0.40.0] - 2026-07-16
- Locale-prefixed URLs for all public pages.
- hreflang support.
- Admin-editable intro texts for canton and genre landing pages.
- Event page `<title>`.
- …and smaller fixes.

## [0.39.1] - 2026-07-16
- The "Events with missing venue" warning on the admin dashboard no longer lists past events with a dangling venue reference.

## [0.39.0] - 2026-07-16
- The genre list is now a database table.
- `/get_genres` now combines the genre table with genres in use on events.
- Translation catalogs re-extracted and re-populated for the management-page strings.

## [0.38.0] - 2026-07-16
- Added "Goregrind".
- New `/genres/submit` page.
- New `manage.py event genre-dedup` command.
- Translation catalogs re-extracted and re-populated for the new genre-submission strings.

## [0.37.0] - 2026-07-16
- Canton.
- On those three pages the site banner is replaced by a hero on the same dark zone.
- New `label.description` column.
- Translation catalogs back at 100%.

## [0.36.1] - 2026-07-16
- The admin statistics page is more minimal.

## [0.36.0] - 2026-07-16
- New `scripts/recover_db.sh`.

## [0.35.1] - 2026-07-15
- Hotfix.
- The admin dashboard now surfaces these events proactively.

## [0.35.0] - 2026-07-15
- Impressum and Datenschutzerklärung are live again.

## [0.34.0] - 2026-07-15
- Event JSON-LD is more complete for SEO.

## [0.33.0] - 2026-07-15
- `manage_interactive.py`, a menu-driven wrapper around `manage.py`.
- New `manage.py event dedup` command and backing `services/event_dedup.py`.

## [0.32.1] - 2026-07-15
- Hotfix.

## [0.32.0] - 2026-07-15
- Promoters can claim events already on the calendar.

## [0.31.0] - 2026-07-15
- Unified "backstage" layout for every logged-in tool page.
- Role-gated backstage nav.
- Shared form macros in `_partials/forms.html`.
- Admin URL cleanup.
- …and smaller fixes.

## [0.30.0] - 2026-07-15
- Promoter accounts and record labels.
- Public label pages at `/label/<slug>/`.
- Optional label on event submission.
- Promoter dashboard at `/promoter/`.
- …and smaller fixes.

## [0.29.0] - 2026-07-14
- Public event archive at `/archive/`.
- Per-event view counts, persisted.
- New admin statistics page at `/admin/statistics`.
- Translation catalogs are back at 100%.
- …and smaller fixes.

## [0.28.0] - 2026-07-13
- New `deploy/traffic_audit.sh`, a read-only companion to `security_audit.sh` for judging whether traffic growth is a real audience or bots.
- `traffic_audit.sh` follow-ups after running it against the real prod log.
- `/robots.txt` now bans Awario's brand-monitoring crawler.
- `manage.py` grew an admin toolkit beyond users/venues.

## [0.27.0] - 2026-07-12
- Genre landing pages, the follow-up deferred in 0.22.0.
- Internal links into the new pages.
- SEO copy pass over existing pages, keeping the non-corporate voice.

## [0.26.1] - 2026-07-12
- `manage.py venue dedup` catches more duplicate shapes found in the prod data.

## [0.26.0] - 2026-07-11
- Extracted a real event service.
- De-duplicated `submit_event.html`/`edit_event.html`.
- More template dedup.
- Small helper dedup.
- …and smaller fixes.

## [0.25.0] - 2026-07-11
- Restructured application startup around an app factory to make the codebase safer to change and easier to contribute to.
- Importing `diytracker/services/scrape_events.py`.
- Contributor onboarding.

## [0.24.1] - 2026-07-10
- Made `manage.py venue dedup` safe on databases that predate the SEO columns.

## [0.24.0] - 2026-07-10
- Replaced the city landing pages with canton landing pages.
- New footer slogan.

## [0.22.0] - 2026-07-10
- Big SEO pass, part 1.
- Every public page now has a `<link rel="canonical">`.
- New city landing pages at `/<city-slug>/`.
- Events can now be marked cancelled/postponed.
- …and smaller fixes.

## [0.21.2-4] - 2026-07-10
- Added inbound scraping detection.
- Made the scraper a much politer citizen, cutting its load on petzi.ch by ~99%.
- Fixed the map's X markers dwarfing the country on phones.
- Added one-command remote deploys.
- …and smaller fixes.

## [0.21.1] - 2026-07-09
- Added an i18n status check to CI.
- Fixed the 19 fuzzy-matched translations per locale that the new check flagged.
- Removed the map's always-visible gesture note in the corner.

## [0.21.0] - 2026-07-09
- Replaced the map's "Show all venues" button with a fixed-size toggle switch.
- Compacted the expanded event cards on the calendar.
- The map no longer traps page scrolling.

## [0.20.0]
- The calendar's canton filter now always lists all 26 cantons with their upcoming-event count in brackets.
- Reworked the map's hand-drawn X markers again.

## [0.19.2] - 2026-07-03
- CI now auto-formats with `ruff format` and pushes the fix back to the branch.
- Added test coverage reporting.
- Added CI/coverage/Python-version/last-commit badges to the README.

## [0.19.1] - 2026-07-03
- Redrawn the map's X markers as hand-drawn pen strokes.

## [0.19.0] - 2026-07-03
- Added public venue pages at `/venues/<id>/`.
- The map now loads all venues.
- Map popups now link to the venue's page, and venues without upcoming shows say so in the popup instead of showing a count.

## [0.18.0] - 2026-07-03
- Reworked the map page into a "cutout" of Switzerland.
- Made the map page more mobile-friendly.

## [0.17.0] - 2026-07-03
- The venue map now only shows venues with events in the next three months.
- Restyled the map to match the xerox-zine look.

## [0.16.0] - 2026-07-03
- Added a public venue map at `/map`.
- Added `scripts/geocode_venues.py`.

## [0.15.0] - 2026-07-02
- Added `manage.py venue dedup` to merge duplicate venues.

## [0.14.1] - 2026-07-02
- Added a share button to event cards.
- Public pages now carry OpenGraph/Twitter meta tags, so shared links render a preview card in WhatsApp and other messengers.

## [0.14.0] - 2026-07-02
- Restructured the repo.
- Added `diytracker/paths.py` as the single source of truth for repo-anchored paths.
- Removed the eight already-applied migration scripts.
- Removed dead content globs from `tailwind.config.js`.

## [0.13.1] - 2026-07-02
`0a075f4..4e0f461`
- Synced `uv.lock` after the cleanup refactor.
- Updated README and scrubbed identifying information from public-facing documents.

## [0.13.0] - 2026-07-02
`31897eb..464638b`
- Big cleanup refactor.
- Bumped Tailwind and Node versions.

## [0.12.1] - 2026-07-02
`cf8bc33..eb330f6`
- Merged the unified-ingest feature branch and a dependabot PR into `main`.

## [0.12.0] - 2026-07-02
`0805c1b..bfef5ec`
- Added a unified multi-source event ingest system.
- Flyers carried through queue approval onto the final `Event`.
- Added an `eventbot` importer/forwarder and an ingest-focused test suite and docs.
- Formatting pass.

## [0.11.1] - 2026-07-02
`630e3e9..d8c9a0e`
- Added deployment extras and a security audit script.
- Archived migration scripts already run against production.
- Fixed the package.json version number.

## [0.11.0] - 2026-07-01
`d20e12e`
- Security and correctness fixes from a full code review.

## [0.10.0] - 2026-06-29
`f498a97..719f972`
- Switched environment management from pip/requirements.txt to `uv`.
- Added an environment/user management admin interface.
- Added the project's first automated test suite.

## [0.9.2] - 2026-05-28 to 2026-06-02
`2e05574..4a9ffd5`
- Added "gabber" to the genre list.
- Added a README project overview.

## [0.9.1] - 2026-05-16
`eea271c..e962183`
- Added account-request info to the login page, a delete button, and admin event sorting by date.
- Fixed flash-message placeholder rendering.

## [0.9.0] - 2026-05-06 to 2026-05-08
`ca8b54e..76a851d`
- Performance pass.
- Added visit analytics with crawler filtering.
- Visual refresh.
- General cleanup and refactor of the codebase.

## [0.8.1] - 2026-04-29
`75c6e4f..fa368f5`
- Added card animations and moved the language selector to the footer.

## [0.8.0] - 2026-04-21 to 2026-04-23
`7319396..30f2579`
- Full frontend rewrite.
- Complete internationalization.
- Venue editing in the admin interface, venue accessibility info, and a traffic-report view.

## [0.7.0] - 2026-04-01 to 2026-04-09
`bbab306..2baa973`
- Added a Canva-ready image export with a black background layer.
- Desktop UI rework and further queue-management improvements.
- Replaced manually-triggered scraping with a background job, tightened to run every hour.

## [0.6.0] - 2026-03-17
`553e82c..398103c`
- Admin utility features and general file cleanup.
- Event deduplication to prevent redundant scraping.
- Added weekly calendar export.

## [0.5.0] - 2026-03-12 to 2026-03-13
`6fa80f1..6822102`
- Reworked the review queue.
- Replaced magic-string auth with real login/cookie sessions, plus self-service password reset.
- Mobile frontend improvements and canton name parsing/normalization.

## [0.4.0] - 2025-11-03
`91ec07b..f7732c9`
- Added automated event scraping.
- Updated the database schema to support scraped events.

## [0.3.1] - 2025-03-10
`9262ba9..80f1c74`
- Reworked submission handling and fixed the event-editing form and email links.

## [0.3.0] - 2024-09-30 to 2024-10-04
`e8ebe70..50cba9a`
- Reworked the submission form and split venues into their own table.
- Added favicon and SEO meta tags.

## [0.2.0] - 2024-09-22 to 2024-09-24
`629126d..c230ce4`
- Modals and extended database models.
- Full admin interface implementation.
- Mobile-friendly redesign with event filtering.
- Security improvements and better logging.

## [0.1.0] - 2024-09-08 to 2024-09-11
`91c0939..5b90b60`
- Initial Flask application scaffold with basic event listing and sorting.
