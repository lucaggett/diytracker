"""Fetching web pages whose address was typed into the scraper builder.

The danger is the server being used to reach things only it can reach
(localhost, the hosting network). The address check therefore sits on the
connection itself: every redirect and every DNS answer passes through it, and
nothing is sent before it has passed.
"""

import ipaddress
import time
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import requests
from bs4.dammit import UnicodeDammit
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

MAX_BYTES = 8 * 1024 * 1024
MAX_SECONDS = 20  # one page
WAIT_SECONDS = 40  # everything while someone waits; gunicorn gives up after 60
USER_AGENT = "diytracker (+https://diytracker.ch)"


class FetchError(Exception):
    """Message is shown to the user."""


class _PrivateAddressError(Exception):
    pass


def is_public_address(address):
    ip = ipaddress.ip_address(address.split("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_global and not ip.is_multicast


class _PublicOnly:
    def _new_conn(self):
        sock = super()._new_conn()
        if not is_public_address(sock.getpeername()[0]):
            sock.close()
            raise _PrivateAddressError
        return sock


class _HTTPConnection(_PublicOnly, HTTPConnection):
    pass


class _HTTPSConnection(_PublicOnly, HTTPSConnection):
    pass


class _HTTPPool(HTTPConnectionPool):
    ConnectionCls = _HTTPConnection


class _HTTPSPool(HTTPSConnectionPool):
    ConnectionCls = _HTTPSConnection


class _PublicOnlyAdapter(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {
            "http": _HTTPPool,
            "https": _HTTPSPool,
        }


def open_session(seconds=WAIT_SECONDS):
    """A session whose requests together may take *seconds*."""
    session = requests.Session()
    session.deadline = time.monotonic() + seconds
    session.robots = {}  # site -> its rules, so a run asks each site once
    session.trust_env = False  # a proxy from the environment would bypass the check
    session.max_redirects = 5
    session.headers["User-Agent"] = USER_AGENT
    session.headers["Accept-Language"] = "de,fr;q=0.8,it;q=0.7,en;q=0.6"
    session.mount("http://", _PublicOnlyAdapter())
    session.mount("https://", _PublicOnlyAdapter())
    return session


def _get(session, url):
    now = time.monotonic()
    deadline = min(now + MAX_SECONDS, session.deadline)
    if deadline <= now:
        raise FetchError("The site is too slow.")
    try:
        with session.get(url, stream=True, timeout=min(10, deadline - now)) as response:
            body = bytearray()
            for chunk in response.iter_content(65536):
                body += chunk
                if len(body) > MAX_BYTES:
                    raise FetchError("The page is too large.")
                if time.monotonic() > deadline:
                    raise FetchError("The site is too slow.")
            return response, bytes(body)
    except _PrivateAddressError:
        raise FetchError("This address is not on the public internet.") from None
    except requests.RequestException, ValueError, OSError:
        raise FetchError("Could not reach the site.") from None


def _read_robots(session, site):
    try:
        response, body = _get(session, f"{site}/robots.txt")
    except FetchError:
        return None  # no answer is no rule; the page itself reports the real problem
    if response.status_code != 200:
        return None
    rules = RobotFileParser()
    rules.parse(body.decode("utf-8", "replace").splitlines())
    return rules


def _check_robots(session, url):
    parts = urlsplit(url)
    site = f"{parts.scheme}://{parts.netloc}"
    if site not in session.robots:
        session.robots[site] = _read_robots(session, site)
    rules = session.robots[site]
    if rules and not rules.can_fetch("diytracker", url):
        raise FetchError("The site's robots.txt does not allow reading this page.")


def fetch_text(url, session=None):
    """(text, final URL) of a page or feed. Raises FetchError. Pass a *session*
    from open_session() to read several pages.
    """
    if session is None:
        with open_session() as own:
            return fetch_text(url, own)
    if urlsplit(url).scheme not in ("http", "https"):
        raise FetchError("Only http:// and https:// addresses work.")
    _check_robots(session, url)
    response, body = _get(session, url)
    if response.status_code != 200:
        raise FetchError(f"The site answered with error {response.status_code}.")
    # requests assumes Latin-1 when the header names no charset; look inside.
    declared = "charset" in response.headers.get("Content-Type", "").lower()
    known = [response.encoding] if declared and response.encoding else []
    text = UnicodeDammit(body, known, is_html=True).unicode_markup
    if text is None:
        raise FetchError("This is not a text page.")
    return text, response.url
