# Genres and tags

Events have two kinds of labels, both managed on `/genres`. Both are linked
through join tables that keep the order the labels were given in.

**Genres** (`services/genre_catalog.py`; tables `genre`, `parent_genre`,
`event_genre`) form a two-level taxonomy. Each catalog genre ("Black Metal")
can be filed under a parent genre ("Metal"). The parent genres are the
calendar's genre filter and the `/genre/<slug>/` landing pages. A genre
without a parent counts as "Other". Text from any source (the form's
picker, scraped styles, the push API) becomes genres in one function,
`resolve_genres()`. It matches the catalog loosely ("hip-hop" is "Hip Hop")
and applies spelling aliases. A name it doesn't know becomes an *unlisted*
genre: the event keeps it, but the picker doesn't offer it until an admin
files it under a parent or merges it into another genre. Admins manage the
tree (add, rename, reorder and delete parents, move genres). A genre that
events still use can't be deleted, only merged.

**Tags** (`services/tags.py`; tables `tag`, `event_tag`) describe an event
beyond its music: "all ages", "benefit", "free entry". They have no
hierarchy and no unlisted state. A name typed into the form's tag picker
that isn't a tag yet becomes one when the form is saved, and is offered to
everyone from then on. Names match case-insensitively. `,` and `;` separate
tags, so they can't be part of a name. Tags show on the calendar's event
cards and the event page, and fill the calendar filter's "Tags" category.
Scraped and pushed events arrive without tags.

Who can do what:

| | Genres | Tags |
|---|---|---|
| Pick on `/submit` / edit, type new ones | anyone logged in (new ones are unlisted) | anyone logged in |
| Add on `/genres` | anyone logged in | anyone logged in |
| Delete | creator or admin, only while unused | creator while unused; admin always (removes it from its events) |
| Rename, merge | admin (parents rename; genres merge) | admin |

The picker for both is `static/js/genre_picker.js` (`makeFreePicker`). Its
choices come from `/get_genres` (listed genres only) and `/get_tags`.
