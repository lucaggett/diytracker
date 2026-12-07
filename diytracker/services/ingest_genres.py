"""Normalise scraped genre strings onto the catalog's genre names.

Scrapers and pushers send genres in whatever spelling their source uses.
Before a scraped event reaches the queue, its styles are mapped onto the
Genre catalog: noise descriptors (concert, club, …) are dropped, the
aliases below are resolved, and every token that matches a catalog genre
case- and punctuation-insensitively takes the catalog's spelling
("hip-hop" → "Hip Hop", "drum and bass" → "Drum & Bass").

Only true spelling variants belong here: anything that is a genre in its
own right should be a catalog row instead (add it under /admin/genres).
Unmatched tokens are kept verbatim; they resolve to "Other" and are listed
on the admin's unassigned-genres page.
"""

from diytracker.services.genre_catalog import canonicalize_genre_string, loose_key
from diytracker.utils import clean_genre_tokens

# loose_key(variant) -> catalog genre name. Variants that loose_key() already
# folds onto a catalog name ("post punk" → "Post-punk") need no entry.
GENRE_ALIASES = {
    loose_key(variant): canonical
    for variant, canonical in [
        ("crust", "Crustpunk"),
        ("rock and roll", "Rock'n'Roll"),
        ("dnb", "Drum & Bass"),
        ("d&b", "Drum & Bass"),
        ("songwriter", "Singer-Songwriter"),
        ("songwriting", "Singer-Songwriter"),
    ]
}


def normalize_scraped_genres(raw):
    """The comma-joined catalog spelling of a scraped genre string."""
    tokens = [
        GENRE_ALIASES.get(loose_key(token), token)
        for token in clean_genre_tokens(raw or "")
    ]
    return canonicalize_genre_string(", ".join(tokens))
