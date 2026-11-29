"""Safe fetching of untrusted URLs (giveaway pages, feeds).

- only http/https
- never your own network: private, loopback, link-local and other non-public addresses are blocked,
  also after redirects (each hop is checked), plus Home Assistant's internal host names
- responses are capped in size, so a huge page can't exhaust memory
"""
import ipaddress
import os
import socket
import threading
from urllib.parse import urljoin, urlparse

import requests
import urllib3.util.connection as _u3c

MAX_BYTES = 3_000_000
MAX_REDIRECTS = 6
BLOCKED_NAMES = {"localhost", "supervisor", "homeassistant", "hassio", "core", "host.docker.internal"}
BLOCKED_SUFFIXES = (".local", ".lan", ".internal", ".home.arpa", ".localdomain", ".localhost")


class BlockedURL(requests.RequestException):
    """The URL points somewhere the add-on must not go."""


def _testing():
    # test switch, ignored inside Home Assistant
    return os.environ.get("ALLOW_PRIVATE_FETCH") == "1" and not os.environ.get("SUPERVISOR_TOKEN")


def _public_ips(host, port):
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except OSError as e:
        raise BlockedURL(f"Can't resolve {host}") from e
    ips = []
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if getattr(ip, "ipv4_mapped", None):
            ip = ip.ipv4_mapped
        if not ip.is_global:
            raise BlockedURL("Links into your own network are blocked")
        ips.append(str(ip))
    return ips


# Connect-time check: the address is resolved once, checked, and exactly that address is used.
# Without this, a DNS server could answer "public" for the check and "192.168.x.x" a moment later
# for the real connection (DNS rebinding). Only active inside net.get(), so Home Assistant's own
# API calls are unaffected.
_guard = threading.local()
# keep the real function even if this module is loaded twice (no wrapper around a wrapper)
_orig_create_connection = getattr(_u3c, "_contest_original", _u3c.create_connection)
_u3c._contest_original = _orig_create_connection


def _guarded_create_connection(address, *args, **kwargs):
    if getattr(_guard, "on", False) and not _testing():
        host, port = address[0], address[1]
        try:
            address = (_public_ips(host, port)[0], port)
        except BlockedURL as e:
            _guard.blocked = e          # urllib3 wraps errors raised here; net.get re-raises the original
            raise
    return _orig_create_connection(address, *args, **kwargs)


_u3c.create_connection = _guarded_create_connection


def is_http(url):
    p = urlparse(url or "")
    return p.scheme in ("http", "https") and bool(p.hostname)


def check(url):
    if not is_http(url):
        raise BlockedURL("Only http and https links are allowed")
    if _testing():
        return
    p = urlparse(url)
    host = p.hostname.lower().rstrip(".")
    if host in BLOCKED_NAMES or host.endswith(BLOCKED_SUFFIXES) or "." not in host:
        raise BlockedURL("Links into your own network are blocked")
    _public_ips(host, p.port or (443 if p.scheme == "https" else 80))


def get(url, headers=None, timeout=15, max_bytes=MAX_BYTES):
    """Like requests.get, but checks every redirect hop, pins the checked address and caps the body size."""
    with requests.Session() as sess:
        sess.trust_env = False            # no proxies or .netrc from the environment for untrusted URLs
        for _ in range(MAX_REDIRECTS + 1):
            check(url)
            _guard.on, _guard.blocked = True, None
            try:
                r = sess.get(url, headers=headers, timeout=timeout, allow_redirects=False, stream=True)
            except requests.ConnectionError:
                if _guard.blocked:
                    raise _guard.blocked from None
                raise
            finally:
                _guard.on = False
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
                nxt = urljoin(url, r.headers["Location"])
                r.close()
                url = nxt
                continue
            body = bytearray()
            try:
                for chunk in r.iter_content(65536):
                    body += chunk
                    if len(body) > max_bytes:
                        break
            finally:
                r.close()
            r._content = bytes(body[:max_bytes])
            r._content_consumed = True
            return r
    raise requests.TooManyRedirects(f"More than {MAX_REDIRECTS} redirects")


def post(url, data, headers=None, timeout=15):
    """A single POST (no redirects followed) with the same checks as get(). Used for one-click unsubscribe."""
    check(url)
    with requests.Session() as sess:
        sess.trust_env = False
        _guard.on, _guard.blocked = True, None
        try:
            r = sess.post(url, data=data, headers=headers, timeout=timeout, allow_redirects=False)
        except requests.ConnectionError:
            if _guard.blocked:
                raise _guard.blocked from None
            raise
        finally:
            _guard.on = False
    r._content = r.content[:100_000]
    return r
