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
import time
from urllib.parse import urljoin, urlparse

import requests
import urllib3.util.connection as _u3c

MAX_BYTES = 3_000_000
MAX_REDIRECTS = 6
MAX_SECONDS = 25            # whole request incl. redirects – a server dripping one byte at a time can't stall us
ALLOWED_PORTS = {80, 443}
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
        if ip.version == 6 and (ip in NAT64 or ip in NAT64_LOCAL):   # IPv4 hidden inside IPv6
            raise BlockedURL("Links into your own network are blocked")
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise BlockedURL("Links into your own network are blocked")
        ips.append(str(ip))
    return ips


NAT64 = ipaddress.ip_network("64:ff9b::/96")
NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")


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
    sock = _orig_create_connection(address, *args, **kwargs)
    if getattr(_guard, "on", False) and getattr(_guard, "socks", None) is not None:
        _guard.socks.append(sock)       # so the watchdog can cut it off
    return sock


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
    try:
        port = p.port or (443 if p.scheme == "https" else 80)
    except ValueError as e:
        raise BlockedURL("Invalid port") from e
    if port not in ALLOWED_PORTS:
        raise BlockedURL("Only the normal web ports 80 and 443 are allowed")
    host = p.hostname.lower().rstrip(".")
    if host in BLOCKED_NAMES or host.endswith(BLOCKED_SUFFIXES) or "." not in host:
        raise BlockedURL("Links into your own network are blocked")
    _public_ips(host, p.port or (443 if p.scheme == "https" else 80))


def _send(sess, method, url, deadline, max_bytes, timeout, **kw):
    """One request without redirects. A watchdog cuts the connection when the total time is up – readers wait
    for whole lines and blocks, so a server sending one byte per second (headers or body) would never hit the
    per-read timeout."""
    check(url)
    left = deadline - time.monotonic()
    if left <= 0:
        raise requests.Timeout("Took too long")
    timed_out = threading.Event()
    socks = []

    def _kill():
        timed_out.set()
        for sk in socks:
            try:
                sk.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
    dog = threading.Timer(left, _kill)
    dog.daemon = True
    _guard.on, _guard.blocked, _guard.socks = True, None, socks
    dog.start()
    r = None
    try:
        try:
            r = sess.request(method, url, timeout=(min(timeout, left), min(timeout, left)),
                             allow_redirects=False, stream=True, **kw)
        except requests.ConnectionError:
            if _guard.blocked:
                raise _guard.blocked from None
            raise
        finally:
            _guard.on, _guard.socks = False, None
        if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
            return r
        body = bytearray()
        for chunk in r.iter_content(65536):
            body += chunk
            if len(body) > max_bytes:
                break
        r._content = bytes(body[:max_bytes])
        r._content_consumed = True
        return r
    except Exception:  # noqa: BLE001
        if timed_out.is_set():
            raise requests.Timeout("Took too long") from None
        raise
    finally:
        dog.cancel()
        if r is not None:
            r.close()
        if timed_out.is_set():
            raise requests.Timeout("Took too long")


def get(url, headers=None, timeout=15, max_bytes=MAX_BYTES):
    """Like requests.get, but checks every redirect hop, pins the checked address, caps the body size
    and the total time."""
    deadline = time.monotonic() + MAX_SECONDS
    with requests.Session() as sess:
        sess.trust_env = False            # no proxies or .netrc from the environment for untrusted URLs
        for _ in range(MAX_REDIRECTS + 1):
            r = _send(sess, "GET", url, deadline, max_bytes, timeout, headers=headers)
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
                url = urljoin(url, r.headers["Location"])
                continue
            return r
    raise requests.TooManyRedirects(f"More than {MAX_REDIRECTS} redirects")


def post(url, data, headers=None, timeout=15):
    """A single POST (no redirects followed) with the same checks as get(). Used for one-click unsubscribe."""
    with requests.Session() as sess:
        sess.trust_env = False
        return _send(sess, "POST", url, time.monotonic() + MAX_SECONDS, 100_000, timeout, data=data,
                     headers=headers)
