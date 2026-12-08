#!/usr/bin/env python
"""Extract translatable strings into translations/messages.pot.

Wraps pybabel so that underscore-prefixed directories (e.g. templates/_partials)
are scanned. Babel's default directory filter skips them.
"""

import os
import sys

from babel.messages.catalog import Catalog
from babel.messages.extract import DEFAULT_KEYWORDS, extract_from_dir
from babel.messages.frontend import parse_mapping_cfg
from babel.messages.pofile import read_po, write_po

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def keep_dir(path: str) -> bool:
    base = os.path.basename(path)
    if base.startswith("."):
        return False
    return base not in (
        "__pycache__",
        "node_modules",
        "venv",
        "instance",
        "static",
        "migrations",
        "logs",
        "uploads",
    )


def build_source_catalog() -> Catalog:
    """Extract every translatable string from the source tree.

    Shared with scripts/i18n_status.py so extraction and the coverage check
    can never disagree on what counts as a source string.
    """
    with open(os.path.join(ROOT, "babel.cfg")) as f:
        method_map, options_map = parse_mapping_cfg(f)
    keywords = dict(DEFAULT_KEYWORDS)
    keywords["_l"] = None
    catalog = Catalog(project="diytracker", version="0.1", charset="utf-8")
    for filename, lineno, message, comments, context in extract_from_dir(
        ROOT,
        method_map=method_map,
        options_map=options_map,
        keywords=keywords,
        directory_filter=keep_dir,
    ):
        rel = os.path.relpath(filename, ROOT).replace(os.sep, "/")
        catalog.add(
            message, None, [(rel, lineno)], auto_comments=comments, context=context
        )
    return catalog


def merge_into_catalogs(pot_path: str) -> None:
    """Merge the fresh .pot into every locale's .po.

    Nothing did this automatically, so the .po files drifted from the .pot and
    a string could sit untranslated for releases without showing up anywhere.
    Fuzzy matching stays off on purpose: it guesses a translation from a
    similarly-spelled msgid, and once the #, fuzzy flag is dropped the wrong
    string is indistinguishable from a real one (it is how the footer's
    "Privacy" link came to render as "Price").
    """
    with open(pot_path, "rb") as f:
        template = read_po(f)
    for lang in sorted(os.listdir(os.path.join(ROOT, "translations"))):
        po_path = os.path.join(ROOT, "translations", lang, "LC_MESSAGES", "messages.po")
        if not os.path.exists(po_path):
            continue
        with open(po_path, "rb") as f:
            catalog = read_po(f, locale=lang)
        catalog.update(template, no_fuzzy_matching=True)
        with open(po_path, "wb") as f:
            write_po(f, catalog)
        print(f"  merged into {lang}")


def main() -> int:
    catalog = build_source_catalog()
    out = os.path.join(ROOT, "translations", "messages.pot")
    with open(out, "wb") as f:
        write_po(f, catalog)
    print(f"wrote {out} with {len(catalog)} messages")
    merge_into_catalogs(out)
    print(
        "next: translate the new entries (empty msgstr) in "
        "translations/{de,fr,it}/LC_MESSAGES/messages.po, check with "
        "scripts/i18n_status.py, and compile with "
        "`uv run pybabel compile -d translations -D messages`"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
