"""Seasonal decoration for the public pages.

`seasonal_theme()` names the theme that is active today, or None. Templates
read it (injected by a context processor in diytracker/app.py) to add a
`theme-<name>` class to <body> and the extra header decoration; the styling
itself lives in static/css/styles.css under that class.

The window is a calendar range, so the theme switches itself on and off each
year without a deploy. It uses the local Swiss date, like the event calendar,
not UTC. Rendered pages are cached, so the public cache keys include the theme
(blueprints/public.py) to keep a decorated page from outliving its window.
"""

from datetime import date, datetime

# Advent to Epiphany (Dreikönigstag), inclusive at both ends.
CHRISTMAS_START = (12, 1)
CHRISTMAS_END = (1, 6)


def seasonal_theme(today: date | None = None) -> str | None:
    """'christmas' between 1 Dec and 6 Jan inclusive, else None."""
    today = today or datetime.now().date()
    md = (today.month, today.day)
    if md >= CHRISTMAS_START or md <= CHRISTMAS_END:
        return "christmas"
    return None
