# Scrapers

## How they're organised

The scraping pipeline has two pieces:

| File | Role |
| --- | --- |
| `diytracker/services/scrape_events.py` | Pure scraping logic. One function per source that takes a URL and returns a dict. Also has helpers to discover URLs from each source's sitemap. Can be run standalone (`uv run python diytracker/services/scrape_events.py`) to dump everything to `instance/events.csv`. |
| `diytracker/services/scraper.py` | The runtime glue. Discovers new URLs, calls the per-source parsers, deduplicates against existing `Event.source_url` and `ScrapedEvent.url`, then writes new `ScrapedEvent` rows. Run by `flask scrape` (`diytracker/cli.py`), which a systemd timer starts every 6 hours. |

Scraped events live in their own table (`ScrapedEvent`). They aren't
shown to the public until an admin approves one in the event queue,
which copies its fields into a real `Event` row and sets
`approved_event_id` on the source.

## Venue sources

Aggregators are only half the picture: the DIY spaces the site exists for —
squats, autonomous centres, small bars — never appear on petzi. Those are
scraped per venue, and because there are dozens of sources rather than two,
they are declared rather than hardcoded:

| File | Role |
| --- | --- |
| `diytracker/services/venue_sources.py` | The registry. One `VenueSource` per venue: its key, the `VenueIdentity` copied from the `venue` table, the fetcher, the contact address and the language of the venue's site. Also `UNSCRAPED`, the venues deliberately left out and why. |
| `diytracker/services/venue_parsers.py` | The fetchers. Feed readers where a venue publishes iCal/RSS/CSV/JSON, listing-page parsers otherwise. |

Most venues are **listing sources**: `fetcher()` makes one request and returns
every row. Two venues (Gare de Lion, Valhalla) hide the date from their
listing, so they set `discover()` + `parser(url)` instead and go through the
same per-URL dedup as metalgigs and petzi.

Two rules that are easy to get wrong:

- **Don't set `url` unless the event has its own page.** `ScrapedEvent.url` is
  UNIQUE, so reusing the listing URL across a venue's rows makes all but the
  first vanish as duplicates. Set `source_id` instead — the
  `UniqueConstraint("source", "source_id")` is what dedups those.
- **Venue name/PLZ come from the registry, not the page.** They are the values
  already in the database, warts included, so ingest matches the existing venue
  instead of creating a near-duplicate beside it.

Adding a venue means one entry in the registry and one fetcher; `scraper.py`
picks it up with no change. [`venue_permission_emails.md`](venue_permission_emails.md) holds the drafts
for asking a venue whether scraping is okay.

## Scrapers built in the browser

Admins can build a scraper for a venue on `/admin/scrapers` without writing code
(ported from [BaseTracker](https://github.com/lucaggett/BaseTracker)): open the
venue's programme page, click an event, its title and its date, check the
preview, save. Saving turns a new scraper on. Try this first; write a parser
only for sites it can't read.

- If the site has schema.org data, iCal or RSS, the builder offers that.
- Details that stand only on an event's own page can be picked there; title and
  date have to be on the list. The scraper then opens the page of each new event.
- Each field has a blocklist. Events that contain one of its texts are dropped,
  ignoring case and accents. It works on new events only: what is already in
  the queue stays there.
- It can't read pages drawn by JavaScript, lists over several pages, dates in a
  month heading above the events, or repeating iCal events (first date only).
  A site whose loading screen only goes away with JavaScript (ISC) shows that
  screen; selectors can then still be typed by hand.
  Pictures are not taken over.

The code is in `diytracker/services/built_scrapers/`, the pages in
`diytracker/blueprints/scrapers.py`. Fetching refuses addresses that are not on
the public internet, because the address is typed in. The fetched page is shown
without its scripts in a sandboxed frame. Events get the source `web-<venue>`.

Coded sources, metalgigs and petzi included, have a blocklist too: the link next
to their switch. It looks at title, performers, genre, description, venue, city
and organizer. Changing it has dropped events judged again at the next scrape.

`/admin/scrapers` also lists the coded sources. The `scraper` table holds the
switch and the outcome of the last run for both kinds; a coded source without a
row is on. If a venue has one of each, switch one off.

## Adding a new scraper

1. **Write a parser in `diytracker/services/scrape_events.py`.** It should take an
   event URL and return a dict using the same keys as the existing
   parsers (`source`, `url`, `title`, `performers`, `styles`,
   `description`, `start_date`, `end_date`, `doors_open`,
   `start_time`, `venue_name`, `street_address`, `city`, `region`,
   `postal_code`, `ticket_price`, `ticket_currency`, `ticket_url`,
   `organizer`, `event_status`). Dates as `YYYY-MM-DD`, times as
   `HH:MM`. Use `fetch_url()` for HTTP; it handles user-agent
   rotation, jittered delays, and 403/429 backoff. Use
   `resolve_canton(region, city)` to normalise the Swiss canton.

2. **Write a URL discovery function.** If the source has a sitemap
   you can reuse `get_sitemap_event_urls(sitemap_url, pattern)`;
   otherwise write a one-off helper (see `get_petzi_event_urls` for
   the pattern).

3. **Wire it into `diytracker/services/scraper.py`'s `_scrape_and_import`.** Import
   your new functions where the existing ones are imported, collect
   the URLs, and add a tuple to the `all_urls` list:

   ```python
   ('mysource', url, parse_mysource_event) for url in mysource_urls if url not in known_urls
   ```

   The dedup / cleanup / DB insert below the list is source-agnostic
   and will pick it up automatically. If your source needs special
   filtering (see the petzi `'concert'` filter), add it next to the
   existing one.

4. **(Optional) extend the standalone runner** in `main()` of
   `diytracker/services/scrape_events.py` if you want
   `python diytracker/services/scrape_events.py` to also include the
   new source.

No schema changes are needed; new rows show up in the admin event queue on
the next scrape tick. Add an aggregator's key to `AGGREGATORS` in
`diytracker/blueprints/scrapers.py` so it is listed there, and check
`switched_off` before reading it.

## Auto-approval

`diytracker/services/auto_approval.py` decides which queue entries could be
published without a person. The aim is small, independent shows. An entry
qualifies only if all of this holds; everything else stays in the queue:

- nothing about it is on the blocklist (bands, venues, organizers);
- it has a date, venue and genre, isn't cancelled, and isn't a possible
  duplicate;
- every band has been checked: it played a show on the calendar, or an admin
  ticked it on `/admin/auto-approval`. Parts of a line-up that can't be read
  count as unchecked;
- past decisions on its genres and its venue lean towards yes;
- at least one band is local. At large houses and promoters (the list on the
  same page, plus venues for 600 people or more) at least half are.

An entry that fits except for unchecked bands is flagged in the queue with
their names. It is never published automatically, in any mode.

`AUTO_APPROVE` in `.env` sets what happens: `trial` (default) only marks the
entries in the queue, `on` publishes them after each scrape, `off` computes
nothing. While it runs, every decision an admin takes is stored beside what the
rule would have said (`scraped_event.auto_verdict`); the page adds it up.

The blocklist covers any kind of problem with a band, venue or organizer. It
lives in the database only. Never put names in the code or the docs: the
repository is public.
