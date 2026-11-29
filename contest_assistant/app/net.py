"""Safe fetching of untrusted URLs (giveaway pages, feeds).

- only http/https
- never your own network: private, loopback, link-local and other non-public addresses are blocked,
  also after redirects (each hop is checked), plus Home Assistant's internal host names
- responses are capped in size, so a huge page can't exhaust memory
"""
import ipaddress
import os
import socket
from urllib.parse import urljoin, urlparse

import requests

MAX_BYTES = 3_000_000
MAX_REDIRECTS = 6
BLOCKED_NAMES = {"localhost", "supervisor", "homeassistant", "hassio", "core", "host.docker.internal"}
BLOCKED_SUFFIXES = (".local", ".lan", ".internal", ".home.arpa", ".localdomain", ".localhost")


class BlockedURL(requests.RequestException):
    """The URL points somewhere the add-on must not go."""


def is_http(url):
    p = urlparse(url or "")
    return p.scheme in ("http", "https") and bool(p.hostname)


def check(url):
    if not is_http(url):
        raise BlockedURL("Only http and https links are allowed")
    if os.environ.get("ALLOW_PRIVATE_FETCH") == "1":  # tests only
        return
    p = urlparse(url)
    host = p.hostname.lower().rstrip(".")
    if host in BLOCKED_NAMES or host.endswith(BLOCKED_SUFFIXES) or "." not in host:
        raise BlockedURL("Links into your own network are blocked")
    try:
        infos = socket.getaddrinfo(host, p.port or (443 if p.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except OSError as e:
        raise BlockedURL(f"Can't resolve {host}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if getattr(ip, "ipv4_mapped", None):
            ip = ip.ipv4_mapped
        if not ip.is_global:
            raise BlockedURL("Links into your own network are blocked")


def get(url, headers=None, timeout=15, max_bytes=MAX_BYTES):
    """Like requests.get, but checks every redirect hop and caps the body size."""
    for _ in range(MAX_REDIRECTS + 1):
        check(url)
        r = requests.get(url, headers=headers, timeout=timeout, allow_redirects=False, stream=True)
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
