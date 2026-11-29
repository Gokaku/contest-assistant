import flask  # noqa: F401  (imported once up front: a first import racing a test thread fails)
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

# the test sites run on 127.0.0.1, which the add-on blocks in real use (see net.py)
os.environ["ALLOW_PRIVATE_FETCH"] = "1"
os.environ.pop("SUPERVISOR_TOKEN", None)

# the add-on only accepts changes that carry its own header (CSRF protection) – tests act like the UI
import requests as _rq  # noqa: E402

_orig_post = _rq.post


def _post(url, *a, **k):
    h = dict(k.pop("headers", None) or {})
    h.setdefault("X-Contest-Assistant", "1")
    return _orig_post(url, *a, headers=h, **k)


_rq.post = _post

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "contest_assistant" / "app"
SITES = Path(__file__).resolve().parent / "sites"

PROFILE = {"salutation": "Herr", "first_name": "Max", "last_name": "Muster", "email": "max.gs@example.de",
           "street": "Hauptstraße", "house_number": "5", "postal_code": "12345", "city": "Berlin",
           "country": "Deutschland", "phone": "", "birth_date": "1990-04-07",
           "min_score": 60, "feeds": [], "search_interval_hours": 48, "mail_interval_minutes": 720,
           "builtin_sources": False, "imap_server": "imap.gmx.net"}


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def wait(url, timeout=15):
    import urllib.request
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=1)
            return
        except Exception:
            time.sleep(0.2)
    raise RuntimeError(f"{url} not reachable")


@pytest.fixture(scope="session")
def workdir():
    d = Path(tempfile.mkdtemp(prefix="ca-"))
    shutil.copytree(SITES, d / "sites")
    (d / "options.json").write_text(json.dumps(PROFILE))
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="session")
def site(workdir):
    port = free_port()
    p = subprocess.Popen([sys.executable, str(Path(__file__).resolve().parent / "site_server.py"), str(port)],
                         cwd=workdir / "sites", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    wait(base + "/good.html")
    yield base
    p.terminate()


@pytest.fixture(scope="session")
def env(workdir):
    e = dict(os.environ, DB_PATH=str(workdir / "test.db"), OPTIONS_PATH=str(workdir / "options.json"),
             ALLOW_ALL="1", ALLOW_PRIVATE_FETCH="1")
    e.pop("SUPERVISOR_TOKEN", None)
    return e


@pytest.fixture(scope="session")
def report_port():
    return free_port()


@pytest.fixture(scope="session")
def app_url(env, site, report_port):
    port = free_port()
    p = subprocess.Popen([sys.executable, str(APP / "main.py")], cwd=APP,
                         env=dict(env, PORT=str(port), REPORT_PORT=str(report_port)),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}/"
    wait(base)
    yield base
    p.terminate()


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, locale="de-DE")
    pg = ctx.new_page()
    yield pg
    ctx.close()


@pytest.fixture(autouse=True, scope="session")
def fake_dkim_dns():
    sys.path.insert(0, str(APP))
    import dkimtest
    dkimtest.install()
