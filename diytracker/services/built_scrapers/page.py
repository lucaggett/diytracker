"""Turning a foreign page into something safe to show and to pick from.

The builder shows str(clean(html)) in the browser, and extraction reads the
same clean(html), so a selector picked on one works on the other. html5lib
matters here: it builds the tree the way browsers do (it adds <tbody>, for one).
"""

from urllib.parse import urljoin

from bs4 import BeautifulSoup, Comment

_REMOVE = (
    "script, iframe, frame, frameset, object, embed, applet, template, portal, "
    "head noscript, meta[http-equiv], link:not([rel~=stylesheet])"
)
_URL_ATTRS = ("href", "src", "action", "formaction", "xlink:href", "data")


def clean(html):
    """The page as a tree without anything that runs or loads other pages."""
    soup = BeautifulSoup(html, "html5lib")
    for tag in soup.select(_REMOVE):
        tag.decompose()
    for tag in soup.select("noscript"):  # often holds the real <img>
        tag.unwrap()
    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()
    for tag in soup.find_all(True):
        for name in list(tag.attrs):
            value = str(tag.attrs[name]).strip().lower()
            if (
                name.lower().startswith("on")
                or name.lower() == "srcdoc"
                or (
                    name.lower() in _URL_ATTRS
                    and value.startswith(("javascript:", "vbscript:"))
                )
            ):
                del tag.attrs[name]
    return soup


def base_url(soup, url):
    base = soup.select_one("base[href]")
    return urljoin(url, base["href"]) if base else url


def looks_empty(soup):
    """True when the page has next to no text, as sites do that are drawn by
    JavaScript.
    """
    body = soup.body
    if body is None:
        return True
    words = " ".join(
        s for s in body.find_all(string=True) if s.parent.name != "style"
    ).split()
    return len(words) < 40


def render(html, url, script, nonce):
    """The page as shown in the builder, with our picker script added."""
    soup = clean(html)
    href = base_url(soup, url)
    for base in soup.select("base"):
        base.decompose()
    soup.head.insert(0, soup.new_tag("base", href=href))
    tag = soup.new_tag("script", nonce=nonce)
    tag.string = script
    soup.body.append(tag)
    return str(soup)
