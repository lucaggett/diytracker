# Ingest

Events reach the site from three kinds of sources, all funnelling
through `diytracker/services/ingest.py` into the `ScrapedEvent` staging queue,
where an admin approves them into real `Event` rows:

1. User submissions (`/submit`), the only path that creates `Event`
   rows directly without going through the queue.
2. Built-in scrapers (metalgigs, petzi; see [scrapers.md](scrapers.md)).
3. External pushers via `POST /api/ingest`, e.g. the Signal flyer bot
   ("eventbot") running on another machine.

`ingest_event()` owns validation (title and a `YYYY-MM-DD` start date
are required), normalisation (canton, genre tokens, ticket URLs),
dedup (by canonical `url`, or by `(source, source_id)` for sources
without URLs) and flyer storage: a pushed image is validated, resized
and stored exactly like a user-uploaded flyer, shows up as a thumbnail
in the approval queue, and is carried onto the `Event` when approved.

That URL-level dedup only catches the *same link* arriving twice, so
`services/ingest_dedup.py` runs a second, fuzzier pass on every source:
same date plus a normalised match on city, venue or title against both
the live calendar and the rest of the queue. A **strong** match (same
title, or same venue *and* city) sets `needs_review` on the new row and
on any staged row it collides with, which pulls both out of `/queue` and
onto `/queue/duplicates` for triage; a **weak**
one (the same night in the same town, nothing more — usually two
unrelated bands) only records `review_reason`, and the row stays in the
queue behind an inline notice. `scripts/scan_queue_duplicates.py`
re-derives both across the existing backlog and is safe to re-run.

Pending rows whose show is over, flagged or not, are rejected with the
reason `past` when `/queue` or `/queue/duplicates` loads
(`queue_review.purge_past`). Queue rows are never deleted: the row is what
stops the same URL or `(source, source_id)` being staged again.

Approving is gated by the same two ideas. The venue is resolved with
`services/venue.resolve_existing_venue`, which reuses an existing venue
when the normalised name and city match and the PLZs don't contradict
(scraped rows routinely carry no PLZ, and demanding an exact
`(name, city, plz)` tuple is what used to mint a second venue for
every one of them); anything merely *similar* stops the approval and
asks. Then the duplicate matcher re-runs against the final values, and
a strong collision has to be confirmed explicitly. Both checks run
before anything is written, and the override is recorded in the audit
log.

## Push API

`POST /api/ingest` authenticates with `Authorization: Bearer
<INGEST_TOKEN>` (set `INGEST_TOKEN` in `.env`; if unset, the endpoint
is disabled and returns 503). Two body shapes:

```bash
# JSON only
curl -X POST https://diytracker.ch/api/ingest \
  -H "Authorization: Bearer $INGEST_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"source":"eventbot","source_id":"abc123","title":"Grind Night",
       "start_date":"2026-08-01","venue_name":"Ebrietas","city":"Zürich"}'

# multipart: event JSON + flyer image (png/jpg/gif)
curl -X POST https://diytracker.ch/api/ingest \
  -H "Authorization: Bearer $INGEST_TOKEN" \
  -F 'event={"source":"eventbot","source_id":"abc123","title":"Grind Night","start_date":"2026-08-01"}' \
  -F 'flyer=@flyer.jpg'
```

The full payload key list is documented in `diytracker/services/ingest.py`.
Responses: `201` created, `200` duplicate (idempotent, so safe to mark
delivered), `422` invalid, `401` bad token. Pushers should treat 200
and 201 as success and 422 as a permanent rejection.

## The Signal eventbot

The eventbot runs on a separate machine, where it
watches a Signal flyer group and keeps a source-agnostic store of
parsed events plus the original flyer images. Two scripts connect it:

- `scripts/eventbot_forwarder.py` runs on the eventbot box via cron
  and POSTs each new record (content + flyer) to `/api/ingest` once,
  tracking delivery in a state file. It uses only the stdlib, so you
  can just copy it over.
- `scripts/import_eventbot.py` is a one-shot local backfill from an
  rsync'd copy of the store (see its docstring).
