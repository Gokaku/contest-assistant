"""Notifications and sensors via the Home Assistant API (through the Supervisor)."""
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
        log.info("[no HA] %s %s", path, payload)
        return
    try:
        r = requests.post(f"{API}{path}", json=payload, timeout=10,
                          headers={"Authorization": f"Bearer {token}"})
        if r.status_code >= 400:
            log.warning("HA API %s -> %s %s", path, r.status_code, r.text[:200])
    except Exception as e:  # noqa: BLE001
        log.warning("HA API %s failed: %s", path, e)


def send(title, message, tag="contest"):
    svc = (config.load().get("notify_service") or "").strip()
    if svc:
        if svc.startswith("notify."):
            svc = svc[len("notify."):]
        _post(f"/services/notify/{svc}", {"title": title, "message": message,
                                           "data": {"tag": f"contest_{tag}", "group": "contests"}})
    _post("/services/persistent_notification/create",
          {"title": title, "message": message.replace("\n", "  \n")})


def update_sensors():
    c = store.counts()
    sensors = {
        "sensor.contest_assistant_new": (c.get("new", 0), "Contests new", "mdi:gift-outline"),
        "sensor.contest_assistant_entered": (c.get("entered", 0), "Contests entered", "mdi:check-circle"),
        "sensor.contest_assistant_won": (c.get("won", 0), "Contests won", "mdi:trophy"),
        "sensor.contest_assistant_win_mails": (c.get("mail_win", 0), "Contest win mails", "mdi:email-alert"),
        "sensor.contest_assistant_daily_due": (c.get("daily_due", 0), "Daily contests to enter", "mdi:calendar-refresh"),
        "sensor.contest_assistant_ending_soon": (c.get("ending_soon", 0), "Contests ending soon", "mdi:timer-sand"),
    }
    for eid, (val, name, icon) in sensors.items():
        _post(f"/states/{eid}", {"state": val, "attributes": {"friendly_name": name, "icon": icon,
                                                             "state_class": "measurement"}})
