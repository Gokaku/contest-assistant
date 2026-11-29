"""Benachrichtigungen und Sensoren über die Home-Assistant-API (via Supervisor)."""
import logging
import os

import requests

import config
import store

log = logging.getLogger("notify")
API = "http://supervisor/core/api"


def _post(path, payload):
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        log.info("[ohne HA] %s %s", path, payload)
        return
    try:
        r = requests.post(f"{API}{path}", json=payload, timeout=10,
                          headers={"Authorization": f"Bearer {token}"})
        if r.status_code >= 400:
            log.warning("HA-API %s -> %s %s", path, r.status_code, r.text[:200])
    except Exception as e:  # noqa: BLE001
        log.warning("HA-API %s fehlgeschlagen: %s", path, e)


def send(title, message, tag="gewinnspiel"):
    svc = (config.load().get("notify_service") or "").strip()
    if svc:
        if svc.startswith("notify."):
            svc = svc[len("notify."):]
        _post(f"/services/notify/{svc}", {"title": title, "message": message,
                                           "data": {"tag": f"gewinnspiel_{tag}", "group": "gewinnspiele"}})
    _post("/services/persistent_notification/create",
          {"title": title, "message": message.replace("\n", "  \n")})


def update_sensors():
    c = store.counts()
    sensors = {
        "sensor.gewinnspiele_neu": (c.get("neu", 0), "Gewinnspiele neu", "mdi:gift-outline"),
        "sensor.gewinnspiele_teilgenommen": (c.get("teilgenommen", 0), "Gewinnspiele teilgenommen", "mdi:check-circle"),
        "sensor.gewinnspiele_gewonnen": (c.get("gewonnen", 0), "Gewinnspiele gewonnen", "mdi:trophy"),
        "sensor.gewinnspiele_gewinn_mails": (c.get("mail_gewinn", 0), "Gewinn-Mails", "mdi:email-alert"),
    }
    for eid, (val, name, icon) in sensors.items():
        _post(f"/states/{eid}", {"state": val, "attributes": {"friendly_name": name, "icon": icon,
                                                             "state_class": "measurement"}})
