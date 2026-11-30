"""Comparison keys for giveaway links. Keep the actual entry URL intact."""
import re
from urllib.parse import unquote_plus, urlsplit, urlunsplit


TRACKERS = {"fbclid", "gclid", "dclid", "msclkid", "igsh", "igshid", "mc_cid", "mc_eid", "_hsenc", "_hsmi"}
INSTAGRAM_PATH = re.compile(r"/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)/?")


def key(url):
    if not url:
        return None
    try:
        p = urlsplit(url)
        if p.scheme not in {"http", "https"} or not p.hostname:
            return None
        if p.username or p.password:
            return url
        if p.hostname in {"www.instagram.com", "instagram.com"} and (post := INSTAGRAM_PATH.fullmatch(p.path)):
            return f"https://www.instagram.com/p/{post[1]}/"
        host = p.hostname.rstrip(".")
        if ":" in host:
            host = f"[{host}]"
        if p.port and p.port != (443 if p.scheme == "https" else 80):
            host += f":{p.port}"
        query = []
        for pair in p.query.split("&"):
            name = unquote_plus(pair.split("=", 1)[0]).lower()
            if not name.startswith("utm_") and name not in TRACKERS:
                query.append(pair)
        # A nonempty fragment can be part of a client-side entry route.
        return urlunsplit((p.scheme, host, p.path or "/", "&".join(query), p.fragment))
    except ValueError:
        return None


def report_path(url):
    """The userscript reports origin and path. Query strings may contain personal tokens."""
    normalized = key(url)
    if normalized is None:
        return None
    p = urlsplit(normalized)
    if p.username or p.password:
        return None
    return p.netloc.removeprefix("www."), p.path
